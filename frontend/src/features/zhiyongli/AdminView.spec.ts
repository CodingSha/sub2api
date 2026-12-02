import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { createI18n } from 'vue-i18n'
import AdminView from './AdminView.vue'
import ReviewJobs from './ReviewJobs.vue'
import { getReport, listReports, startDayRecheck, type Report } from './api'

vi.mock('./api', async () => ({
  ...(await vi.importActual('./api')), listReports: vi.fn(), getReport: vi.fn(), startDayRecheck: vi.fn()
}))
vi.mock('@/stores/app', () => ({ useAppStore: () => ({ showSuccess: vi.fn() }) }))

it('管理员只展示周评分和月评级，并从进度打开过程报告', async () => {
  const report = { id: 19, dimensions: [{code:'X',name:'自定义维度',score:'77.6',exact:'388/5'},{code:'Y',name:'第二维度',score:'75.0',exact:'75'},{code:'Z',name:'第三维度',score:'70.0',exact:'70'}], user_email: 'person@example.test', period_type: 'week', score: '77.6', period_start: '2026-11-16', period_end: '2026-11-23', publication_status: 'published', policy_versions: { rules: 'pmje24-task-quality-20261130.1' }, process_report: { version: 'zhiyongli-process-report-20261129.3' } } as Report
  vi.mocked(listReports).mockResolvedValue({ items: [report], total: 1, page: 1, pages: 1, page_size: 20 })
  vi.mocked(getReport).mockResolvedValue(report)
  vi.mocked(startDayRecheck).mockRejectedValueOnce(new Error('该账户不在参评范围'))
  const wrapper = mount(AdminView, { global: { plugins: [createI18n({ legacy: false, locale: 'zh', messages: { zh: {} } })], stubs: {
    AppLayout: { template: '<div><slot /></div>' }, RouterLink: true, Select: {props:['modelValue','options'],template:'<select :value="modelValue" @change="$emit(\'update:modelValue\',$event.target.value);$emit(\'change\')"><option v-for="option in options" :value="option.value">{{ option.label }}</option></select>'}, ReportBody: true, ProcessReportReader: { props: ['report'], template: '<article data-test="process-report">{{ report.version }}</article>' },
    Pagination: true,
    BaseDialog: { props: ['show'], template: '<div v-if="show"><slot/><slot name="footer"/></div>' },
    DataTable: { props: ['data', 'columns'], template: '<div><slot name="header-score"/><span v-for="column in columns">{{ column.label }}</span><div v-for="row in data" :key="row.id"><span class="table-score"><slot name="cell-score" :row="row"/></span><slot name="cell-actions" :row="row"/></div></div>' },
    ReviewJobs: { props: ['initialSearch'], template: '<div>{{ initialSearch }}</div>' }
  } } })
  const click = (label: string) => wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('自定义维度')
  expect(wrapper.text()).not.toContain('提示词质量')
  expect(wrapper.text()).toContain('周评分')
  expect(wrapper.text()).not.toContain('日评分')
  expect(wrapper.get('.table-score').text()).toBe('77.6')
  await click('查看'); await flushPromises()
  expect(wrapper.get('[data-test="process-report"]').text()).toContain('zhiyongli-process-report-20261129.3')
  await click('重新采集并评审')
  expect(startDayRecheck).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('完整周期')
  await click('确认复评'); await flushPromises()
  expect(startDayRecheck).toHaveBeenCalledWith(report.id)
  expect(wrapper.get('[role="alert"]').text()).toBe('该账户不在参评范围')
  await click('返回报告')
  await click('评分结果'); await flushPromises()
  await wrapper.get('button[aria-label="总分排序，点击降序"]').trigger('click'); await flushPromises()
  expect(listReports).toHaveBeenLastCalledWith(true, expect.objectContaining({sort:'score_desc',page:1,period_type:'week'}))
  await wrapper.get('button[aria-label="总分从高到低，点击升序"]').trigger('click'); await flushPromises()
  expect(listReports).toHaveBeenLastCalledWith(true, expect.objectContaining({sort:'score_asc',page:1}))
  wrapper.unmount()
})
