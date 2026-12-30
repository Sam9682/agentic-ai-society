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
  lines?: string[]
  experiment_id?: string | null
  result?: Record<string, unknown> | null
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

export interface DoctorCheck {
  check: string
  status: string
  detail: string
}

export interface DoctorResponse {
  ok: boolean
  runtime: string
  fictitious: boolean
  config_path: string
  config_is_example: boolean
  checks: DoctorCheck[]
  problems: string[]
  fatal: string | null
  exit_code: number
}

export interface ConfigResponse {
  config_path: string
  config_is_example: boolean
  runtime: string
  runtime_source: string
  fictitious: boolean
  policy: {
    name: string
    mode: string
    max_total_tokens: number
    max_parallel_agents: number
    forbid_network: boolean
    allowed_tools: string[]
    required_capabilities: string[]
  }
  models: { ref: string; backend: string; name: string }[]
  default_model: string | null
  store: {
    runs_dir: string
    db_path: string
    architectures_dir: string
    skills_dir: string
    schemas_dir: string
    hidden_tests_configured: boolean
    retention_days: number | null
  }
  cao: {
    provider: string
    profiles: Record<string, string>
    poll_interval_s: number
    request_timeout_s: number
  } | null
  environment: {
    cao_api_token_set: boolean
    cao_base_url_valid: boolean
    cao_base_url_error: string | null
  }
}

export interface ExperimentRow {
  experiment_id: string
  name: string
  state: string
  runtime_mode: string
  fictitious: boolean
  created_at: string
  runs: Record<string, number>
  runs_total: number
}

export interface ExperimentList {
  experiments: ExperimentRow[]
  message?: string | null
}

export interface LedgerRow {
  dimension: string
  reserved: number | null
  consumed: number | null
  released: number | null
}

export interface UsageRow {
  provenance: string
  records: number
  input_tokens: number | null
  output_tokens: number | null
  cost_real: number | null
  cost_estimated: number | null
}

export interface ExperimentDetail {
  experiment_id: string
  name: string
  state: string
  created_at: string
  updated_at: string
  runtime_mode: string
  fictitious: boolean
  note: string | null
  comparability: string
  manifest_hash: string | null
  plan_hash: string | null
  kind: string | null
  seed: number | null
  dataset: string | null
  rerun_of: string | null
  policy_version: string | null
  isolation: Record<string, unknown>
  missing_capabilities: string[]
  blockers: string[]
  phases: Record<string, unknown>[]
  runs: Record<string, number>
  runs_planned: number | null
  runs_stored: number
  tokens_per_run: number | null
  token_ceiling: number | null
  max_sessions: number | null
  estimated_cost: number | null
  estimated_cost_note: string
  ledger: LedgerRow[]
  ledger_reason: string | null
  usage: UsageRow[]
  usage_reason: string | null
  usage_missing_reasons: Record<string, string>
  artifact_dir: string | null
  artifact_dir_exists: boolean | null
  events_dir: string
}

export interface ExperimentEvent {
  event_id?: string
  event_type: string
  timestamp?: string
  node_id?: string
  run_id?: string
  payload?: Record<string, unknown>
  [key: string]: unknown
}

export interface ExperimentEvents {
  experiment_id: string
  events: ExperimentEvent[]
  next: number
}

export interface ExperimentStatus {
  experiment_id: string
  state: string
  runtime_mode: string
  fictitious: boolean
  runs: Record<string, number>
}

export interface ReportResponse {
  experiment_id: string
  fictitious: boolean
  banner: string | null
  built: boolean
  report: Record<string, unknown>
  json_path: string
  html_path: string
  csv_files: string[]
}

export interface ExportResponse {
  experiment_id: string
  fictitious: boolean
  dir: string
  files: string[]
}

export interface ManifestRow {
  file: string
  valid: boolean
  name?: string | null
  error?: string | null
}

export interface ManifestList {
  manifests: ManifestRow[]
  directory: string
  message?: string | null
}

export interface JobStarted {
  job_id: string
  kind: string
  experiment_id: string | null
  state: string
  fictitious: boolean
  note?: string | null
}

export interface RecoveryOut {
  experiment_id: string
  state: string
  adopted: number
  cancelled: number
  missing: number
  runs_cancelled: number
  runs_reset: number
  reservations_settled: number
  unresolved: string[]
  unreleased: string[]
  clean: boolean
}

export interface CancelResponse {
  experiment_id: string
  stopped_jobs: string[]
  reports: RecoveryOut[]
  exit_code: number
  message?: string | null
}

export interface CleanupResponse {
  applied: boolean
  retention_days: number | null
  paths: string[]
  deleted: number | null
  message: string
}

export interface LaunchBody {
  manifest: string
  runtime: 'mock' | 'real'
  acknowledged?: boolean
  plan_hash?: string | null
  confirm_hash?: string | null
}

export interface LaunchStep {
  step: number
  name: string
  outcome: string
  exit_code: number
  message: string
  cancelled: boolean
  spends_budget: boolean
  fictitious: boolean
  note: string | null
  data: Record<string, unknown>
  job: JobStarted | null
}

export interface LaunchCheck {
  ok: boolean
  exit_code: number
  stopped_at: string | null
  steps: LaunchStep[]
}

export interface PlanData {
  manifest_name: string
  runtime: string
  fictitious: boolean
  total_runs: number
  max_sessions: number
  tokens_per_run: number
  token_ceiling: number
  estimated_cost: number | null
  cost_reason: string | null
  blockers: string[]
  missing_capabilities: string[]
  plan_hash: string
}

export interface SkillRow {
  name: string
  version: string
  content_hash: string
}

export interface SkillDetail extends SkillRow {
  source_commit: string | null
  path: string
  roles: string[]
  permissions: string[]
  input_schema: Record<string, unknown>
  output_schema: Record<string, unknown>
  body: string
}

export interface SkillsSyncResponse {
  dry_run: boolean
  items: { action: string; path: string }[]
  message?: string | null
}

export interface ArchitectureRow {
  file: string
  name: string
  nodes: string
  coordination: string
  status: string
}

export interface ArchitectureList {
  architectures: ArchitectureRow[]
  architectures_dir: string
  message?: string | null
}

export interface ArchitectureDetail {
  file: string
  hash: string
  architecture: Record<string, unknown>
}

export interface ValidationRow {
  status: string
  file: string
  hash: string | null
  errors: string[]
}

export interface ValidateResponse {
  all_valid: boolean
  results: ValidationRow[]
}

export interface BenchmarkBuildBody {
  seed: number
  per_cell: number
  overwrite: boolean
}

export interface BenchmarkBuildResponse {
  path: string
  tasks_path: string
  tasks: number
  families: string[]
}

export interface InitResponse {
  directory: string
  created: string[]
  next_steps: string[]
}

const exp = (id: string) => `/api/experiments/${encodeURIComponent(id)}`

export const api = {
  listExperiments: () => request<ExperimentList>('GET', '/api/experiments'),
  getExperiment: (id: string) => request<ExperimentDetail>('GET', exp(id)),
  getExperimentEvents: (id: string, after: number) =>
    request<ExperimentEvents>('GET', `${exp(id)}/events?after=${after}&limit=500`),
  getExperimentStatus: (id: string) => request<ExperimentStatus>('GET', `${exp(id)}/status`),
  getReport: (id: string) => request<ReportResponse>('GET', `${exp(id)}/report`),
  buildReport: (id: string) => request<ReportResponse>('POST', `${exp(id)}/report`, undefined, 120000),
  exportExperiment: (id: string) => request<ExportResponse>('GET', `${exp(id)}/export`, undefined, 120000),
  listManifests: () => request<ManifestList>('GET', '/api/manifests'),
  cancelExperiment: (id: string) => request<CancelResponse>('POST', `${exp(id)}/cancel`, undefined, 60000),
  resumeExperiment: (
    id: string,
    body: { manifest: string; runtime: 'mock' | 'real'; confirm_hash?: string | null },
  ) => request<JobStarted>('POST', `${exp(id)}/resume`, body, 60000),
  cleanup: (apply: boolean) =>
    request<CleanupResponse>('POST', '/api/experiments/cleanup', { apply }, 60000),
  listSkills: () => request<{ skills: SkillRow[] }>('GET', '/api/skills'),
  getSkill: (name: string) => request<SkillDetail>('GET', `/api/skills/${encodeURIComponent(name)}`),
  syncSkills: (dryRun: boolean) =>
    request<SkillsSyncResponse>('POST', '/api/skills/sync', { dry_run: dryRun }, 60000),
  listArchitectures: () => request<ArchitectureList>('GET', '/api/architectures'),
  getArchitecture: (file: string) =>
    request<ArchitectureDetail>('GET', `/api/architectures/${encodeURIComponent(file)}`),
  validateArchitectures: (files?: string[]) =>
    request<ValidateResponse>('POST', '/api/architectures/validate', { files: files ?? null }, 60000),
  buildBenchmark: (body: BenchmarkBuildBody) =>
    request<BenchmarkBuildResponse>('POST', '/api/benchmark/build', body, 120000),
  initWorkspace: (directory: string) =>
    request<InitResponse>('POST', '/api/workspace/init', { directory }, 60000),
  getSession: () => request<SessionInfo>('GET', '/api/session'),
  getDoctor: () => request<DoctorResponse>('GET', '/api/doctor'),
  getConfig: () => request<ConfigResponse>('GET', '/api/config'),
  // The API returns {jobs: [...]}; a bare list is accepted too.
  listJobs: async () => {
    const r = await request<JobInfo[] | { jobs: JobInfo[] }>('GET', '/api/jobs')
    return Array.isArray(r) ? r : r.jobs
  },
  launchCheck: (body: LaunchBody) => request<LaunchCheck>('POST', '/api/launch/check', body, 120000),
  launchStep: (step: string, body: LaunchBody) =>
    request<LaunchStep>('POST', `/api/launch/${step}`, body, 120000),
  launchRun: (body: LaunchBody) => request<LaunchStep>('POST', '/api/launch/run', body, 60000),
  launchPostRun: (body: { experiment_id: string; runtime: 'mock' | 'real' }) =>
    request<LaunchStep>('POST', '/api/launch/post-run', body),
  getJob: (id: string) => request<JobInfo>('GET', `/api/jobs/${encodeURIComponent(id)}`),
}
