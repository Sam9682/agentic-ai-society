import { create } from 'zustand'
import { api, ApiError, type JobInfo, type SessionInfo } from './api'

export interface Snackbar {
  type: 'success' | 'error' | 'info'
  message: string
}

const ACTIVE_STATES = new Set(['queued', 'running', 'pending'])

interface Store {
  session: SessionInfo | null
  sessionError: string | null
  connected: boolean
  snackbar: Snackbar | null
  jobs: JobInfo[]
  fetchSession: () => Promise<void>
  fetchJobs: () => Promise<void>
  showSnackbar: (s: Snackbar) => void
  hideSnackbar: () => void
}

export const useStore = create<Store>((set) => ({
  session: null,
  sessionError: null,
  connected: false,
  snackbar: null,
  jobs: [],
  fetchSession: async () => {
    try {
      const session = await api.getSession()
      set({ session, sessionError: null, connected: true })
    } catch (e) {
      set({
        connected: false,
        sessionError: e instanceof ApiError ? e.detail : 'unavailable',
      })
    }
  },
  fetchJobs: async () => {
    try {
      set({ jobs: await api.listJobs() })
    } catch (e) {
      // The jobs API arrives with the mutating routes; a 404 just means no jobs yet.
      if (e instanceof ApiError && e.status === 404) set({ jobs: [] })
    }
  },
  showSnackbar: (snackbar) => set({ snackbar }),
  hideSnackbar: () => set({ snackbar: null }),
}))

export function hasActiveJobs(jobs: JobInfo[]): boolean {
  return jobs.some((j) => ACTIVE_STATES.has(j.state))
}

/** Start polling jobs: every 2 s while one is active, every 10 s otherwise. Returns a stop function. */
export function startJobsPolling(): () => void {
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | undefined
  const tick = async () => {
    await useStore.getState().fetchJobs()
    if (stopped) return
    timer = setTimeout(tick, hasActiveJobs(useStore.getState().jobs) ? 2000 : 10000)
  }
  void tick()
  return () => {
    stopped = true
    if (timer) clearTimeout(timer)
  }
}
