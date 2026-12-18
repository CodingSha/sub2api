import { beforeEach, describe, expect, it, vi } from 'vitest'

const { get: mockGet, post, del } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  del: vi.fn(),
}))

vi.mock('../client', () => ({
  apiClient: { get: mockGet, post, delete: del },
}))

import { addWhitelist, count, get, list, listWhitelist, removeWhitelist } from '../admin/llmAudit'

describe('admin LLM audit whitelist API', () => {
  beforeEach(() => vi.clearAllMocks())

  it('passes summary projection and cancellation through to the list request', async () => {
    const result = { items: [], total: 0, page: 1, pages: 1, page_size: 20 }
    const signal = new AbortController().signal
    mockGet.mockResolvedValueOnce({ data: result })
    await expect(list({ summary_only: true, skip_count: true }, { signal })).resolves.toEqual(result)
    expect(mockGet).toHaveBeenCalledWith('/admin/audit', { params: { summary_only: true, skip_count: true }, signal })
  })

  it('loads a full audit record separately from the list endpoint', async () => {
    const item = { id: 7, request_id: 'req-7', request_body: '{}', response_body: '{}' }
    mockGet.mockResolvedValueOnce({ data: item })

    await expect(get(7, { signal: undefined })).resolves.toEqual(item)
    expect(mockGet).toHaveBeenCalledWith('/admin/audit/7', { signal: undefined })
  })

  it('单独统计当前筛选条件并传递取消信号', async () => {
    const signal = new AbortController().signal
    mockGet.mockResolvedValueOnce({ data: { total: 100 } })
    await expect(count({ model: 'model', platform: 'openai' }, { signal })).resolves.toEqual({ total: 100 })
    expect(mockGet).toHaveBeenCalledWith('/admin/audit/count', { params: { model: 'model', platform: 'openai' }, signal })
  })

  it('lists, adds, and removes whitelist users through the audit endpoints', async () => {
    const entry = { user_id: 42, email: 'user@example.com', username: 'user', created_at: '2026-09-20T00:00:00Z' }
    mockGet.mockResolvedValueOnce({ data: [entry] })
    post.mockResolvedValueOnce({ data: entry })
    del.mockResolvedValueOnce({ data: { user_id: 42 } })

    await expect(listWhitelist()).resolves.toEqual([entry])
    await expect(addWhitelist(42)).resolves.toEqual(entry)
    await expect(removeWhitelist(42)).resolves.toBeUndefined()

    expect(mockGet).toHaveBeenCalledWith('/admin/audit/whitelist')
    expect(post).toHaveBeenCalledWith('/admin/audit/whitelist', { user_id: 42 })
    expect(del).toHaveBeenCalledWith('/admin/audit/whitelist/42')
  })
})
