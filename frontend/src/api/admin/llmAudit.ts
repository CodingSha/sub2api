import { apiClient } from '../client'
import type { PaginatedResponse } from '@/types'

export interface LLMAuditLog {
  id: number
  request_id: string
  session_id: string
  request_count: number
  user_id?: number | null
  user_email: string
  api_key_id?: number | null
  api_key_name: string
  group_id?: number | null
  group_name: string
  platform: string
  endpoint: string
  method: string
  model: string
  status_code: number
  request_body: string
  response_body: string
  request_truncated: boolean
  response_truncated: boolean
  duration_ms: number
  ip_address: string
  user_agent: string
  created_at: string
  updated_at: string
}

export interface LLMAuditListParams {
  page?: number
  page_size?: number
  search?: string
  platform?: string
  model?: string
  endpoint?: string
  summary_only?: boolean
  skip_count?: boolean
  from?: string
  to?: string
}

export interface LLMAuditListResponse extends Omit<PaginatedResponse<LLMAuditLog>, 'total' | 'pages'> {
  total: number | null
  pages: number | null
  has_more: boolean
}

export interface AuditWhitelistEntry {
	user_id: number
	email: string
	username: string
	created_by?: number | null
	created_by_email?: string
	created_at: string
}

export async function list(
  params: LLMAuditListParams = {},
  options?: { signal?: AbortSignal }
): Promise<LLMAuditListResponse> {
  const { data } = await apiClient.get<LLMAuditListResponse>('/admin/audit', {
    params,
    signal: options?.signal,
  })
  return data
}

export async function count(
  params: LLMAuditListParams = {},
  options?: { signal?: AbortSignal },
): Promise<{ total: number }> {
  const { data } = await apiClient.get<{ total: number }>('/admin/audit/count', {
    params, signal: options?.signal,
  })
  return data
}

export async function get(
  id: string | number,
  options?: { signal?: AbortSignal },
): Promise<LLMAuditLog> {
  const { data } = await apiClient.get<LLMAuditLog>(`/admin/audit/${id}`, {
    signal: options?.signal,
  })
  return data
}

export async function listWhitelist(): Promise<AuditWhitelistEntry[]> {
	const { data } = await apiClient.get<AuditWhitelistEntry[]>('/admin/audit/whitelist')
	return data
}

export async function addWhitelist(userId: number): Promise<AuditWhitelistEntry> {
	const { data } = await apiClient.post<AuditWhitelistEntry>('/admin/audit/whitelist', {
		user_id: userId,
	})
	return data
}

export async function removeWhitelist(userId: number): Promise<void> {
	await apiClient.delete(`/admin/audit/whitelist/${userId}`)
}

export default {
	list,
	get,
	count,
	listWhitelist,
	addWhitelist,
	removeWhitelist,
}
