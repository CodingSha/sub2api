import { defineComponent } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AuditView from '../AuditView.vue'

const { list, get, count } = vi.hoisted(() => ({ list: vi.fn(), get: vi.fn(), count: vi.fn() }))
vi.mock('@/api/admin/llmAudit', () => ({ default: { list, get, count } }))
vi.mock('@/api/admin/users', () => ({ default: {} }))
vi.mock('vue-i18n', async () => ({
  ...await vi.importActual<typeof import('vue-i18n')>('vue-i18n'),
  useI18n: () => ({ t: (key: string) => key }),
}))

function record(id: number) {
  return {
    id, request_id: `req-${id}`, session_id: `session-${id}`, request_count: 1,
    user_email: `user-${id}@example.com`, api_key_name: 'key', group_name: 'group',
    platform: 'openai', endpoint: '/v1/responses', method: 'POST', model: 'model',
    status_code: 200, duration_ms: 10, ip_address: '', user_agent: '',
    created_at: '2026-12-18T00:00:00Z', updated_at: '2026-12-18T00:00:00Z',
    request_body: `question-${id}`, response_body: `answer-${id}`,
    request_truncated: false, response_truncated: false,
  }
}

function page(id = 1) {
  return { items: [record(id)], total: null as number | null, page: 1, pages: null as number | null, page_size: 20, has_more: true }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function mountView() {
  return mount(AuditView, { global: { stubs: {
    AppLayout: defineComponent({ template: '<main><slot /></main>' }),
    BaseDialog: true,
    Icon: true,
  } } })
}

let view: ReturnType<typeof mountView> | undefined
beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  list.mockResolvedValue(page())
  count.mockResolvedValue({ total: 40 })
  get.mockImplementation((id: string) => Promise.resolve(record(Number(id))))
})
afterEach(() => {
  view?.unmount()
  view = undefined
  vi.useRealTimers()
})

describe('内容审计列表交互', () => {
  it('默认不统计总数，按需统计不阻塞列表，换筛选即取消并丢弃旧总数', async () => {
    const old = deferred<{ total: number }>()
    count.mockReturnValueOnce(old.promise)
    view = mountView()
    await flushPromises()
    expect(count).not.toHaveBeenCalled()
    expect(view.text()).toContain('admin.llmAudit.pageWithoutTotal')
    await view.findAll('button').find(button => button.text() === 'admin.llmAudit.countRecords')!.trigger('click')
    const signal = count.mock.calls[0][1].signal as AbortSignal
    expect(view.find('[role="status"]').exists()).toBe(false)
    await view.find('select').setValue('gemini')
    expect(signal.aborted).toBe(true)
    old.resolve({ total: 999999 })
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(view.text()).not.toContain('999,999')
    await view.findAll('button').find(button => button.text() === 'admin.llmAudit.countRecords')!.trigger('click')
    await flushPromises()
    expect(count.mock.calls[1][0]).toMatchObject({ platform: 'gemini' })
    expect(view.text()).toContain('admin.llmAudit.pageSummary')
    await view.findAll('button').find(button => button.text() === 'admin.llmAudit.nextPage')!.trigger('click')
    await flushPromises()
    expect(view.text()).toContain('admin.llmAudit.pageSummary')
  })

  it('总数统计失败不影响列表或翻页，无更多结果时禁用下一页', async () => {
    count.mockRejectedValueOnce(new Error('timeout'))
    list.mockResolvedValue({ ...page(), has_more: false })
    view = mountView()
    await flushPromises()
    await view.findAll('button').find(button => button.text() === 'admin.llmAudit.countRecords')!.trigger('click')
    await flushPromises()
    expect(view.text()).toContain('admin.llmAudit.countFailed')
    expect(view.text()).toContain('user-1@example.com')
    expect(view.findAll('button').find(button => button.text() === 'admin.llmAudit.nextPage')!.attributes('disabled')).toBeDefined()
    expect(view.find('[role="status"]').exists()).toBe(false)
  })

  it('列表只取摘要，详情单独加载且重复点击当前记录不重复请求', async () => {
    view = mountView()
    await flushPromises()
    expect(list.mock.calls[0][0]).toMatchObject({ summary_only: true, skip_count: true, page: 1 })
    expect(get).toHaveBeenCalledTimes(1)
    expect(view.text()).toContain('answer-1')
    await view.find('tbody tr').trigger('click')
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('筛选防抖等待时即取消旧请求，迟到响应不能更新列表', async () => {
    const old = deferred<ReturnType<typeof page>>()
    list.mockReturnValueOnce(old.promise).mockResolvedValueOnce(page(2))
    view = mountView()
    const signal = list.mock.calls[0][1].signal as AbortSignal
    await view.find('input[type="search"]').setValue('new')
    expect(signal.aborted).toBe(true)
    old.resolve(page(99))
    await flushPromises()
    expect(view.text()).not.toContain('user-99@example.com')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(list).toHaveBeenCalledTimes(2)
    expect(list.mock.calls[1][0]).toMatchObject({ search: 'new', page: 1 })
    expect(view.text()).toContain('user-2@example.com')
  })

  it('重置多个条件只查询一次并取消待执行防抖', async () => {
    view = mountView()
    await flushPromises()
    await view.find('input[type="search"]').setValue('query')
    await view.find('select').setValue('anthropic')
    await view.findAll('button').find(button => button.text() === 'admin.llmAudit.reset')!.trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(list).toHaveBeenCalledTimes(2)
    expect(list.mock.calls[1][0]).toMatchObject({ page: 1, search: undefined, platform: undefined })
  })

  it('加载层不随表格内容滚动，加载时不显示空结果并禁止旧行交互', async () => {
    const pending = deferred<ReturnType<typeof page>>()
    list.mockReturnValueOnce(pending.promise)
    view = mountView()
    await flushPromises()
    const overlay = view.find('[role="status"]')
    expect(overlay.exists()).toBe(true)
    expect(overlay.element.parentElement?.getAttribute('aria-busy')).toBe('true')
    expect(overlay.element.parentElement?.className).toContain('overflow-hidden')
    expect(view.find('tbody').text()).not.toContain('admin.llmAudit.emptyTitle')
    expect(view.find('[inert]').exists()).toBe(true)
    pending.resolve(page())
    await flushPromises()
    expect(view.find('[role="status"]').exists()).toBe(false)
  })

  it('详情切换取消上一请求，其迟到错误不能覆盖当前详情', async () => {
    const old = deferred<ReturnType<typeof record>>()
    list.mockResolvedValue({ ...page(), items: [record(1), record(2)] })
    get.mockReturnValueOnce(old.promise)
    view = mountView()
    await flushPromises()
    const signal = get.mock.calls[0][1].signal as AbortSignal
    await view.findAll('tbody tr')[1].trigger('click')
    await flushPromises()
    expect(signal.aborted).toBe(true)
    expect(view.text()).toContain('answer-2')
    old.reject(new Error('old detail failure'))
    await flushPromises()
    expect(view.text()).not.toContain('old detail failure')
    expect(view.text()).toContain('answer-2')
  })

  it('翻页后改条件回到第一页，卸载取消请求', async () => {
    view = mountView()
    await flushPromises()
    await view.findAll('button').find(button => button.text() === 'admin.llmAudit.nextPage')!.trigger('click')
    expect(list.mock.calls[1][0].page).toBe(2)
    await flushPromises()
    await view.find('select').setValue('gemini')
    const pending = deferred<ReturnType<typeof page>>()
    list.mockReturnValueOnce(pending.promise)
    await vi.advanceTimersByTimeAsync(300)
    expect(list.mock.calls[2][0]).toMatchObject({ page: 1, platform: 'gemini' })
    const signal = list.mock.calls[2][1].signal as AbortSignal
    view.unmount()
    view = undefined
    expect(signal.aborted).toBe(true)
  })
})
