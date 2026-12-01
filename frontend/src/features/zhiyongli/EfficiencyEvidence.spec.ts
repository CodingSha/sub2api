import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import EfficiencyEvidence from './EfficiencyEvidence.vue'
import type { EfficiencyCase } from './processReport'

const fixture = (): EfficiencyCase => ({
  id: 'case1', task: '查询订单', goal: '查询当前订单真实状态', capability_kind: 'mcp', capability_name: '订单查询服务',
  workflow_origin: 'none', trigger_mode: 'agent_selected', trigger: '用户要求查询订单，AI选择业务服务', trigger_refs: [],
  definition: '读取订单状态', definition_refs: [], execution_state: 'invoked', steps: [], execution_refs: [],
  effect: '查询真实业务数据，避免根据记忆猜测', limitations: ['已观察到调用，尚未观察到返回'],
})

describe('使用效率过程证据', () => {
  it('只有激活记录时明确标出触发措辞未证实', () => {
    const value = fixture()
    value.trigger_mode = 'activation_observed'
    const page = mount(EfficiencyEvidence, { props: { value, citations: {} } })
    expect(page.text()).toContain('已观察激活，触发措辞未证实')
    expect(page.text()).not.toContain('语言点名')
  })
  it('显示自动选用、任务匹配及执行边界，不把调用呈现成成功', () => {
    const page = mount(EfficiencyEvidence, { props: { value: fixture(), citations: {} } })
    expect(page.text()).toContain('AI自动选用')
    expect(page.text()).toContain('已发起调用')
    expect(page.text()).toContain('任务目标查询当前订单真实状态')
    expect(page.text()).toContain('匹配与作用查询真实业务数据')
    expect(page.text()).toContain('尚未观察到返回')
    expect(page.text()).not.toContain('有完成结果')
    expect(page.text()).not.toContain('agent_selected')
  })

  it('保留持续委托和各步骤的不同状态，不隐藏未执行步骤', () => {
    const value = fixture()
    Object.assign(value, { capability_kind: 'workflow', workflow_origin: 'personal_preset', trigger_mode: 'standing_delegation',
      steps: [{ name: '获取数据', state: 'completed', refs: [] }, { name: '生成报告', state: 'not_recorded', refs: [] }] })
    const page = mount(EfficiencyEvidence, { props: { value, citations: {} } })
    expect(page.text()).toContain('持续委托后运行')
    expect(page.text()).toContain('本人既定流程')
    expect(page.text()).toContain('获取数据 · 有完成结果')
    expect(page.text()).toContain('生成报告 · 尚无执行记录')
    expect(page.get('.execution-detail summary').text()).toBe('能力定义与执行依据')
  })
})
