// 对应 rebuild/report.py 的真实报告合同；不复用旧日评分或推测字段。
export interface ProcessCitation {
  id: string
  record_id: string
  protocol_role: string
  kind: string
  attribution: 'person_instruction' | 'provided_material' | 'agent_control' | 'mixed' | 'uncertain' | null
  captured_at: string
  occurred_at: null
  timestamp_basis: 'audit_capture'
  quote: string | null
  observation: 'empty_content' | 'truncated' | 'occurrence' | null
  context: { start: number; end: number; total_chars: number; text: string; complete: boolean }
  proof: { start?: number; end?: number; body_sha256?: string; event_id: string }
  limitations: string[]
}
export interface ProcessBehavior {
  id: string
  task_id: string
  need: string
  behavior: string
  reason: string
  effect: 'support' | 'shortfall' | 'unresolved'
  // 早期研究候选未声明证据阶段；新周期合同显式保存，不猜测旧记录。
  evidence_stage?: keyof typeof evidenceStageLabel
  fact_ids?: string[]
  context_fact_ids?: string[]
  focuses?: { fact_id: string; quote: string }[]
  support: string[]
  counter: string[]
  responsibility: { knowable: string; controllable: string; alternative: string; impact: string; refs: string[] } | null
  limitations: string[]
}
export interface ProcessItem {
  item_code: string
  dimension_code?: string
  name: string
  criterion: string
  state: 'scored' | 'no_opportunity' | 'unobservable' | 'unattributed' | 'needs_review' | 'data_pending' | 'linked'
  score: number | null
  summary: string
  band_reason: string
  adjacent_band_reason: string | null
  assessments: ProcessBehavior[]
  linked_items: string[]
  limitations: string[]
  blocking: boolean
  necessary_gap: boolean
  efficiency_cases?: EfficiencyCase[]
  quality_score?: QualityScore
}
export interface QualityScore {
  score?:string|null
  version: string
  exact: string | null
  level_scores: Record<string, number>
  facets: { code: string; name: string; criterion: string; exact: string | null; score: string | null; observed_tasks: number; eligible_tasks: number; unobservable_tasks: number; not_applicable_tasks: number; minimum: string | null; maximum: string | null; necessary_gap?: boolean }[]
  observations: {
    task_id: string; task_title: string; facet_code: string
    state: 'scored' | 'unobservable' | 'not_applicable'; level: number | null; level_name: string | null; score: string | null
    reason: string; case_ids: string[]; refs: string[]
    evidence_state: 'sufficient' | 'partial' | 'insufficient'; evidence_note: string; limitations: string[]
    responsibility: { knowable: string; controllable: string; alternative: string; impact: string; refs: string[] } | null
    excellence?: { baseline: string; baseline_refs: string[]; improvement: string; why_exceptional: string; source_id: string; quote: string } | null
  }[]
}
export interface QualityFacetRule { item_code: string; name: string; criterion: string; anchors: string[] | Record<string,string> }
export interface EfficiencyCase {
  id: string
  task: string
  goal: string
  capability_kind: 'skill' | 'mcp' | 'workflow' | 'direct_model'
  capability_name: string
  workflow_origin: 'personal_preset' | 'existing_workflow' | 'agent_planned' | 'none'
  trigger_mode: 'command' | 'named_language' | 'task_implicit' | 'agent_selected' | 'standing_delegation' | 'direct_request' | 'activation_observed'
  trigger: string
  trigger_refs: string[]
  definition: string
  definition_refs: string[]
  execution_state: 'planned' | 'invoked' | 'partial' | 'completed' | 'failed' | 'not_recorded'
  steps: { name: string; state: EfficiencyCase['execution_state']; refs: string[] }[]
  execution_refs: string[]
  effect: string
  limitations: string[]
  use_role?: 'applied' | 'material_only' | 'planned_only' | 'available_only' | 'uncertain'
  application_review?: string
}
export interface ProcessTask {
  id: string
  title: string
  goal: string
  goal_state: 'observed' | 'inferred' | 'unresolved'
  goal_refs: string[]
  process: { id?: string; evidence_stage?: keyof typeof evidenceStageLabel; subject: 'person_instruction' | 'submitted_material' | 'assistant_claim' | 'tool_feedback' | 'background' | 'unknown'; text: string; refs: string[] }[]
  outcome: string
  outcome_refs: string[]
  limitations: string[]
}
export interface ProcessQualityIssue {
  task_id: string
  section: 'goal' | 'outcome' | 'limitations'
  status: 'revise' | 'uncertain'
  reason: string
  issues: string[]
  review_sha256: string
}
export interface ProcessReviewDisposition {
  target_type: 'judgment' | 'item'
  target_id: string
  decision: 'accepted' | 'retained' | 'unresolved'
  claim_action: 'exclude' | 'revise' | 'not_applicable'
  reason: string
  fact_ids: string[]
  item_code: string
}
export interface ProcessReport {
  version: 'zhiyongli-plan-report-v1' | 'zhiyongli-process-report-20261127.1' | 'zhiyongli-process-report-20261128.2' | 'zhiyongli-process-report-20261129.3'
  scheme?: { id: string; version: string; name: string; sha256: string }
  status: 'research_candidate' | 'approved' | 'validated'
  model: 'deepseek-v4.1-flash-local'
  period: { start: string; end: string; scope_kind: 'study_batch' | 'production_period'; timestamp_basis: 'audit_capture' }
  summary: string
  efficiency_review?: { version: string; baseline_sha256: string; frozen_pmj_sha256: string; previous_e: string | null; current_e: string | null; scope: 'E_only'; application_check?: string; first_candidate_sha256?: string; excluded_cases?: { id: string; name: string; role: string; reason: string; source_ids: string[] }[] }
  scoring_review?: { version: string; scope: 'E_only' | 'PMJ_only'; baseline_sha256: string; weights: Record<string, number>; previous_weights: Record<string, number>; baseline_total: string | null; weight_only_total: string | null; current_total: string | null; judgment_count: number; judgments_sha256: string; inherited_dimensions: string[]; aggregation: 'task_then_facet_then_item'; source_scope: string; comparison_kind?: 'top_anchor_calibration'; source_sha256?: string; reviewed_tasks?: number; semantic_review_sha256?: string }
  calculation: {
    status: 'scored' | 'observation_only' | 'data_pending'
    exact: string | null
    score: string | null
    rating: string | null
    dimensions: { code: string; score: string | null; exact: string | null; scored_items: number; necessary_gap: boolean }[]
  }
  rule: { rule_id: string; sha256: string; items: { item_code: string; dimension_code?: string; name: string; criterion: string }[]; plan?: ReviewPlan; quality_facets?: Record<string, QualityFacetRule>; weights?: Record<string, string> }
  items: ProcessItem[]
  tasks: ProcessTask[]
  citations: Record<string, ProcessCitation>
  dimension_names: Record<string, string>
  limitations: string[]
  coverage: {
    frozen_records: number; fact_records: number; unprocessed_records: number; source_complete: boolean; all_facts_ready: boolean
    task_package?: {
      version: string; source_records: number; candidate_inputs: number; unique_input_texts: number
      analyzed_tasks: number; evidence_records: number; all_records_indexed: boolean; all_records_deeply_read: boolean
    }
    sampling?: {
      version: string; population_records: number; population_candidate_inputs: number
      selected_records: number; selected_candidate_inputs: number
      windows: { date: string; session_id: string; request_rows: number[]; candidate_inputs: number }[]
      limitation: string
    }
  }
  semantic_validation: 'not_independently_verified'
  execution?: { phase: string; state: string; reason: string; facts_complete: boolean }
  quality_issues?: ProcessQualityIssue[]
  reconsideration?: {
    attempt: 1
    parent_candidate_sha256: string
    review_sha256: string
    affected_items: string[]
    review_dispositions: ProcessReviewDisposition[]
    limitation: string
  }
  quality_review?: {
    status: 'needs_review' | 'completed'
    candidate_sha256: string
    review_sha256: string
    findings: { target_type: 'input' | 'task' | 'fact' | 'judgment' | 'item'; target_id: string; status: 'supported' | 'revise' | 'uncertain'; reason: string; issues: string[] }[]
    limitations: string[]
  }
  fact_constraints?: Record<string, {
    possible_stages: (keyof typeof evidenceStageLabel)[]
    blocked: boolean
    status: 'supported' | 'revise' | 'uncertain'
    reason: string
    stage_reason: string
    extraction_stage: keyof typeof evidenceStageLabel
    review_stage: keyof typeof evidenceStageLabel
  }>
  // v1早期研究候选没有账户字段；v2从冻结索引写入，不根据名称或目录推断。
  source: { user_id?: string; case_id: string; candidate_sha256: string; implementation_manifest_sha256: string; task_associations_sha256?: string }
  sha256: string
}

export const processStateText: Record<ProcessItem['state'], string> = {
  scored: '已评分', no_opportunity: '无适用机会', unobservable: '可评依据不足', unattributed: '归属待核',
  needs_review: '待复核', data_pending: '评审待完成', linked: '关联其他分项',
}
// 只翻译评审摘要中的已定义术语，原始引用及证明保持原样。
export function processNarrative(value: string) {
  const labels: Record<string, string> = {
    ...processStateText, observation_only: '分维评价', observed_scope_only: '仅依据本期可观察内容',
    source_records: '来源记录数', candidate_inputs: '候选输入数', unique_input_texts: '不同输入正文数',
    capture_is_not_full_conversation: '该条采集记录未包含完整对话',
  }
  return value.replace(/\b(?:unobservable|data_pending|needs_review|no_opportunity|unattributed|linked|scored|observation_only|observed_scope_only|source_records|candidate_inputs|unique_input_texts|capture_is_not_full_conversation)\b/g, term => labels[term])
}
export const evidenceStageLabel = {
  current_instruction: '当前要求与安排', provided_material: '实际提供的材料', explicit_choice: '已作出的选择',
  test_design: '核验设计', feedback_response: '反馈后的处理', result_decision: '对结果的处置',
  future_requirement: '未来功能要求', unresolved: '行为性质待核',
  agent_execution: 'AI或工具活动', background: '引用背景', mixed: '多种证据性质',
}

export function citationLabel(citation: ProcessCitation) {
  if (citation.kind === 'draft') return '未发送草稿'
  if (citation.protocol_role === 'system' || citation.protocol_role === 'developer') return '调用背景'
  if (citation.attribution === 'person_instruction') return '本人要求'
  if (citation.attribution === 'provided_material') return '提交材料'
  if (citation.attribution === 'mixed') return '本人要求与附带内容'
  if (citation.attribution === 'agent_control') return '自动控制内容'
  if (citation.kind === 'tool_result') return '工具反馈'
  if (citation.protocol_role === 'assistant') return 'AI记录'
  return '归属待核'
}

export function citationContext(citation: ProcessCitation) {
  const text = Array.from(citation.context.text)
  if (citation.proof.start === undefined || citation.proof.end === undefined) return { before: citation.context.text, quote: '', after: '' }
  const start = citation.proof.start - citation.context.start
  const end = citation.proof.end - citation.context.start
  return { before: text.slice(0, start).join(''), quote: text.slice(start, end).join(''), after: text.slice(end).join('') }
}

export function processReference(task: ProcessTask, id: string) {
  if (id === task.id) return { kind: 'goal', label: '目标', target: `task-${task.id}` }
  if (id === `${task.id}:outcome`) return { kind: 'outcome', label: '可见结果', target: `outcome-${task.id}` }
  const index = task.process.findIndex(fact => fact.id === id)
  if (index >= 0) return { kind: 'fact', label: `事实 ${index + 1}`, target: `fact-${id}` }
  return { kind: 'unresolved', label: '引用未匹配', target: null }
}

// 只展示后端已核的精确输入和结果，不在页面重新计算业务分数。
export function scoreCalculation(values: (string | null)[], score: string | number | null, minimum = false): string | null {
  const terms = values.filter((value): value is string => value !== null)
  if (score === null || terms.length === 0) return null
  const expression = minimum ? `最低值（${terms.join('，')}）` : `（${terms.join(' + ')}）÷ ${terms.length}`
  return `${expression} ≈ ${score} 分`
}

export function weightPercentage(weight: string): number {
  const [numerator, denominator = '1'] = weight.split('/')
  return Number(numerator) * 100 / Number(denominator)
}

export interface ReviewPlan {
  dimensions: { code:string; name:string; weight:string }[]
  items: { code:string; dimension:string; weight:string }[]
  facets: { code:string; item:string; weight:string }[]
  scoring: { task_aggregation:string; facet_aggregation:string; dimension_aggregation:string; missing_dimensions:string; minimum_coverage:string }
}
export function itemInDimension(item:{item_code:string;dimension_code?:string},code:string,scheme=false) {
  return scheme ? item.dimension_code===code : item.item_code.startsWith(code)
}
export function aggregationFormula(values:{exact:string|null;weight:string}[],method:string,score:string|number|null,gap=false) {
  const observed=values.filter(v=>v.exact!==null)
  if(score===null || !observed.length)return null
  if(gap || method==='minimum')return `最低值（${observed.map(v=>v.exact).join('，')}）≈ ${score} 分`
  if(method==='median')return `中位数（${observed.map(v=>v.exact).join('，')}）≈ ${score} 分`
  if(method==='mean')return scoreCalculation(observed.map(v=>v.exact),score)
  return `［${observed.map(v=>`（${v.exact}）×（${v.weight}）`).join(' + ')}］÷［${observed.map(v=>v.weight).join(' + ')}］≈ ${score} 分`
}
