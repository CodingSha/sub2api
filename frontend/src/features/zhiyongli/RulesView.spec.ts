import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import RulesView from './RulesView.vue'
import processRules from '../../../../docs/ZHIYONGLI_SCORING_RULES_PROCESS_20261130.md?raw'
import rules16 from '../../../../docs/ZHIYONGLI_SCORING_RULES_V1_6.md?raw'
import dailyRules from '../../../../docs/ZHIYONGLI_SCORING_RULES_V1_6_DAILY.md?raw'
import weeklyRules from '../../../../docs/ZHIYONGLI_SCORING_RULES_V1_6_WEEKLY_20261122.md?raw'

const route = reactive<{ query: { version?: string; period_type?: string; aggregation?: string } }>({ query: {} })
vi.mock('vue-router', () => ({ useRoute: () => route }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ isAdmin: false }) }))
let downloaded: Blob
const createUrl = vi.fn((blob: Blob) => { downloaded = blob; return 'blob:rules' })
const revokeUrl = vi.fn()
const page = () => mount(RulesView, { global: { stubs: {
  AppLayout: { template: '<main><slot /></main>' },
  RouterLink: { template: '<a><slot /></a>' }
} } })

beforeEach(() => {
  route.query = {}
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: revokeUrl }))
})
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks() })

describe('版本化评分规则', () => {
  it('默认显示当前规则，章节与下载均对应同一正文', async () => {
    const wrapper = page()
    expect(wrapper.text()).toContain('当前规则 · v2.1')
    expect(wrapper.text()).toContain('四个维度均有可评依据才形成综合分')
    const nav = wrapper.get('nav[aria-label="规则章节"]')
    for (const link of nav.findAll('a')) {
      expect(wrapper.find(link.attributes('href')).exists()).toBe(true)
    }
    const download = wrapper.get('a[download]')
    expect(download.attributes('download')).toBe('智用力评分规则-v2.1.md')
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.readAsText(downloaded)
    })
    expect(text).toBe(processRules)
    wrapper.unmount()
    expect(revokeUrl).toHaveBeenCalled()
  })

  it('历史报告显示自己的规则，切换与未知版本不回退成最新版', async () => {
    route.query = { version: '1.4' }
    const wrapper = page()
    expect(wrapper.text()).toContain('历史规则 · v1.4')
    expect(wrapper.text()).toContain('查看当前规则 v2.1')
    expect(wrapper.get('a[download]').attributes('download')).toContain('v1.4')
    route.query = { version: '1.5' }
    await flushPromises()
    expect(wrapper.text()).toContain('历史规则 · v1.5')
    route.query = { version: '9.9' }
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('9.9')
    expect(wrapper.find('article').exists()).toBe(false)
    expect(wrapper.find('a[download]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('日评阅读与下载说明仅展示维度分及综合周评，历史规则保留', async () => {
    route.query = { version: '1.6', period_type: 'day' }
    const wrapper = page()
    expect(wrapper.text()).toContain('每日评审与周评分')
    expect(wrapper.text()).toContain('不展示日总分')
    expect(wrapper.text()).toContain('不平均或继承日分')
    expect(wrapper.get('a[download]').attributes('download')).toBe('智用力每日评分规则-v1.6.md')
    const content = await new Promise<string>(resolve => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.readAsText(downloaded)
    })
    expect(content).toBe(rules16 + '\n\n' + dailyRules)
    route.query = { version: '1.6', period_type: 'week' }
    await flushPromises()
    expect(wrapper.text()).not.toContain('每日评审与周评分')
    route.query = { version: '1.6', period_type: 'week', aggregation: 'weekly-fixed-coverage-20261122.3' }
    await flushPromises()
    expect(wrapper.text()).toContain('仅P为80时周分为16')
    expect(wrapper.text()).toContain('Skill运用与工作流如何体现')
    wrapper.unmount()
  })
})
