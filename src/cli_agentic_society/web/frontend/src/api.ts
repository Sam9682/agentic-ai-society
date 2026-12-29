import { getToken } from './auth'

export const TOKEN_HEADER = 'X-CAS-Token'
export const DEFAULT_TIMEOUT_MS = 15000

/** Thrown for every failed request. `status` is 0 for network errors and timeouts. */
export class ApiError extends Error {
  status: number
  detail: string
  constructor(status: number, detail: string) {
    super(`${status} ${detail}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export interface RuntimeInfo {
  mode: string | null
  source: string | null
  reason: string | null
  config_path?: string | null
  config_is_example?: boolean
  note?: string | null
  fictitious?: boolean
}

export interface SessionInfo {
  version: string
  runtime: RuntimeInfo
  workspace: string
  token_set: boolean
}

export interface JobInfo {
  id: string
  kind?: string
  state: string
  progress?: string[]
  error?: string | null
  [key: string]: unknown
}

async function errorDetail(res: Response): Promise<string> {
  try {
    const body = await res.json()
    const d = body?.detail
    if (typeof d === 'string') return d
    if (d !== undefined) return JSON.stringify(d)
  } catch {
    /* body is not JSON */
  }
  return res.statusText || 'request failed'
}

export async function request<T>(
  method: string,
  path: string,
  body?: unknown,
  timeoutMs: number = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = getToken()
  if (token) headers[TOKEN_HEADER] = token
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeoutMs)
  try {
    const res = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal,
    })
    if (!res.ok) throw new ApiError(res.status, await errorDetail(res))
    if (res.status === 204) return undefined as T
    return (await res.json()) as T
  } catch (e) {
    if (e instanceof ApiError) throw e
    if (e instanceof DOMException && e.name === 'AbortError') {
      throw new ApiError(0, `timeout after ${timeoutMs} ms`)
    }
    throw new ApiError(0, e instanceof Error ? e.message : 'network error')
  } finally {
    clearTimeout(timer)
  }
}

export const api = {
  getSession: () => request<SessionInfo>('GET', '/api/session'),
  listJobs: () => request<JobInfo[]>('GET', '/api/jobs'),
  getJob: (id: string) => request<JobInfo>('GET', `/api/jobs/${encodeURIComponent(id)}`),
}
