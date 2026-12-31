"""Validation for shared API scenarios. No outbound HTTP is performed by the server."""
import json
import re
from urllib.parse import quote, unquote, urlsplit

from .db import Problem


def text(value, label, limit):
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= limit
            or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value)):
        raise Problem(400, f"{label}应为 1 至 {limit} 个有效字符")
    return value.strip()


def review_comment(value, required):
    if not isinstance(value, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", value):
        raise Problem(400, "评审意见格式有误")
    comment = value.strip()
    if required and not comment:
        raise Problem(400, "请填写驳回原因")
    if len(comment) > 500:
        raise Problem(400, "评审意见最多 500 个字符")
    return comment


def number(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise Problem(400, f"{label}应为 {low} 至 {high} 的整数")
    return value


def _valid_path(path):
    for part in path.split("/"):
        try:
            decoded = unquote(part, errors="strict")
        except UnicodeError:
            return False
        if (decoded in (".", "..") or re.search(r"%(?![0-9a-fA-F]{2})", part)
                or re.search(r"[/\\\x00-\x1f\x7f]|%[0-9a-fA-F]{2}", decoded)):
            return False
    return True


def base_url(value):
    url = text(value, "前置 URL", 500)
    try:
        parts = urlsplit(url)
        if (parts.scheme in ("https", "http") and parts.hostname and parts.username is None
                and not re.search(r"[\s\\?#{}]", url) and not re.search(r"[%<>|^]", parts.netloc)
                and parts.port != 0 and _valid_path(parts.path)):
            return url
    except ValueError:
        pass
    raise Problem(400, "前置 URL 须为有效的 HTTP 或 HTTPS 地址，不能包含账号、密码、查询参数或片段")


def _invalid_constant(_value):
    raise ValueError()


KEY = r"[A-Za-z_][A-Za-z_0-9]{0,63}"
PLACEHOLDER = re.compile(r"\{\{(" + KEY + r")\}\}")


def request_body(raw):
    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise Problem(400, "字段或参数名重复")
        return value

    try:
        body = json.loads(raw, object_pairs_hook=unique, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise Problem(400, "请提供有效的 JSON 对象")
    return body


def variables(values):
    if not isinstance(values, dict) or len(values) > 50:
        raise Problem(400, "参数应为键值对象，最多 50 项")
    for key, value in values.items():
        if not re.fullmatch(KEY, key):
            raise Problem(400, "参数名须以英文字母或下划线开头，仅支持字母、数字和下划线，最多 64 位")
        if not isinstance(value, str) or len(value) > 500:
            raise Problem(400, "参数值应为 1 至 500 个字符")
        text(value, "参数值", 500)
    return values


def template_keys(step, values=None):
    """Check template grammar on save and parameter resolution on submission, never storing expanded values."""
    keys = set()

    def inspect(value, url=False):
        remainder = PLACEHOLDER.sub("", value)
        if re.search(r"[{}]" if url else r"\{\{|\}\}", remainder):
            raise Problem(400, "参数占位符格式有误")
        for key in PLACEHOLDER.findall(value):
            keys.add(key)
            if values is not None and key not in values:
                raise Problem(400, "缺少参数 " + key)

    def json_values(pairs):
        # The browser substitutes each string token, even in objects with repeated keys.
        if any("{{" in key or "}}" in key for key, _ in pairs):
            raise Problem(400, "JSON 字段名不能使用参数")
        return [value for _, value in pairs]

    def inspect_json(value):
        if isinstance(value, list):
            for child in value:
                inspect_json(child)
        elif isinstance(value, str):
            inspect(value)

    path, _, query = step["path"].partition("?")
    inspect(path, url=True)
    for component in query.split("&"):
        name, _, value = component.partition("=")
        if "{" in name or "}" in name:
            raise Problem(400, "查询参数名不能使用占位符")
        inspect(value, url=True)
    if values is not None:
        resolved = PLACEHOLDER.sub(lambda m: quote(values[m[1]], safe=""), path)
        if not _valid_path(resolved):
            raise Problem(400, "替换后的路径无效")
    if step["body"]:
        try:
            inspect_json(json.loads(step["body"], parse_constant=_invalid_constant, object_pairs_hook=json_values))
        except (ValueError, RecursionError):
            raise Problem(400, "请求体应为有效的 JSON") from None
    return sorted(keys)


def template(item):
    if not isinstance(item, dict) or item.get("method") not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise Problem(400, "用例请求方法无效")
    method = item["method"]
    path = text(item.get("path"), "请求路径", 500)
    if (not path.startswith("/") or path.startswith("//") or re.search(r"[\s\\#]", path)
            or not _valid_path(path.partition("?")[0])):
        raise Problem(400, "请求路径须以单个 / 开头，不能越级或含片段")
    body = item.get("body", "")
    if not isinstance(body, str) or len(body) > 4096 or re.search(r"[\ud800-\udfff]", body):
        raise Problem(400, "请求体最多 4096 个字符")
    if body.strip() and method in ("GET", "DELETE"):
        raise Problem(400, "请求方法不支持请求体")
    defaults = variables(item.get("defaults", {}))
    result = dict(path=path, method=method, expectedStatus=number(item.get("expectedStatus"), "预期状态码", 200, 599),
                  body=body.strip(), defaults=defaults)
    keys = template_keys(result)
    if len(keys) > 50 or not defaults.keys() <= set(keys):
        raise Problem(400, "用例最多引用 50 个参数，只能为已引用的参数设置默认值")
    return result


def preflight(steps, env):
    """Recheck every resolved target locally, never transmitting requests or storing values."""
    common = variables(env["variables"])
    for index, step in enumerate(steps, 1):
        config = env["serviceConfigs"].get(step["serviceId"], {})
        try:
            base_url(config.get("baseUrl") or env["baseUrl"])
            values = step["defaults"] | common | variables(config.get("variables", {}))
            template_keys(step, values)
        except Problem as exc:
            raise Problem(400, f"{env['name']} · 第 {index} 条用例 · {step['serviceName']} · {exc.message}") from exc


def results(steps, items):
    if not isinstance(items, list) or len(items) != len(steps):
        raise Problem(400, "执行结果与用例数量不符")
    output = []
    for index, (step, item) in enumerate(zip(steps, items), 1):
        label = f"第 {index} 条用例"
        if (not isinstance(item, dict) or item.get("caseId") != step["caseId"]
                or type(item.get("versionNo")) is not int or item["versionNo"] != step["versionNo"]):
            raise Problem(400, label + "的顺序或版本与本次执行不符")
        actual = item.get("actualStatus")
        failure = item.get("failure")
        if "actualStatus" not in item:
            raise Problem(400, label + "缺少执行结果")
        if actual is None:
            if failure not in ("TIMEOUT", "NETWORK"):
                raise Problem(400, label + "缺少请求失败原因")
            error = "请求超时" if failure == "TIMEOUT" else "请求失败，请检查网络、跨域权限或重定向"
        else:
            number(actual, label + "实际状态码", 200, 599)
            if failure is not None:
                raise Problem(400, label + "请求失败时不能同时提交状态码")
            expected = step["expectedStatus"]
            error = "" if expected == actual else f"预期状态码 {expected}，实际 {actual}"
        output.append(dict(step, actualStatus=actual, durationMs=number(item.get("durationMs"), label + "请求耗时", 0, 86400000),
                           failure=failure, error=error))
    return output
