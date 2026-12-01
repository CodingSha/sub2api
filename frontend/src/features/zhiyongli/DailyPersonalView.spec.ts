import { defineComponent } from 'vue'
import { mount, flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import PersonalView from './PersonalView.vue'
import { listReports, getReport } from './api'
import type { Report } from './api'
vi.mock('./api', async () => ({ ...(await vi.importActual('./api')), listReports: vi.fn(), getReport: vi.fn() }))
const brief = (id: number, date: string) => ({ id, period_type: 'week', period_start: date, period_end: '2026-11-23', score: `${id}.0`, policy_versions: { rules: '1.6' } } as Report)
const Select = defineComponent({ props: ['modelValue', 'options'], emits: ['update:modelValue', 'change'], template: '<select :value="modelValue" @change="$emit(\'update:modelValue\', Number($event.target.value)); $emit(\'change\')"><option v-for="option in options" :value="option.value">{{ option.label }}</option></select>' })
const global = { stubs: { AppLayout: { template: '<div><slot /></div>' }, RouterLink: true, EmptyState: { props: ['title'], template: '<div>{{ title }}</div>' }, LoadingSpinner: true, ReportBody: { props: ['report'], template: '<article>{{ report.period_start }}：{{ report.score }}</article>' }, Select } }
beforeEach(() => vi.resetAllMocks())
describe('周月评分周期切换', () => {
  it('只提供周评分和月评级，可切换完整周期报告', async () => {
    const reports = [brief(18, '2026-11-18'), brief(17, '2026-11-17')]
    vi.mocked(listReports).mockResolvedValue({ items: reports, total: 2, page: 1, pages: 1, page_size: 20 })
    vi.mocked(getReport).mockImplementation(async (_admin, id) => reports.find(r => r.id === id)!)
    const wrapper = mount(PersonalView, { global }); await flushPromises()
    expect(listReports).toHaveBeenNthCalledWith(1, false, { period_type: 'week', page: 1 })
    expect(wrapper.text()).not.toContain('每日分析')
    expect(wrapper.text()).not.toContain('日评分')
    const dates = wrapper.get('select[aria-label="选择评分周期"]')
    expect(dates.findAll('option').map(o => o.text())).toEqual(['2026-11-18 — 2026-11-22', '2026-11-17 — 2026-11-22'])
    expect(wrapper.get('article').text()).toBe('2026-11-18：18.0')
    await dates.setValue('17'); await flushPromises()
    expect(wrapper.get('article').text()).toBe('2026-11-17：17.0')
    await wrapper.findAll('button').find(b => b.text() === '月评级')!.trigger('click'); await flushPromises()
    expect(listReports).toHaveBeenLastCalledWith(false, { period_type: 'month', page: 1 })
    wrapper.unmount()
  })
  it('快速切换时较早请求不得覆盖最新日期', async () => {
    const reports = [brief(18, '2026-11-18'), brief(17, '2026-11-17')]
    vi.mocked(listReports).mockResolvedValue({ items: reports, total: 2, page: 1, pages: 1, page_size: 20 })
    let resolveOld!: (r: Report) => void
    vi.mocked(getReport).mockImplementation((_admin, id) => id === 18 ? new Promise(resolve => { resolveOld = resolve }) : Promise.resolve(reports[1]))
    const wrapper = mount(PersonalView, { global }); await flushPromises()
    await wrapper.get('select[aria-label="选择评分周期"]').setValue('17'); await flushPromises()
    expect(wrapper.get('article').text()).toContain('2026-11-17')
    resolveOld(reports[0]); await flushPromises()
    expect(wrapper.get('article').text()).toContain('2026-11-17'); wrapper.unmount()
  })
})
