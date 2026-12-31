<script setup lang="ts">
import { computed } from 'vue'
import { usages } from './assetModel'
import { accessModes, useEvaluation, type Row, type Revision } from './workspace'
const props = defineProps<{ kind: string; form: Row; editing: boolean; records: Record<string,Revision[]> }>()
const w = useEvaluation()
const identities = w.dict('测试身份')
const live = (kind: string) => (props.records[kind] || []).filter(r => r.stage === 'published' && (!r.validUntil || r.validUntil > Date.now()))
const aliases = computed<string[]>(() => live('fixture').find(f => f.id === props.form.fixtureRevisionId)?.body.aliases || [])
</script>

<template>
  <div class="ev-grid">
    <template v-if="kind === 'fixture'">
      <label>快照标识<input v-model="form.fixtureId" :readonly="editing" maxlength="120" placeholder="保存后不可更改" /></label>
      <label>数据来源<input v-model="form.source" maxlength="500" /></label>
      <label>数据引用<input v-model="form.reference" maxlength="500" placeholder="受控数据编号或文件键" /></label>
      <label>独立真值依据<input v-model="form.truthRef" maxlength="500" placeholder="经业务确认的真值来源" /></label>
      <label>固定业务时间<input v-model="form.businessTime" type="datetime-local" step="1" /></label>
      <label>时区<input v-model="form.timezone" /></label>
      <label>同源组<input v-model="form.sourceGroup" maxlength="128" placeholder="用于排查校准与验收数据重叠" /></label>
      <label>用途<select v-model="form.usage"><option v-for="(text,k) in usages" :key="k" :value="k">{{ text }}</option></select></label>
      <label>适用范围<textarea v-model="form.scope" rows="3" /></label>
      <label>可用账号别名<textarea v-model="form.aliases" rows="3" placeholder="每行一个别名" /></label>
      <label class="ev-full">独立真值（可选 JSON 对象）<textarea v-model="form.truth" rows="3" placeholder="只填已脱敏的字段和值，供方案按字段取用" /></label>
    </template>
    <template v-else-if="kind === 'identity'">
      <label>快照版本<select v-model="form.fixtureRevisionId" :disabled="editing" @change="form.alias = ''">
        <option disabled value="">请选择已生效快照</option>
        <option v-for="r in live('fixture')" :key="r.id" :value="r.id">{{ r.title }} · v{{ r.versionNo }} · {{ r.body.fixtureId }}</option>
      </select><small v-if="!live('fixture').length">请先在「数据快照」发布快照。</small></label>
      <label>业务账号别名
        <select v-if="aliases.length" v-model="form.alias" :disabled="editing">
          <option value="" disabled>选择已登记别名</option><option v-for="alias in aliases" :key="alias">{{ alias }}</option>
        </select>
        <input v-else v-model="form.alias" :readonly="editing" maxlength="120" placeholder="同一快照下仅登记一次" />
      </label>
      <label>测试身份<select v-model="form.identityType">
        <option value="" disabled>请选择测试身份</option>
        <option v-for="d in identities" :key="d.id" :value="d.code">{{ d.label }}</option>
      </select></label>
      <label>所属业务组织<input v-model="form.organization" maxlength="120" /></label>
      <label>受控账号引用<input v-model="form.accountRef" maxlength="120" placeholder="仅填账号引用，不填口令" /></label>
      <label>适用环境<select v-model="form.environmentRevisionId">
        <option value="">不限定环境</option>
        <option v-for="r in live('environment')" :key="r.id" :value="r.id">{{ r.title }} · v{{ r.versionNo }}</option>
      </select></label>
      <label><input v-model="form.enabled" type="checkbox" /> 启用此身份</label>
      <p v-if="!editing && w.admin" class="ev-help ev-full">系统管理员登记时预选总部权限。实际可见范围仍需核对业务账号和授权矩阵。</p>
    </template>
    <template v-else-if="kind === 'acl'">
      <label class="ev-full">测试身份版本<select v-model="form.identityRevisionId" :disabled="editing">
        <option value="" disabled>请选择已生效身份</option>
        <option v-for="r in live('identity')" :key="r.id" :value="r.id">{{ r.title }} · v{{ r.versionNo }} · {{ r.body.alias }} · {{ r.body.organization }}</option>
      </select><small v-if="!live('identity').length">请先在「身份维护」发布身份。</small></label>
      <label class="ev-full">可见组织与业务范围<input v-model="form.scope" maxlength="500" /></label>
      <label>允许对象<textarea v-model="form.allowed" rows="4" placeholder="每行一个稳定编号" /></label>
      <label>排除对象<textarea v-model="form.denied" rows="4" placeholder="禁止访问的对象优先" /></label>
      <label>允许字段<textarea v-model="form.fields" rows="3" placeholder="每行一个允许访问的字段" /></label>
      <label>允许操作<textarea v-model="form.actions" rows="3" placeholder="每行一个，如明细查询、汇总查询" /></label>
      <label class="ev-full">授权依据<input v-model="form.authority" maxlength="500" placeholder="审批单或业务授权记录编号" /></label>
    </template>
    <template v-else-if="kind === 'environment'">
      <label>接入方式<select v-model="form.accessMode"><option v-for="(title,k) in accessModes" :key="k" :value="k">{{ title }}</option></select></label>
      <label v-if="form.accessMode === 'http'">响应格式<select v-model="form.responseMode">
        <option value="json">JSON 整包</option><option value="sse">SSE 事件流</option>
      </select></label>
      <label v-if="form.accessMode !== 'import'" class="ev-full">入口地址<input v-model="form.url" type="url" maxlength="500" placeholder="服务端已批准的 HTTP(S) 地址" /></label>
      <template v-if="form.accessMode === 'http'">
        <label>凭据引用<input v-model="form.credentialRef" placeholder="留空使用服务端默认配置" maxlength="80" autocomplete="off" /></label>
        <label>超时（毫秒）<input v-model.number="form.timeoutMs" type="number" min="1000" max="60000" /></label>
        <label>用户输入字段<input v-model="form.promptField" /></label>
        <label>请求会话字段<input v-model="form.conversationField" /></label>
        <label>最终回答字段<input v-model="form.answerField" /></label>
        <div class="ev-full ev-stack">
          <div class="ev-actions">
            <h3>响应字段映射</h3>
            <button class="ev-link" @click="form.fieldMap.push({key:'',path:''})">＋ 添加字段</button>
          </div>
          <div v-for="(row,i) in form.fieldMap" :key="i" class="ev-actions">
            <input v-model="row.key" aria-label="观测字段名" placeholder="观测字段名，如 final_count" />
            <input v-model="row.path" aria-label="响应字段路径" placeholder="响应路径，如 data.count" />
            <button class="ev-link" @click="form.fieldMap.splice(i,1)">移除</button>
          </div>
          <p class="ev-help">业务输入由平台发送，预期和评分规则不发送。多轮响应需返回会话编号 conversationId。回答字段不作为工具实查或授权审计证据。</p>
        </div>
      </template>
      <template v-else-if="form.accessMode === 'page'">
        <label class="ev-full">受控采集环境<input v-model="form.runnerRef" maxlength="120" /></label>
        <label class="ev-full">取证步骤<textarea v-model="form.captureSteps" rows="4" placeholder="按行填写需核对的点击、页面及会话事件" /></label>
        <p class="ev-help ev-full">页面链路当前通过受控外部采集导入证据。配置此环境不会启动浏览器。</p>
      </template>
      <label v-else class="ev-full">记录来源<input v-model="form.source" placeholder="填写导入数据来源说明" /></label>
    </template>
    <template v-else>
      <template v-if="kind === 'scenario'">
        <label>所属业务目标<select v-model="form.requirementRevisionId">
          <option value="">暂不关联</option>
          <option v-for="r in live('requirement')" :key="r.id" :value="r.id">{{ r.title }} · v{{ r.versionNo }}</option>
        </select></label>
        <label>所属模块<input v-model="form.module" maxlength="80" placeholder="填写业务模块" /></label>
        <label>目标身份<select v-model="form.identityType"><option value="">不限身份</option>
          <option v-for="d in identities" :key="d.id" :value="d.code">{{ d.label }}</option>
        </select></label>
        <label>风险标签<input v-model="form.risks" placeholder="多个标签用逗号分隔" /></label>
      </template>
      <label class="ev-full">业务说明<textarea v-model="form.description" rows="5" placeholder="描述业务意图和应有的处理结果" /></label>
    </template>
    <label v-if="kind !== 'environment' && kind !== 'identity'">责任人<input v-model="form.owner" maxlength="80" /></label>
    <label v-if="['fixture','identity','acl'].includes(kind)">有效期至（北京时间）<input v-model="form.validUntil" type="datetime-local" step="1" /></label>
  </div>
</template>
