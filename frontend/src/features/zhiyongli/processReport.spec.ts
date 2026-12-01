import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ProcessReportReader from './ProcessReportReader.vue'
import { citationContext, citationLabel, processReference, scoreCalculation, type ProcessCitation, type ProcessReport, type ProcessTask } from './processReport'

describe('周期原文定位', () => {
  it('按Python Unicode字符坐标标出含emoji的原文，不按UTF16错位', () => {
    const citation = {
      context: { text: '前文🙂只检查，不修改', start: 100, end: 111, total_chars: 111, complete: false },
      proof: { start: 103, end: 106, event_id: 'source' },
    } as ProcessCitation
    expect(citationContext(citation)).toEqual({ before: '前文🙂', quote: '只检查', after: '，不修改' })
  })

  it('明确草稿和调用背景不会因模型归属字段而显示成本人要求', () => {
    const allegedPerson = { attribution: 'person_instruction', protocol_role: 'user', kind: 'draft' } as ProcessCitation
    expect(citationLabel(allegedPerson)).toBe('未发送草稿')
    expect(citationLabel({ ...allegedPerson, kind: 'text', protocol_role: 'system' })).toBe('调用背景')
    expect(citationLabel({ ...allegedPerson, kind: 'text' })).toBe('本人要求')
  })
})

describe('过程报告字段边界与引用', () => {
  const task: ProcessTask = {
    id: 'f1:t1', title: '核对结果', goal: '核对关键数据', goal_state: 'observed', goal_refs: [],
    process: [{ id: 'f1:t1:p1', subject: 'person_instruction', text: '要求标出数据来源', refs: [] }],
    outcome: 'AI返回数据与来源，尚未观察本人采纳', outcome_refs: [], limitations: ['损坏的整理字段 {"outcome_refs":[]}'],
  }
  const report = () => ({
    version: 'zhiyongli-process-report-20261128.2', status: 'research_candidate', model: 'deepseek-v4.1-flash-local',
    period: { start: '2026-11-16T00:00:00+08:00', end: '2026-11-23T00:00:00+08:00', scope_kind: 'study_batch', timestamp_basis: 'audit_capture' },
    summary: '说明字段待复核，已核事实保留',
    calculation: { status: 'data_pending', exact: null, score: null, rating: null, dimensions: [{ code: 'J', score: '70.0', exact: '70', scored_items: 1, necessary_gap: false }] },
    rule: { rule_id: 'test', sha256: '', items: [{ item_code: 'J1', name: '判断核验', criterion: '核验关键数据' }] },
    items: [{ item_code: 'J1', name: '判断核验', criterion: '核验关键数据', state: 'scored', score: 70, summary: '要求可核对的来源', band_reason: '核验要求具体', adjacent_band_reason: null,
      assessments: [{ id: 'b1', task_id: task.id, need: task.goal, behavior: '要求标出数据来源', reason: '要求具体', effect: 'support',
        fact_ids: ['f1:t1:p1'], context_fact_ids: ['f1:t1:outcome'], support: [], counter: [], responsibility: null, limitations: [] }],
      linked_items: [], limitations: [], blocking: false, necessary_gap: false }],
    tasks: [task], citations: {}, dimension_names: { J: '判断核验' }, limitations: [],
    coverage: { frozen_records: 2, fact_records: 2, unprocessed_records: 0, source_complete: true, all_facts_ready: true },
    semantic_validation: 'not_independently_verified', source: { case_id: 'test', candidate_sha256: '', implementation_manifest_sha256: '' }, sha256: '',
    quality_issues: [{ task_id: task.id, section: 'limitations', status: 'revise', reason: '说明混入序列化字段，需要修订', issues: ['wording'], review_sha256: 'review' }],
  }) as ProcessReport

  it('正式报告按自己的权重与未舍入值展示算式，缺维不补总分', () => {
    const value = report()
    value.rule.weights = { P: '1/4', M: '3/10', J: '1/5', E: '1/4' }
    value.dimension_names = { P: '目标表达', M: '任务掌控', J: '判断核验', E: '使用效率' }
    value.calculation = { status: 'scored', exact: '675/8', score: '84.4', rating: null, dimensions: ['P', 'M', 'J', 'E'].map(code => ({ code, exact: '675/8', score: '84.4', scored_items: 2, necessary_gap: false })) }
    const page = mount(ProcessReportReader, { props: { report: value } })
    expect(page.text()).toContain('目标表达 25% · 任务掌控 30% · 判断核验 20% · 使用效率 25%')
    expect(page.text()).toContain('（675/8）× 25%')
    expect(page.text()).toContain('≈ 84.4 分')
    page.unmount()
    value.calculation.score = null
    value.calculation.dimensions[3].exact = null
    value.calculation.dimensions[3].score = null
    const missing = mount(ProcessReportReader, { props: { report: value } })
    expect(missing.text()).toContain('四个维度均可评才形成综合分；缺证不补零，不重新分配权重。')
    expect(missing.text()).not.toContain('× 25%')
    expect(scoreCalculation(['245/3', null, '85'], '83.3')).toBe('（245/3 + 85）÷ 2 ≈ 83.3 分')
    expect(scoreCalculation([null], null)).toBeNull()
    missing.unmount()
  })

  it('P/M/J校准展示本次范围与沿用E，不再宣称P/M/J沿用', () => {
    const value = report()
    value.efficiency_review = { version: 'e-v2', baseline_sha256: '', frozen_pmj_sha256: '', previous_e: '100.0', current_e: '87.5', scope: 'E_only' }
    value.calculation.dimensions.push({ code: 'E', score: '87.5', exact: '175/2', scored_items: 2, necessary_gap: false })
    value.scoring_review = { version: 'pmj-v1', scope: 'PMJ_only', baseline_sha256: '', weights: { P: 25, M: 30, J: 20, E: 25 }, previous_weights: { P: 25, M: 30, J: 20, E: 25 }, baseline_total: '82.9', weight_only_total: '82.9', current_total: '85.1', judgment_count: 19, judgments_sha256: '', inherited_dimensions: ['E'], aggregation: 'task_then_facet_then_item', source_scope: '本次只校准已有六个取证任务，E沿用。', comparison_kind: 'top_anchor_calibration', reviewed_tasks: 6 }
    const page = mount(ProcessReportReader, { props: { report: value } })
    expect(page.text()).toContain('P/M/J 定向校准 · 6 个取证任务')
    expect(page.text()).toContain('E沿用上一轮校准结果：87.5')
    expect(page.text()).toContain(value.scoring_review.source_scope)
    expect(page.text()).not.toContain('P/M/J沿用')
    expect(page.text()).not.toContain('原E 100.0')
    page.unmount()
  })

  it('目标、过程事实和结果情境分别定位，未知编号不生成事实0', () => {
    expect(processReference(task, task.id)).toMatchObject({ label: '目标', target: 'task-f1:t1' })
    expect(processReference(task, 'f1:t1:p1')).toMatchObject({ label: '事实 1', target: 'fact-f1:t1:p1' })
    expect(processReference(task, 'f1:t1:outcome')).toMatchObject({ label: '可见结果', target: 'outcome-f1:t1' })
    expect(processReference(task, 'missing')).toMatchObject({ label: '引用未匹配', target: null })
  })

  it('抽样报告明示取证片段和日期，不显示成全量研究评审', () => {
    const value = report()
    delete value.quality_issues
    value.calculation.status = 'observation_only'
    value.coverage.sampling = {
      version: 'sampling-test', population_records: 100, population_candidate_inputs: 20,
      selected_records: 2, selected_candidate_inputs: 1,
      windows: [{ date: '2026-11-16', session_id: 'session', request_rows: [1], candidate_inputs: 1 }],
      limitation: '依据代表性工作片段，不代表逐条审核所有记录。',
    }
    const page = mount(ProcessReportReader, { props: { report: value } })
    expect(page.get('.sampling-scope').text()).toContain('1 个工作片段')
    expect(page.get('.sampling-dates').text()).toContain('2026-11-16')
    expect(page.get('.review-status').text()).toBe('待验收')
    expect(page.text()).toContain(value.coverage.sampling.limitation)
    page.unmount()
  })

  it('限制字段问题只在该字段展示，原内容可查且不污染已核事实', async () => {
    const page = mount(ProcessReportReader, { props: { report: report() }, attachTo: document.body })
    expect(page.get('.report-limitations').text()).toContain('说明混入序列化字段，需要修订')
    expect(page.get('.report-limitations').attributes('open')).toBeDefined()
    expect(page.get('.original-field').attributes('open')).toBeUndefined()
    expect(page.get('.original-field').text()).toContain('{"outcome_refs":[]}')
    expect(page.find('.process-steps .fact-review').exists()).toBe(false)
    expect(page.text()).not.toContain('事实 0')
    const resultLink = page.get('.fact-links a[href*="outcome-"]')
    expect(resultLink.text()).toBe('可见结果')
    const targetId = resultLink.attributes('href')!.slice(1)
    expect(page.get('.task-outcome').attributes('id')).toBe(targetId)
    await resultLink.trigger('click')
    expect(page.get('.full-process').attributes('open')).toBeUndefined()
    await page.get('.fact-links a[href*="fact-"]').trigger('click')
    expect(page.get('.full-process').attributes('open')).toBeDefined()
    page.unmount()
  })

  it('目标与结果的争议保留在各自字段，旧报告没有新增的待复核标记', () => {
    const value = report()
    value.quality_issues = ['goal', 'outcome'].map(section => ({ task_id: task.id, section, status: 'uncertain', reason: `${section}仍待核`, issues: ['grounding'], review_sha256: section })) as ProcessReport['quality_issues']
    const page = mount(ProcessReportReader, { props: { report: value } })
    expect(page.findAll('.fact-review').map(row => row.text())).toEqual(['目标说明待复核待核：goal仍待核', '结果说明待复核待核：outcome仍待核'])
    page.unmount()
    delete value.quality_issues
    const oldPage = mount(ProcessReportReader, { props: { report: value } })
    expect(oldPage.find('.field-pending').exists()).toBe(false)
    expect(oldPage.get('.report-limitations').text()).toContain(task.limitations[0])
    oldPage.unmount()
  })

  it('同时显示说明与评分争议，已审核状态沿用报告合同', () => {
    const value = report()
    value.quality_review = { status: 'needs_review', candidate_sha256: '', review_sha256: '', limitations: [],
      findings: [{ target_type: 'item', target_id: 'J1', status: 'revise', reason: '把未来安排写成已发生核验', issues: ['grounding'] }] }
    const page = mount(ProcessReportReader, { props: { report: value } })
    expect(page.get('.review-status').text()).toBe('研究候选 · 说明与评分待复核')
    expect(page.get('.item-article .fact-review').text()).toContain('把未来安排写成已发生核验')
    page.unmount()
    value.status = 'approved'
    const approvedPage = mount(ProcessReportReader, { props: { report: value } })
    expect(approvedPage.get('.review-status').text()).toBe('已审核')
    approvedPage.unmount()
    value.status = 'validated'
    value.version = 'zhiyongli-process-report-20261129.3'
    const formalPage = mount(ProcessReportReader, { props: { report: value } })
    expect(formalPage.get('.review-status').text()).toBe('评审完成')
    expect(formalPage.get('.score-line').text()).not.toContain('候选')
    formalPage.unmount()
  })

  it('排除原判断后保留处置与事实入口，不把观察不足变为低分', async () => {
    const value = report()
    value.items[0] = { ...value.items[0]!, state: 'unobservable', score: null, assessments: [], summary: '原判断排除后没有可评依据' }
    value.calculation.dimensions[0] = { code: 'J', score: null, exact: null, scored_items: 0, necessary_gap: false }
    value.reconsideration = { attempt: 1, parent_candidate_sha256: '', review_sha256: '', affected_items: ['J1'], limitation: '一次定向审定',
      review_dispositions: [{ target_type: 'judgment', target_id: 'old-b1', decision: 'accepted', claim_action: 'exclude',
        reason: '将来功能不证明本期已发生核验', fact_ids: ['f1:t1:p1'], item_code: 'J1' }] }
    const page = mount(ProcessReportReader, { props: { report: value }, attachTo: document.body })
    expect(page.get('.item-state').text()).toBe('可评依据不足')
    expect(page.get('.item-article').attributes('open')).toBeDefined()
    expect(page.find('.item-article > summary strong').exists()).toBe(false)
    expect(page.get('.fact-review').text()).toContain('已采纳 · 排除原判断：将来功能不证明本期已发生核验')
    await page.get('.disposition-links a').trigger('click')
    expect(page.get('.full-process').attributes('open')).toBeDefined()
    page.unmount()
  })

  it('月评级只展示报告实际值，待完成月报不补评级', () => {
    const value=report()
    value.period.start='2026-11-01T00:00:00+08:00';value.period.end='2026-12-01T00:00:00+08:00'
    value.calculation={...value.calculation,status:'scored',score:'80.0',exact:'80',rating:'L4'}
    const page=mount(ProcessReportReader,{props:{report:value}})
    expect(page.get('.report-rating').text()).toBe('评级 L4');page.unmount()
    value.calculation={...value.calculation,status:'data_pending',score:null,exact:null,rating:null}
    const pending=mount(ProcessReportReader,{props:{report:value}})
    expect(pending.find('.report-rating').exists()).toBe(false);pending.unmount()
  })
})
