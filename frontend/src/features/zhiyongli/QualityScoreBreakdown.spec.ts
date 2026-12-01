import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import QualityScoreBreakdown from './QualityScoreBreakdown.vue'
import type { ProcessCitation, QualityScore } from './processReport'

const fixture = (): QualityScore => ({
  version: 'quality-v1', exact: '175/2', level_scores: { '0': 0, '1': 40, '2': 70, '3': 85, '4': 100 },
  facets: [{ code: 'E11', name: '目标与能力匹配', criterion: '能力是否满足当前目标', exact: '175/2', score: '87.5', observed_tasks: 2, eligible_tasks: 3, unobservable_tasks: 1, not_applicable_tasks: 0, minimum: '75.0', maximum: '100.0' }],
  observations: [{ task_id: 't1', task_title: '获取订单真实状态', facet_code: 'E11', state: 'scored', level: 4, level_name: '适用要求充分达成', score: '100.0', reason: '业务查询服务返回了所需真实状态', case_ids: ['c1'], refs: [], evidence_state: 'partial', evidence_note: '只评价本次查询阶段', limitations: [], responsibility: null }],
})
describe('质量判据计分过程', () => {
  it('最高等级展示基线、突出改善和原文依据', () => {
    const value=fixture();value.observations[0].excellence={baseline:'常规处理只返回统计',baseline_refs:['s1'],improvement:'定位并修正关键计算错误',why_exceptional:'使错误统计得到纠正',source_id:'s1',quote:'发现关键计算错误并完成修正'}
    const citation: ProcessCitation={id:'s1',record_id:'r1',protocol_role:'tool',kind:'tool_result',attribution:null,captured_at:'2026-11-23T00:00:00+08:00',occurred_at:null,timestamp_basis:'audit_capture',quote:'发现关键计算错误并完成修正',observation:null,context:{start:0,end:13,total_chars:13,text:'发现关键计算错误并完成修正',complete:true},proof:{event_id:'r1'},limitations:[]}
    const page=mount(QualityScoreBreakdown,{props:{value,citations:{s1:citation}}})
    expect(page.text()).toContain('突出改善依据')
    expect(page.text()).toContain('常规做法：常规处理只返回统计')
    expect(page.text()).toContain('实际改善：定位并修正关键计算错误')
    expect(page.text()).toContain('发现关键计算错误并完成修正')
  })
  it('按报告真实规则展示各级判据，不自行补造等级依据', () => {
    const definitions = { E11: { item_code: 'E1', name: '匹配', criterion: '当前任务匹配', anchors: ['已证严重失效', '已证实质不足', '产物相关', '关键要求匹配', '适用关键要求全部满足'] } }
    const page = mount(QualityScoreBreakdown, { props: { value: fixture(), citations: {}, definitions } })
    expect(page.text()).toContain('等级 4 · 100 分：适用关键要求全部满足')
    expect(page.text()).toContain('等级判据')
  })
  it('分开展示质量等级、程序分数与证据完整程度', () => {
    const page = mount(QualityScoreBreakdown, { props: { value: fixture(), citations: {} } })
    expect(page.text()).toContain('87.5 分')
    expect(page.text()).toContain('等级 4 · 适用要求充分达成 · 100.0 分')
    expect(page.text()).toContain('证据状况：部分可见')
    expect(page.text()).toContain('缺证 1 · 不适用 0')
  })
  it('缺证显示未计分，不呈现零分', () => {
    const value = fixture();value.facets[0].score = null
    Object.assign(value.observations[0], { state: 'unobservable', level: null, level_name: null, score: null, evidence_state: 'insufficient' })
    const page = mount(QualityScoreBreakdown, { props: { value, citations: {} } })
    expect(page.text()).toContain('暂不出分')
    expect(page.text()).toContain('可评依据不足，未计分')
    expect(page.text()).not.toContain('等级 null')
  })
  it('必要缺口展示最低值计算，不能误写为平均值', () => {
    const value = fixture()
    Object.assign(value.facets[0], { exact: '40', score: '40.0', necessary_gap: true, minimum: '40.0' })
    value.observations.push({ ...value.observations[0], task_id: 't2', level: 1, score: '40.0' })
    const page = mount(QualityScoreBreakdown, { props: { value, citations: {} } })
    expect(page.text()).toContain('最低值（100.0，40.0） ≈ 40.0 分')
    expect(page.text()).not.toContain('已评任务等权计分')
  })
})
