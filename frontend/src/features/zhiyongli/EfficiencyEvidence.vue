<template>
  <article class="efficiency-evidence">
    <h4>{{ value.task }} · {{ value.capability_name }}</h4>
    <p class="case-state">{{ kinds[value.capability_kind] }} · {{ triggers[value.trigger_mode] }} · {{ states[value.execution_state] }}<template v-if="value.workflow_origin !== 'none'"> · {{ origins[value.workflow_origin] }}</template></p>
    <p><span class="label">任务目标</span>{{ value.goal }}</p>
    <p><span class="label">触发与委托</span>{{ value.trigger }}</p>
    <ProcessEvidence :ids="value.trigger_refs" :citations="citations" />
    <p><span class="label">匹配与作用</span>{{ value.effect }}</p>
    <details class="execution-detail">
      <summary>能力定义与执行依据</summary>
      <p>{{ value.definition }}</p><ProcessEvidence :ids="value.definition_refs" :citations="citations" />
      <ol v-if="value.steps.length"><li v-for="(step,index) in value.steps" :key="index"><span>{{ step.name }} · {{ states[step.state] }}</span><ProcessEvidence :ids="step.refs" :citations="citations" /></li></ol>
      <ProcessEvidence :ids="value.execution_refs" :citations="citations" />
      <p v-if="value.application_review">{{ value.application_review }}</p>
    </details>
    <ul v-if="value.limitations.length" class="case-limits"><li v-for="limit in value.limitations" :key="limit">{{ limit }}</li></ul>
  </article>
</template>
<script setup lang="ts">
import ProcessEvidence from './ProcessEvidence.vue'
import type { EfficiencyCase, ProcessCitation } from './processReport'
defineProps<{ value: EfficiencyCase; citations: Record<string, ProcessCitation> }>()
const kinds = { skill: 'Skill', mcp: 'MCP服务', workflow: '工作流', direct_model: '模型直接处理' }
const triggers = { command: '命令触发', named_language: '语言点名', task_implicit: '按任务约定触发', agent_selected: 'AI自动选用', standing_delegation: '持续委托后运行', direct_request: '直接任务请求', activation_observed: '已观察激活，触发措辞未证实' }
const states = { planned: '已有安排', invoked: '已发起调用', partial: '已执行部分步骤', completed: '有完成结果', failed: '执行失败', not_recorded: '尚无执行记录' }
const origins = { personal_preset: '本人既定流程', existing_workflow: '既有流程', agent_planned: 'AI本次组织流程', none: '' }
</script>
<style scoped>
.efficiency-evidence{margin-top:18px;padding-left:16px;border-left:2px solid rgb(209 213 219);overflow-wrap:anywhere}
h4{font-size:14px;font-weight:600}.case-state,.case-limits{font-size:12px;color:rgb(107 114 128);margin-top:4px}
p{margin-top:7px}.label{color:rgb(107 114 128);margin-right:12px;font-size:13px}
.execution-detail{margin-top:10px}.execution-detail>summary{font-size:13px;color:rgb(4 120 87);cursor:pointer}
ol{padding-left:20px;margin-top:12px}li+li{margin-top:8px}.case-limits{padding-left:18px;list-style:disc}
summary:focus-visible{outline:2px solid rgb(4 120 87);outline-offset:4px}
:global(.dark) .efficiency-evidence{border-color:rgb(55 65 81)}
</style>
