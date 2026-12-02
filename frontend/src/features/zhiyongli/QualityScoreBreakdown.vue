<template>
  <div class="quality-breakdown">
    <details v-for="facet in value.facets" :key="facet.code" class="quality-facet">
      <summary><span class="facet-name">{{ facet.name }}</span><strong>{{ facet.score === null ? '暂不出分' : `${facet.score} 分` }}</strong><small>已评 {{ facet.observed_tasks }} / {{ facet.eligible_tasks }} 个候选任务</small></summary>
      <p class="criterion">{{ facet.criterion }}</p>
      <details v-if="definitions?.[facet.code]" class="score-scale"><summary>等级判据</summary><p v-for="(anchor,level) in definitions[facet.code].anchors" :key="level">等级 {{ level }} · {{ value.level_scores[String(level)] }} 分：{{ anchor }}</p></details>
      <p v-if="facet.unobservable_tasks || facet.not_applicable_tasks" class="evidence-state">缺证 {{ facet.unobservable_tasks }} · 不适用 {{ facet.not_applicable_tasks }}</p>
      <article v-for="row in value.observations.filter(row => row.facet_code === facet.code)" :key="row.task_id" class="quality-observation">
        <h4>{{ row.task_title }}</h4>
        <p class="judgment-state"><template v-if="row.state === 'scored'">等级 {{ row.level }} · {{ row.level_name }} · {{ row.score }} 分</template><template v-else>{{ states[row.state] }}</template></p>
        <p>{{ row.reason }}</p>
        <details v-if="row.excellence" class="score-scale excellence-proof"><summary>突出改善依据</summary>
          <p>常规做法：{{ row.excellence.baseline }}</p><ProcessEvidence :ids="row.excellence.baseline_refs" :citations="citations" />
          <p>实际改善：{{ row.excellence.improvement }}</p><p>突出之处：{{ row.excellence.why_exceptional }}</p>
          <blockquote>{{ row.excellence.quote }}</blockquote><ProcessEvidence :ids="[row.excellence.source_id]" :citations="citations" />
        </details>
        <ProcessEvidence :ids="row.refs" :citations="citations" />
        <p class="evidence-state">证据状况：{{ evidenceStates[row.evidence_state] }} · {{ row.evidence_note }}</p>
        <ul v-if="row.limitations.length"><li v-for="limit in row.limitations" :key="limit">{{ limit }}</li></ul>
        <details v-if="row.responsibility" class="responsibility"><summary>不足的归责依据</summary><p>{{ row.responsibility.knowable }}</p><p>{{ row.responsibility.controllable }}</p><p>{{ row.responsibility.alternative }}</p><p>{{ row.responsibility.impact }}</p><ProcessEvidence :ids="row.responsibility.refs" :citations="citations" /></details>
      </article>
      <p v-if="facet.score !== null && plan" class="evidence-state">{{ aggregationFormula(value.observations.filter(row => row.facet_code === facet.code && row.state === 'scored').map(row => ({exact:row.score,weight:'1'})),plan.scoring.task_aggregation,facet.score,facet.necessary_gap) }}</p>
      <p v-if="facet.score !== null && !plan" class="evidence-state">{{ scoreCalculation(value.observations.filter(row => row.facet_code === facet.code && row.state === 'scored').map(row => row.score), facet.score, facet.necessary_gap) }}</p>
      <p v-if="facet.score !== null && !plan" class="evidence-state">{{ facet.necessary_gap ? '存在已证实的必要缺口，按最低值计分' : '已评任务等权计分' }}；任务分范围 {{ facet.minimum }}—{{ facet.maximum }}；缺证与不适用不补零。</p>
    </details>
    <p v-if="plan" class="evidence-state">{{ aggregationFormula(value.facets.map(f => ({exact:f.exact,weight:plan!.facets.find(d=>d.code===f.code)!.weight})),plan.scoring.facet_aggregation,value.score ?? null,value.facets.some(f=>f.necessary_gap)) }}</p>
    <details class="score-scale"><summary>等级与计分刻度</summary><p v-for="(score,level) in value.level_scores" :key="level">等级 {{ level }}：{{ score }} 分</p><p>{{ plan ? `任务汇总：${methods[plan.scoring.task_aggregation]}；判据汇总：${methods[plan.scoring.facet_aggregation]}。` : "先汇总各任务的同一判据，再将适用判据等权汇总。" }}计算使用未舍入数值，最终显示一位小数。</p></details>
  </div>
</template>
<script setup lang="ts">
import ProcessEvidence from './ProcessEvidence.vue'
import { scoreCalculation, aggregationFormula, type ReviewPlan, type ProcessCitation, type QualityScore, type QualityFacetRule } from './processReport'
defineProps<{ value: QualityScore; citations: Record<string, ProcessCitation>; definitions?: Record<string, QualityFacetRule>; plan?: ReviewPlan }>()
const methods:Record<string,string>={mean:'等权平均',median:'中位数',minimum:'最低值',weighted_mean:'按方案权重平均'}
const states = { unobservable: '可评依据不足，未计分', not_applicable: '当前任务不适用，未计分' }
const evidenceStates = { sufficient: '依据充分', partial: '部分可见', insufficient: '依据不足' }
</script>
<style scoped>
.quality-breakdown{margin:18px 0}.quality-facet{border-top:1px solid rgb(229 231 235);padding:10px 0}.quality-facet>summary{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 16px;font-size:14px;cursor:pointer}.quality-facet small{grid-column:1/-1;color:rgb(107 114 128);font-size:12px;font-weight:400}.criterion,.evidence-state,.score-scale{color:rgb(107 114 128);font-size:12px;margin-top:8px}.quality-observation{border-left:2px solid rgb(209 213 219);padding-left:16px;margin:14px 0;overflow-wrap:anywhere}h4{font-size:14px;font-weight:600}.judgment-state{font-size:13px;margin:4px 0;color:rgb(4 120 87)}p+p{margin-top:7px}ul{padding-left:18px;list-style:disc;font-size:12px;color:rgb(107 114 128);margin-top:8px}.score-scale>summary,.responsibility>summary{cursor:pointer;color:rgb(4 120 87)}summary:focus-visible{outline:2px solid rgb(4 120 87);outline-offset:4px}:global(.dark) .quality-facet,:global(.dark) .quality-observation{border-color:rgb(55 65 81)}
.facet-name::before{content:'▸';color:rgb(4 120 87);margin-right:7px}
.quality-facet[open]>summary .facet-name::before{content:'▾'}
.excellence-proof blockquote{margin-top:8px;white-space:pre-wrap;overflow-wrap:anywhere;color:rgb(75 85 99)}
</style>
