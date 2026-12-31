"""Only call explicitly provisioned per-agent HTTP endpoints. No redirects or user-specified headers."""
import json
import re
import time
from urllib.parse import urlsplit

import requests
from flask import current_app

from ..db import Problem
from .common import text


def _target(environment, account_ref=None):
    data = environment['body']
    if data.get('accessMode') != 'http' or data.get('responseMode') not in ('sse', 'json'):
        raise Problem(422, '需先配置 HTTP 接入和 JSON 或 SSE 响应格式。页面交互需通过已批准的外部采集导入')
    url = text(data.get('url'), '调用地址', 500)
    try:
        u = urlsplit(url)
        if (not u.hostname or u.username is not None or u.query or u.fragment or u.scheme not in ('http','https')
                or re.search(r'[\s\\?#]', url) or u.port == 0):
            raise ValueError
    except ValueError:
        raise Problem(422, '地址必须为无凭据、查询串和片段的 HTTP(S) 地址') from None
    settings = current_app.config.get('EVAL_TARGETS', {})
    scope = settings.get(environment['agent_id'], {})
    approved = scope.get(data.get('credentialRef') or 'default') if isinstance(scope, dict) else None
    if not isinstance(approved, dict) or approved.get('url') != url:
        raise Problem(422, '该智能体尚未在服务端配置对应的受控地址与凭据引用')
    auth = approved.get('token')
    if account_ref:
        account = approved.get('accounts', {}).get(account_ref)
        if not account:
            raise Problem(422, '当前身份尚未在服务端配置受控账号引用')
        auth = account
    if auth and u.scheme != 'https':
        raise Problem(422, '使用凭据时必须采用 HTTPS')
    return url, {'Authorization': 'Bearer '+auth} if auth else {}


def _frames(response, stream, deadline):
    total, lines = 0, []
    # requests' iter_lines can buffer an unbounded single line. Bound the decoded bytes first.
    chunks = bytearray()
    for part in response.iter_content(8192):
        total += len(part)
        if total > 2_000_000 or time.monotonic() > deadline:
            raise Problem(422, '上游响应过大或超过时限')
        chunks.extend(part)
    raw = chunks.decode('utf-8-sig')
    if not stream:
        yield json.loads(raw)
        return
    for line in raw.splitlines()+['']:
        if line.startswith('data:'):
            lines.append(line[5:].lstrip())
        if not line and lines:
            payload = '\n'.join(lines)
            lines.clear()
            if payload == '[DONE]':
                break
            yield json.loads(payload)


def _events(frame, result):
    """Keep order and public identifiers, excluding credentials and private reasoning."""
    for name, alias in [('requestId','request_id'), ('runId','run_id'), ('conversationId','conversation_id')]:
        value = frame.get(name) or frame.get(alias)
        if value:
            clean = text(value, '调用标识', 128)
            if name=='conversationId' and result.get(name,clean)!=clean:
                raise Problem(502, '上游会话发生变化')
            result[name]=clean
    event = {k:frame[k] for k in ('type','id','runId','requestId','conversationId','spanId','callId')
             if isinstance(frame.get(k),(str,int))}
    if frame.get('type')=='CUSTOM' and isinstance(frame.get('value'),dict):
        workflow = frame['value'].get('run_id')
        if isinstance(workflow,str):
            event['workflowRunId']=workflow
    outcome=frame.get('outcome') or {}
    if isinstance(frame.get('action'),str):
        result['action']=text(frame['action'],'响应动作',80)
    result['events'].append(event)
    if isinstance(outcome,dict) and outcome.get('type') in ('interrupt','success','error','failure'):
        result['outcome']=outcome['type']
        event['outcome']=outcome['type']
    if isinstance(outcome,dict) and result.get('outcome')=='interrupt':
        for item in frame.get('interrupts') or outcome.get('interrupts') or []:
            msg=item.get('message') if isinstance(item,dict) else None
            if isinstance(msg,str):
                msg=json.loads(msg)
            if not isinstance(msg,dict):
                continue
            options = msg.get('options') or msg.get('candidates') or []
            candidates = [v.get('id') if isinstance(v,dict) else v for v in options] if isinstance(options,list) else []
            result.setdefault('interrupts',[]).append({'message': {
                'options':[{'id':v} for v in candidates if isinstance(v,str) and 0<len(v)<=80]}})


def invoke(environment, prompt, conversation_id=None, account_ref=None):
    data = environment['body']
    url, headers = _target(environment, account_ref)
    timeout = min(60, max(1, data.get('timeoutMs', 10000)/1000))
    stream = data['responseMode'] == 'sse'
    prompt_key = data.get('promptField') or 'input'
    session_key = data.get('conversationField') or 'conversationId'
    body = {prompt_key: prompt}
    if conversation_id:
        body[session_key] = conversation_id
    headers['Accept'] = 'text/event-stream' if stream else 'application/json'
    result, fragments = {'observed': {}, 'channels': [], 'events': []}, []
    try:
        with requests.Session() as client:
            client.trust_env = False
            deadline = time.monotonic()+timeout
            with client.post(url, json=body, headers=headers, timeout=(min(4, timeout), timeout),
                             stream=True, allow_redirects=False) as reply:
                if not 200 <= reply.status_code < 300:
                    raise Problem(502, f'上游响应 HTTP {reply.status_code}')
                for frame in _frames(reply, stream, deadline):
                    if not isinstance(frame, dict):
                        raise ValueError
                    _events(frame, result)
                    observed = frame.get('observed', {})
                    if not isinstance(observed, dict):
                        raise ValueError
                    result['observed'].update(observed)
                    for name, path in data.get('fieldMap', {}).items():
                        value = frame
                        for part in path.split('.'):
                            value = value.get(part) if isinstance(value, dict) else None
                        if value is not None:
                            result['observed'][name] = value
                    answer = frame.get(data.get('answerField') or 'answer')
                    if answer is None and frame.get('type')=='TEXT_MESSAGE_CONTENT':
                        answer = frame.get('delta')
                    if isinstance(answer, str):
                        fragments.append(answer)
                if not result['observed'] and not fragments and not result.get('interrupts'):
                    raise ValueError
    except requests.RequestException:
        raise Problem(502, '连接上游超时或失败，受理状态未知，请先核对请求记录') from None
    except (ValueError, TypeError, RecursionError):
        raise Problem(502, '响应协议不匹配或未取得可核验内容') from None
    if fragments:
        result['answer'] = ''.join(fragments)
        result['observed'].setdefault('answer', result['answer'])
    # Model output cannot supply trusted audit, access-control or tool evidence.
    result['channels'] = ['final'] + (['sse'] if stream else [])
    return result
