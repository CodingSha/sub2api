<template>
  <article class="process-report">
    <header class="report-overview">
      <div class="period-row"><span>{{ report.period.start.slice(0, 10) }} — {{ lastDay }}</span><span class="review-status" :class="{ 'review-completed': report.status === 'validated' && !report.execution }">{{ report.execution ? '评审未完成' : report.status === 'validated' ? '评审完成' : report.status === 'approved' ? '已审核' : report.coverage.sampling || report.coverage.task_package ? report.calculation.status === 'data_pending' ? '待复核' : '待验收' : '研究候选' }}<template v-if="report.status === 'research_candidate' && !report.coverage.sampling && !report.coverage.task_package"> · {{ reviewState }}</template></span></div>
      <p v-if="report.scheme" class="sampling-scope">{{ report.scheme.name }} · {{ report.scheme.version }}</p>
      <p v-if="report.coverage.sampling" class="sampling-scope">抽样评审 · {{ report.coverage.sampling.windows.length }} 个工作片段 · <a :href="`#${readerId}-scope`">查看取证范围</a></p>
      <p v-else-if="isPmjCalibration" class="sampling-scope">P/M/J 定向校准 · {{ report.scoring_review?.reviewed_tasks }} 个取证任务 · <a :href="`#${readerId}-scope`">查看取证范围</a></p>
      <p v-else-if="report.efficiency_review" class="sampling-scope">使用效率定向试评 · {{ efficiencyCaseCount }} 个能力与流程案例 · <a :href="`#${readerId}-scope`">查看取证范围</a></p>
      <p v-else-if="report.coverage.task_package" class="sampling-scope">任务过程评审 · {{ report.coverage.task_package.analyzed_tasks }} 个已取证任务 · <a :href="`#${readerId}-scope`">查看取证范围</a></p>
      <div class="score-line"><strong v-if="report.calculation.score !== null">{{ report.calculation.score }}</strong><span v-else class="score-pending">{{ scoreStateText }}</span><span v-if="report.calculation.score !== null">{{ report.status !== 'research_candidate' ? '综合分' : '候选综合分' }}</span></div>
      <p v-if="report.calculation.rating !== null" class="report-rating">评级 {{ report.calculation.rating }}</p>
      <details v-if="report.rule.weights && !report.scoring_review" class="score-calculation"><summary>总分计算与权重</summary>
        <p>{{ report.calculation.dimensions.map(({code}) => `${report.dimension_names[code]} ${weightPercentage(report.rule.weights![code])}%`).join(' · ') }}</p>
        <p v-if="totalFormula">{{ totalFormula }}</p><p v-else>{{ report.rule.plan?.scoring.missing_dimensions === 'covered_weight' ? `按方案覆盖权重达到 ${weightPercentage(report.rule.plan.scoring.minimum_coverage)}% 后归一计算；缺证不补零。` : report.scheme ? '全部方案维度均可评才形成综合分；缺证不补零。' : '四个维度均可评才形成综合分；缺证不补零，不重新分配权重。' }}</p>
        <p>计算使用精确值，分数显示一位小数；算式中的分数形式保留未舍入值。</p>
      </details>
      <p :id="`${readerId}-conclusion`" class="period-conclusion" :class="{ 'conclusion-collapsed': report.summary.length > 280 && !conclusionExpanded }">{{ processNarrative(report.summary) }}</p>
      <p v-if="isPmjCalibration" class="sampling-scope">E沿用上一轮校准结果：{{ report.calculation.dimensions.find(dimension => dimension.code === 'E')?.score ?? '—' }}</p>
      <p v-else-if="report.efficiency_review" class="sampling-scope">P/M/J沿用 · 规则更新对照：原E {{ report.efficiency_review.previous_e ?? '—' }} / 本次E {{ report.efficiency_review.current_e ?? '—' }}</p>
      <template v-if="report.scoring_review">
        <p class="sampling-scope">评分权重：{{ Object.entries(report.scoring_review.weights).map(([code,weight]) => `${report.dimension_names[code]} ${weight}%`).join(' · ') }}</p>
        <p v-if="report.scoring_review.comparison_kind === 'top_anchor_calibration'" class="sampling-scope">标尺校准对照：原综合分 {{ report.scoring_review.baseline_total ?? '—' }} · 本次综合分 {{ report.scoring_review.current_total ?? '—' }}</p>
        <p v-else class="sampling-scope">原综合分 {{ report.scoring_review.baseline_total ?? '—' }} · 仅改权重 {{ report.scoring_review.weight_only_total ?? '—' }} · 本次综合分 {{ report.scoring_review.current_total ?? '—' }}</p>
        <p class="sampling-scope">{{ report.scoring_review.source_scope }}</p>
      </template>
      <button v-if="report.summary.length > 280" type="button" class="conclusion-toggle" :aria-expanded="conclusionExpanded" :aria-controls="`${readerId}-conclusion`" @click="conclusionExpanded = !conclusionExpanded">{{ conclusionExpanded ? '收起结论' : '展开结论' }}</button>
      <div class="dimension-summary">
        <a v-for="dimension in report.calculation.dimensions" :key="dimension.code" :href="`#${readerId}-items-${dimension.code}`">
          <span>{{ report.dimension_names[dimension.code] }}</span><strong>{{ dimension.score ?? '—' }}</strong>
          <small v-if="report.execution">评审未完成</small><small v-else>{{ dimension.scored_items }} / {{ report.rule.items.filter(item => itemInDimension(item, dimension.code, !!report.scheme)).length }} 项可评</small>
        </a>
      </div>
    </header>

    <CapabilityRadar v-if="report.scheme" :dimensions="report.calculation.dimensions.map(d => ({...d,name:report.dimension_names[d.code]}))" />
    <div class="report-reading">
      <nav class="report-index" aria-label="报告目录">
        <a v-if="report.tasks.length" :href="`#${readerId}-tasks`">本期工作过程</a>
        <a v-for="dimension in report.calculation.dimensions" :key="dimension.code" :href="`#${readerId}-items-${dimension.code}`">{{ report.dimension_names[dimension.code] }}</a>
        <a :href="`#${readerId}-scope`">评价范围</a>
      </nav>
      <div class="report-main">
        <section v-if="report.tasks.length" :id="`${readerId}-tasks`" class="report-chapter">
          <h2>本期工作过程</h2>
          <article v-for="task in report.tasks" :id="`${readerId}-task-${task.id}`" :key="task.id" class="task-article">
            <h3>{{ task.title }}<small v-if="task.goal_state !== 'observed'">{{ task.goal_state === 'inferred' ? '目标为推断' : '目标待核' }}</small></h3>
            <p class="task-goal">{{ task.goal }}</p>
            <ProcessEvidence :ids="task.goal_refs" :citations="report.citations" />
            <details v-if="fieldIssues(task.id, 'goal').length" class="fact-review" open><summary>目标说明待复核</summary><p v-for="issue in fieldIssues(task.id, 'goal')" :key="issue.review_sha256">{{ issue.status === 'revise' ? '需修订' : '待核' }}：{{ issue.reason }}</p></details>
            <details :id="`${readerId}-process-${task.id}`" class="full-process"><summary>完整过程 · {{ task.process.length }} 条事实</summary>
            <ol class="process-steps">
              <li v-for="(fact, index) in task.process" :id="fact.id ? `${readerId}-fact-${fact.id}` : undefined" :key="fact.id ?? index">
                <span class="actor-label">{{ index + 1 }} · {{ actorText[fact.subject] }}</span>
                <span v-if="fact.evidence_stage" class="evidence-stage">{{ evidenceStageLabel[fact.evidence_stage] }}</span>
                <p>{{ fact.text }}</p><ProcessEvidence :ids="fact.refs" :citations="report.citations" />
                <details v-if="fact.id && report.fact_constraints?.[fact.id]?.status !== undefined && report.fact_constraints[fact.id].status !== 'supported'" class="fact-review">
                  <summary>{{ report.fact_constraints[fact.id].blocked ? '本条事实待复核' : '证据性质存在分歧' }}</summary>
                  <p>{{ report.fact_constraints[fact.id].reason }}</p>
                  <p>初步整理：{{ evidenceStageLabel[report.fact_constraints[fact.id].extraction_stage] }}；复查：{{ evidenceStageLabel[report.fact_constraints[fact.id].review_stage] }}。</p>
                </details>
              </li>
            </ol>
            </details>
            <div :id="`${readerId}-outcome-${task.id}`" class="task-outcome"><h4>可见结果</h4><p>{{ task.outcome }}</p><ProcessEvidence :ids="task.outcome_refs" :citations="report.citations" />
              <details v-if="fieldIssues(task.id, 'outcome').length" class="fact-review" open><summary>结果说明待复核</summary><p v-for="issue in fieldIssues(task.id, 'outcome')" :key="issue.review_sha256">{{ issue.status === 'revise' ? '需修订' : '待核' }}：{{ issue.reason }}</p></details>
            </div>
            <details v-if="task.limitations.length || fieldIssues(task.id, 'limitations').length" class="report-limitations" :open="fieldIssues(task.id, 'limitations').length > 0">
              <summary>本项资料边界<span v-if="fieldIssues(task.id, 'limitations').length" class="field-pending"> · 说明待复核</span></summary>
              <template v-if="fieldIssues(task.id, 'limitations').length">
                <p v-for="issue in fieldIssues(task.id, 'limitations')" :key="issue.review_sha256" class="field-pending">{{ issue.status === 'revise' ? '需修订' : '待核' }}：{{ issue.reason }}</p>
                <details class="original-field"><summary>原整理内容</summary><ul><li v-for="limit in task.limitations" :key="limit">{{ limit }}</li></ul></details>
              </template>
              <ul v-else><li v-for="limit in task.limitations" :key="limit">{{ limit }}</li></ul>
            </details>
          </article>
        </section>

        <section v-for="dimension in report.calculation.dimensions" :id="`${readerId}-items-${dimension.code}`" :key="dimension.code" class="report-chapter">
          <h2>{{ report.dimension_names[dimension.code] }}<span class="chapter-score">{{ dimension.score ?? '—' }}</span></h2>
          <p v-if="dimensionFormula(dimension)" class="dimension-calculation">维度计算：{{ dimensionFormula(dimension) }}</p>
          <details v-if="dimension.code === 'E' && report.efficiency_review?.excluded_cases?.length" class="fact-review excluded-efficiency">
            <summary>本次未计分的线索 · {{ report.efficiency_review.excluded_cases.length }}</summary>
            <div v-for="value in report.efficiency_review.excluded_cases" :key="value.id"><h4>{{ value.name }}</h4><p>{{ value.reason }}</p><ProcessEvidence :ids="value.source_ids" :citations="report.citations" /></div>
          </details>
          <details v-for="item in report.items.filter(item => itemInDimension(item, dimension.code, !!report.scheme))" :key="item.item_code" class="item-article" :open="item.score !== null || itemDispositions(item).length > 0">
            <summary><span>{{ item.name }}</span><strong v-if="item.score !== null">{{ item.score }} 分</strong><span v-else class="item-state">{{ processStateText[item.state] }}</span></summary>
            <p class="item-standard">评价标准：{{ item.criterion }}</p>
            <p class="item-summary">{{ item.summary }}</p>
            <QualityScoreBreakdown v-if="item.quality_score" :value="item.quality_score" :citations="efficiencyCitations" :definitions="report.rule.quality_facets" :plan="report.rule.plan" />
            <EfficiencyEvidence v-for="value in item.efficiency_cases ?? []" :key="value.id" :value="value" :citations="efficiencyCitations" />
            <details v-for="behavior in item.assessments" :key="behavior.id" class="behavior-reading">
              <summary>{{ behavior.reason }}</summary>
              <a class="task-reference" :href="`#${readerId}-task-${behavior.task_id}`">{{ taskTitle(behavior.task_id) }}</a>
              <span v-if="behavior.evidence_stage" class="evidence-stage">{{ evidenceStageLabel[behavior.evidence_stage] }}</span>
              <span v-if="behavior.fact_ids?.length" class="fact-links">依据：<template v-for="id in behavior.fact_ids" :key="id"><a v-if="reference(behavior.task_id, id).target" :href="`#${readerId}-${reference(behavior.task_id, id).target}`" @click="revealProcess(behavior.task_id, id)">{{ reference(behavior.task_id, id).label }}</a><span v-else class="field-pending">{{ reference(behavior.task_id, id).label }}</span></template></span>
              <span v-if="behavior.context_fact_ids?.length" class="fact-links">情境：<template v-for="id in behavior.context_fact_ids" :key="id"><a v-if="reference(behavior.task_id, id).target" :href="`#${readerId}-${reference(behavior.task_id, id).target}`" @click="revealProcess(behavior.task_id, id)">{{ reference(behavior.task_id, id).label }}</a><span v-else class="field-pending">{{ reference(behavior.task_id, id).label }}</span></template></span>
              <p class="behavior-need">当时需要：{{ behavior.need }}</p><p>{{ behavior.behavior }}</p>
              <ProcessEvidence :ids="behavior.support" :citations="report.citations" />
              <div v-if="behavior.counter.length" class="counter-evidence"><h4>反证与范围限制</h4><ProcessEvidence :ids="behavior.counter" :citations="report.citations" /></div>
              <details v-if="behavior.responsibility" class="responsibility"><summary>不足的归责依据</summary><p>{{ behavior.responsibility.knowable }}</p><p>{{ behavior.responsibility.controllable }}</p><p>{{ behavior.responsibility.alternative }}</p><p>{{ behavior.responsibility.impact }}</p><ProcessEvidence :ids="behavior.responsibility.refs" :citations="report.citations" /></details>
              <ul v-if="behavior.limitations.length" class="behavior-limits"><li v-for="limit in behavior.limitations" :key="limit">{{ limit }}</li></ul>
            </details>
            <div class="band-reason"><h4>{{ item.quality_score ? '评分计算' : item.score === null ? '本项处置依据' : '档位依据' }}</h4><p v-if="item.quality_score && item.score !== null && !report.scheme">{{ scoreCalculation(item.quality_score.facets.map(facet => facet.exact), item.score, item.necessary_gap) }}</p><p>{{ item.band_reason }}</p><template v-if="item.adjacent_band_reason !== null"><h4>相邻档判断</h4><p>{{ item.adjacent_band_reason }}</p></template></div>
            <details v-if="itemFindings(item).length" class="fact-review" open><summary>复查意见 · {{ itemFindings(item).length }} 项</summary><p v-for="finding in itemFindings(item)" :key="`${finding.target_type}-${finding.target_id}`">{{ finding.status === 'revise' ? '需修订' : '待核' }}：{{ finding.reason }}</p></details>
            <details v-if="itemDispositions(item).length" class="fact-review" open><summary>复查处置 · {{ itemDispositions(item).length }} 项</summary>
              <div v-for="row in itemDispositions(item)" :key="`${row.target_type}-${row.target_id}`">
                <p>{{ dispositionLabel(row) }}：{{ row.reason }}</p>
                <span class="fact-links disposition-links">依据：<template v-for="source in dispositionSources(row)" :key="source.id"><a v-if="source.target" :href="`#${readerId}-${source.target}`" @click="source.taskId && revealProcess(source.taskId, source.id)">{{ source.label }}</a><span v-else>{{ source.label }}</span></template></span>
              </div>
            </details>
            <p v-if="item.linked_items.length && !(report.efficiency_review && !item.item_code.startsWith('E'))" class="related-items">主要评价归属：{{ item.linked_items.map(code => report.rule.items.find(rule => rule.item_code === code)!.name).join('、') }}</p>
            <ul v-if="item.limitations.length" class="behavior-limits"><li v-for="limit in item.limitations" :key="limit">{{ limit }}</li></ul>
          </details>
        </section>

        <section :id="`${readerId}-scope`" class="report-chapter scope-chapter"><h2>评价范围</h2>
          <template v-if="report.coverage.sampling">
            <p class="sampling-dates">抽样日期：{{ [...new Set(report.coverage.sampling.windows.map(window => window.date))].join('、') }}</p>
            <p>{{ report.coverage.sampling.limitation }}</p>
          </template>
          <template v-if="isPmjCalibration">
            <p>P/M/J：本次校准 {{ report.scoring_review?.reviewed_tasks }} 个已有取证任务；E：沿用上一轮 {{ efficiencyCaseCount }} 个能力与流程案例的评判。</p>
            <p>{{ report.coverage.frozen_records }} 条来源保留可查；本次定向校准不代表逐条深读全部记录。</p>
          </template>
          <template v-else-if="report.efficiency_review">
            <p>本次E取证 {{ efficiencyCaseCount }} 个能力与流程案例；P/M/J的判断与原取证记录沿用。</p>
            <p>{{ report.coverage.frozen_records }} 条来源保留可查；本次定向补读不代表逐条深读全部记录。</p>
          </template>
          <template v-else-if="report.coverage.task_package">
            <p>{{ report.coverage.task_package.source_records }} 条来源记录已建立索引 · {{ report.coverage.task_package.candidate_inputs }} 条候选输入可检索</p>
            <p>{{ report.coverage.task_package.analyzed_tasks }} 个任务已取证 · {{ report.coverage.task_package.evidence_records }} 条记录用于事实依据；其余原文保留可查。</p>
          </template>
          <p v-else>{{ report.coverage.frozen_records }} 条来源记录 · {{ report.tasks.length }} 个已整理目标<span v-if="report.coverage.unprocessed_records"> · {{ report.coverage.unprocessed_records }} 条待处理</span></p>
          <ul><li v-for="limit in report.limitations" :key="limit">{{ processNarrative(limit) }}</li></ul>
          <details v-if="report.rule.plan"><summary>本报告采用的方案</summary><p>{{ report.scheme?.name }} · {{ report.scheme?.version }}</p><p v-for="item in report.rule.items" :key="item.item_code">{{ item.name }}：{{ item.criterion }}</p></details>
          <details><summary>报告版本</summary><p>{{ report.rule.rule_id }}</p><p>{{ report.version }}</p></details>
        </section>
      </div>
    </div>
  </article>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId } from 'vue'
import ProcessEvidence from './ProcessEvidence.vue'
import EfficiencyEvidence from './EfficiencyEvidence.vue'
import CapabilityRadar from './CapabilityRadar.vue'
import QualityScoreBreakdown from './QualityScoreBreakdown.vue'
import { evidenceStageLabel, processNarrative, processReference, processStateText, scoreCalculation, weightPercentage, itemInDimension, aggregationFormula, type ProcessItem, type ProcessQualityIssue, type ProcessReport, type ProcessReviewDisposition } from './processReport'
const props = defineProps<{ report: ProcessReport }>()
const readerId = useId()
const conclusionExpanded = ref(false)
const totalFormula = computed(() => {
  const { calculation, rule } = props.report
  if (rule.plan) return aggregationFormula(calculation.dimensions.map(d=>({exact:d.exact,weight:rule.weights![d.code]})), 'weighted_mean', calculation.score)
  if (calculation.score === null || !rule.weights || calculation.dimensions.some(dimension => dimension.exact === null)) return null
  return calculation.dimensions.map(dimension => `（${dimension.exact}）× ${weightPercentage(rule.weights![dimension.code])}%`).join(' + ') + ` ≈ ${calculation.score} 分`
})
const dimensionFormula = (dimension: ProcessReport['calculation']['dimensions'][number]) => {
  const items = props.report.items.filter(item => itemInDimension(item, dimension.code, !!props.report.scheme) && item.score !== null)
  if (items.some(item => !item.quality_score)) return null
  const plan=props.report.rule.plan
  return plan ? aggregationFormula(items.map(i=>({exact:i.quality_score!.exact,weight:plan.items.find(d=>d.code===i.item_code)!.weight})),plan.scoring.dimension_aggregation,dimension.score,dimension.necessary_gap) : scoreCalculation(items.map(item => item.quality_score!.exact), dimension.score, dimension.necessary_gap)
}
const isPmjCalibration = computed(() => props.report.scoring_review?.scope === 'PMJ_only')
const efficiencyCaseCount = computed(() => new Set(props.report.items.flatMap(item => item.efficiency_cases?.map(value => value.id) ?? [])).size)
const efficiencyCitations = computed(() => {
  // 相同冻结事件沿用已有归属；新增事件缺乏归属证明时继续明确显示待核。
  const known = new Map(Object.values(props.report.citations).filter(citation => citation.attribution !== null).map(citation => [citation.record_id, citation.attribution]))
  return Object.fromEntries(Object.entries(props.report.citations).map(([id, citation]) => [id,
    citation.attribution === null && known.has(citation.record_id) ? { ...citation, attribution: known.get(citation.record_id)! } : citation]))
})
const scoreStateText = computed(() => props.report.calculation.status === 'data_pending' ? '评审待完成'
  : props.report.calculation.dimensions.some(dimension => dimension.score !== null) ? '本期保留分维评价' : '本期可评依据不足')
const reviewState = computed(() => props.report.quality_review?.status === 'needs_review'
  ? props.report.quality_issues?.length ? '说明与评分待复核' : '复查存在争议'
  : props.report.quality_issues?.length ? '说明待复核' : props.report.quality_review ? '待验收' : '待复核')
const lastDay = computed(() => new Date(Date.parse(props.report.period.end) - 86400000).toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' }))
const taskTitle = (id: string) => props.report.tasks.find(task => task.id === id)!.title
const reference = (taskId: string, factId: string) => processReference(props.report.tasks.find(task => task.id === taskId)!, factId)
const fieldIssues = (taskId: string, section: ProcessQualityIssue['section']) => props.report.quality_issues?.filter(issue => issue.task_id === taskId && issue.section === section) ?? []
const revealProcess = (taskId: string, factId: string) => {
  if (reference(taskId, factId).kind !== 'fact') return
  const process = document.getElementById(`${readerId}-process-${taskId}`)
  if (process instanceof HTMLDetailsElement) process.open = true
}
const revealHashFact = () => {
  let id: string
  try { id = decodeURIComponent(window.location.hash.slice(1)) } catch { return }
  // 离线报告在Vue挂载后才生成目录目标，直达维度也须主动定位。
  if (!['fact-', 'task-', 'outcome-', 'items-'].some(prefix => id.startsWith(`${readerId}-${prefix}`))
    && !['tasks', 'scope', 'conclusion'].some(section => id === `${readerId}-${section}`)) return
  const target = document.getElementById(id)
  const process = target?.closest('details.full-process')
  if (process instanceof HTMLDetailsElement) {
    process.open = true
  }
  target?.scrollIntoView({ block: 'start' })
}
onMounted(() => { revealHashFact(); window.addEventListener('hashchange', revealHashFact) })
onUnmounted(() => window.removeEventListener('hashchange', revealHashFact))
const itemFindings = (item: ProcessItem) => props.report.quality_review?.findings.filter(finding => finding.status !== 'supported' && (finding.target_type === 'item' && finding.target_id === item.item_code || finding.target_type === 'judgment' && item.assessments.some(behavior => behavior.id === finding.target_id))) ?? []
const itemDispositions = (item: ProcessItem) => props.report.reconsideration?.review_dispositions.filter(row => row.item_code === item.item_code) ?? []
const dispositionLabel = (row: ProcessReviewDisposition) => row.decision === 'accepted'
  ? row.claim_action === 'exclude' ? '已采纳 · 排除原判断' : row.claim_action === 'revise' ? '已采纳 · 收窄原判断' : '已采纳 · 修订分项依据'
  : row.decision === 'retained' ? '仍有分歧' : '尚未核清'
const dispositionSources = (row: ProcessReviewDisposition) => row.fact_ids.map(id => {
  const task = props.report.tasks.find(task => task.id === id || task.process.some(fact => fact.id === id))
  return task ? { ...processReference(task, id), taskId: task.id, id } : { label: '引用未匹配', target: null, taskId: null, id }
})
const actorText = { person_instruction: '本人要求', submitted_material: '提交材料', assistant_claim: 'AI记录', tool_feedback: '工具反馈', background: '背景材料', unknown: '待核信息' }
</script>

<style scoped>
.process-report{color:rgb(31 41 55);font-size:14px;line-height:1.85}.report-overview{border-bottom:1px solid rgb(229 231 235);padding-bottom:24px}.period-row{display:flex;align-items:center;justify-content:space-between;gap:16px;font-size:13px;color:rgb(107 114 128)}.review-status{color:rgb(146 64 14)}.score-line{display:flex;align-items:baseline;gap:14px;margin:8px 0}.score-line>strong{font-size:54px;font-weight:650;line-height:1.3;font-variant-numeric:tabular-nums}.score-line>span{color:rgb(107 114 128)}.score-line>.score-pending{font-size:24px;font-weight:600;color:inherit}.period-conclusion{max-width:880px;margin-top:12px;font-size:15px}.dimension-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:24px;margin-top:24px}.dimension-summary a{display:grid;grid-template-columns:1fr auto;align-items:center;gap:4px 16px;text-decoration:none;color:inherit}.dimension-summary strong{font-size:24px;font-variant-numeric:tabular-nums}.dimension-summary small{grid-column:1/-1;color:rgb(107 114 128);font-size:12px}.report-reading{display:grid;grid-template-columns:140px minmax(0,1fr);gap:32px;margin-top:28px}.report-index{position:sticky;top:24px;align-self:start;display:grid;gap:4px;font-size:13px}.report-index a{padding:5px 0;color:rgb(75 85 99)}.report-main{min-width:0;max-width:920px}.report-chapter{scroll-margin-top:24px;margin-bottom:40px}.report-chapter h2{display:flex;justify-content:space-between;align-items:baseline;font-size:20px;font-weight:600;margin-bottom:18px}.chapter-score{font-size:24px;font-variant-numeric:tabular-nums}.task-article+.task-article{border-top:1px solid rgb(229 231 235);margin-top:24px;padding-top:24px}h3{font-size:17px;font-weight:600}h3 small{font-size:12px;font-weight:400;color:rgb(146 64 14);margin-left:12px}.task-goal{margin-top:8px}.process-steps{margin:20px 0 24px;padding-left:18px;border-left:2px solid rgb(229 231 235);list-style:none}.process-steps li+li{margin-top:18px}.actor-label{font-size:12px;color:rgb(107 114 128)}.task-outcome h4,.band-reason h4,.counter-evidence h4{font-size:13px;font-weight:600;margin:12px 0 4px}.report-limitations{margin-top:12px;color:rgb(107 114 128);font-size:13px}.report-limitations ul,.scope-chapter ul,.behavior-limits{list-style:disc;padding-left:18px;margin-top:8px}.item-article{border-bottom:1px solid rgb(229 231 235);padding:14px 0}.item-article>summary{display:flex;gap:16px;justify-content:space-between;cursor:pointer;font-size:15px;font-weight:600;list-style:revert}.item-state{font-size:13px;color:rgb(107 114 128);font-weight:400}.item-standard{font-size:13px;color:rgb(107 114 128);margin-top:14px}.item-summary{margin-top:12px}.behavior-reading{margin:16px 0;padding-left:16px;border-left:2px solid rgb(209 213 219)}.task-reference{color:rgb(4 120 87);font-size:13px}.behavior-need{font-size:13px;color:rgb(107 114 128);margin-top:6px}.behavior-reading p+p{margin-top:6px}.behavior-limits,.related-items,.responsibility{font-size:13px;color:rgb(107 114 128);margin-top:10px}.band-reason{margin-top:16px;margin-bottom:16px}.scope-chapter details{margin-top:16px;color:rgb(107 114 128);font-size:12px}summary:focus-visible,a:focus-visible{outline:2px solid rgb(4 120 87);outline-offset:4px}a:hover{text-decoration:underline}:global(.dark) .process-report{color:rgb(229 231 235)}:global(.dark) .report-overview,:global(.dark) .item-article,:global(.dark) .task-article,:global(.dark) .process-steps{border-color:rgb(55 65 81)}:global(.dark) .report-index a{color:rgb(156 163 175)}:global(.dark) .task-reference{color:rgb(110 231 183)}
</style>

<style scoped>
.task-article{scroll-margin-top:24px}
.evidence-stage{margin-left:12px;font-size:12px;color:rgb(107 114 128)}
.process-steps li{scroll-margin-top:24px}
.fact-review{margin-top:8px;font-size:13px;color:rgb(146 64 14)}
.fact-review p{margin-top:6px}
.fact-links{display:inline-flex;gap:8px;margin-left:12px;font-size:12px;color:rgb(107 114 128)}
.fact-links a{color:rgb(4 120 87)}
.disposition-links{margin-left:0}
.report-rating{font-weight:600}
.conclusion-collapsed{display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;overflow:hidden}
.conclusion-toggle{border:0;background:transparent;padding:4px 0;color:rgb(4 120 87);font-size:13px;cursor:pointer}
.conclusion-toggle:focus-visible{outline:2px solid rgb(4 120 87);outline-offset:4px}
.review-status.review-completed{color:rgb(4 120 87)}
.sampling-scope{margin-top:8px;font-size:13px;color:rgb(107 114 128)}
.sampling-scope a{color:rgb(4 120 87);margin-left:8px}
.sampling-dates{margin-bottom:8px}
.full-process{margin-top:16px}
.full-process>summary,.behavior-reading>summary{color:rgb(4 120 87);font-size:13px}
.task-outcome{scroll-margin-top:24px}
.field-pending{color:rgb(146 64 14)}
.score-calculation,.dimension-calculation{font-size:13px;color:rgb(107 114 128);margin:12px 0;overflow-wrap:anywhere}
.score-calculation>summary{cursor:pointer;color:rgb(4 120 87)}
.report-limitations>p,.original-field{margin-top:8px}
.original-field li{white-space:pre-wrap;overflow-wrap:anywhere}
</style>
