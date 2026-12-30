import { useEffect, useRef, useState } from 'react'
import { ListChecks } from 'lucide-react'
import {
  api,
  ApiError,
  type ExperimentEvent,
  type JobInfo,
  type LaunchBody,
  type LaunchStep,
  type ManifestRow,
  type PlanData,
} from '../api'
import { useStore } from '../store'
import { StatusBadge } from '../components/StatusBadge'
import { ApprovalGate } from '../components/ApprovalGate'
import { RunningDots } from '../components/RunningDots'
import { JOB_ACTIVE, type Runtime } from '../runGate'

const errText = (e: unknown) => (e instanceof ApiError ? e.detail : 'unavailable')
const POLL_MS = 1500

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <h2 className="text-sm font-semibold text-white mb-3">{title}</h2>
      {children}
    </section>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-1 text-sm border-b border-gray-800/60 last:border-0">
      <dt className="text-gray-500 shrink-0">{label}</dt>
      <dd className="text-gray-200 text-right break-all">{children}</dd>
    </div>
  )
}

const OUTCOME_STATUS: Record<string, string> = { passed: 'PASS', failed: 'FAIL' }

export function StepList({ steps }: { steps: LaunchStep[] }) {
  return (
    <ul className="space-y-1.5" data-testid="wizard-steps">
      {steps.map((s) => (
        <li key={s.step} className="flex items-center gap-3 text-sm">
          <span className="text-gray-500 w-5 text-right">{s.step}</span>
          <span className="text-gray-200 w-32">{s.name}</span>
          <StatusBadge status={OUTCOME_STATUS[s.outcome] ?? s.outcome} />
          {s.message && <span className="text-xs text-gray-400">{s.message}</span>}
          {s.outcome === 'failed' && s.exit_code !== 0 && (
            <span className="text-xs text-red-400">exit {s.exit_code}</span>
          )}
        </li>
      ))}
    </ul>
  )
}

export function PlanSummary({ plan }: { plan: PlanData }) {
  return (
    <div data-testid="plan-summary">
      <dl>
        <Row label="Manifest">{plan.manifest_name}</Row>
        <Row label="Plan hash">
          <span className="font-mono">{plan.plan_hash}</span>
        </Row>
        <Row label="Token ceiling">{plan.token_ceiling}</Row>
        <Row label="Runs">{plan.total_runs}</Row>
        <Row label="Max sessions">{plan.max_sessions}</Row>
        <Row label="Estimated cost">
          {plan.estimated_cost === null ? (
            <span className="text-gray-500">null{plan.cost_reason ? ` (${plan.cost_reason})` : ''}</span>
          ) : (
            String(plan.estimated_cost)
          )}
        </Row>
      </dl>
      {plan.missing_capabilities.length > 0 && (
        <p className="mt-2 text-xs text-amber-300">
          Missing capabilities: {plan.missing_capabilities.join(', ')}
        </p>
      )}
      <div className="mt-2" data-testid="plan-blockers">
        {plan.blockers.length === 0 ? (
          <span className="text-xs text-emerald-400">No blockers</span>
        ) : (
          <ul className="text-xs text-red-400 list-disc pl-4">
            {plan.blockers.map((b) => (
              <li key={b}>{b}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

export default function RunPage({ onOpenExperiment }: { onOpenExperiment?: (id: string) => void }) {
  const showSnackbar = useStore((s) => s.showSnackbar)
  const sessionMode = useStore((s) => s.session?.runtime.mode)
  const [manifests, setManifests] = useState<ManifestRow[]>([])
  const [manifest, setManifest] = useState('')
  const [runtime, setRuntime] = useState<Runtime>(sessionMode === 'real' ? 'real' : 'mock')
  const [prereqAck, setPrereqAck] = useState(false)
  const [steps, setSteps] = useState<LaunchStep[]>([])
  const [stoppedAt, setStoppedAt] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [typed, setTyped] = useState('')
  const [yes, setYes] = useState(false)
  const [starting, setStarting] = useState(false)
  const [refusal, setRefusal] = useState<LaunchStep | null>(null)
  const [job, setJob] = useState<JobInfo | null>(null)
  const [post, setPost] = useState<LaunchStep | null>(null)
  const [debugTraces, setDebugTraces] = useState(false)
  const [events, setEvents] = useState<ExperimentEvent[]>([])
  const alive = useRef(true)

  useEffect(() => {
    alive.current = true
    api
      .listManifests()
      .then((m) => {
        const valid = m.manifests.filter((x) => x.valid)
        setManifests(valid)
        setManifest((cur) => cur || valid[0]?.file || '')
      })
      .catch(() => setManifests([]))
    return () => {
      alive.current = false
    }
  }, [])

  const reset = () => {
    setSteps([])
    setStoppedAt(null)
    setTyped('')
    setYes(false)
    setRefusal(null)
    setJob(null)
    setPost(null)
    setEvents([])
  }

  const plan = (steps.find((s) => s.name === 'plan')?.data.plan as PlanData | undefined) ?? null
  const planReady = plan !== null && steps.every((s) => s.outcome !== 'failed')
  const fictitious = steps.some((s) => s.fictitious) || (steps.length === 0 && runtime === 'mock')
  const running = job !== null && JOB_ACTIVE.has(job.state)

  const body = (extra: Partial<LaunchBody> = {}): LaunchBody => ({
    manifest,
    runtime,
    acknowledged: runtime === 'real' ? prereqAck : yes,
    ...extra,
  })

  const runChecks = async () => {
    reset()
    setChecking(true)
    try {
      const r = await api.launchCheck(body({ acknowledged: prereqAck }))
      setSteps(r.steps)
      setStoppedAt(r.stopped_at)
    } catch (e) {
      showSnackbar({ type: 'error', message: `checks failed: ${errText(e)}` })
    } finally {
      setChecking(false)
    }
  }

  const poll = async (jobId: string) => {
    while (alive.current) {
      try {
        const j = await api.getJob(jobId)
        if (!alive.current) return
        setJob(j)
        if (!JOB_ACTIVE.has(j.state)) return j
      } catch (e) {
        showSnackbar({ type: 'error', message: `job polling failed: ${errText(e)}` })
        return undefined
      }
      await new Promise((r) => setTimeout(r, POLL_MS))
    }
    return undefined
  }

  const approveAndRun = async () => {
    if (!plan) return
    setStarting(true)
    setRefusal(null)
    try {
      const gateBody = body({
        plan_hash: plan.plan_hash,
        confirm_hash: runtime === 'real' ? typed.trim() : null,
        acknowledged: runtime === 'real' ? prereqAck : yes,
      })
      const approval = await api.launchStep('approval', gateBody)
      if (approval.outcome === 'failed') {
        setRefusal(approval)
        return
      }
      const started = await api.launchRun(gateBody)
      if (!started.job) {
        setRefusal(started)
        return
      }
      setJob({ id: started.job.job_id, state: started.job.state, experiment_id: started.job.experiment_id })
      setStarting(false)
      const done = await poll(started.job.job_id)
      if (done && done.experiment_id) {
        setPost(await api.launchPostRun({ experiment_id: done.experiment_id, runtime }))
      }
    } catch (e) {
      showSnackbar({ type: 'error', message: `run failed: ${errText(e)}` })
    } finally {
      setStarting(false)
    }
  }

  const lines = job?.lines ?? []
  const expId = job?.experiment_id ?? null
  // Debug traces: tail the experiment's events.jsonl while the job runs, then read once more at the end.
  useEffect(() => {
    if (!debugTraces || !expId) return
    let stop = false
    let next = 0
    let inFlight = false
    const fetchOnce = async () => {
      if (inFlight) return
      inFlight = true
      try {
        while (!stop) {
          const r = await api.getExperimentEvents(expId, next)
          if (stop) return
          next = r.next
          if (r.events.length > 0) setEvents((cur) => [...cur, ...r.events])
          if (r.events.length < 500) break
        }
      } catch {
        // The events file may not exist yet; the next tick tries again.
      } finally {
        inFlight = false
      }
    }
    setEvents([])
    void fetchOnce()
    const timer = running ? setInterval(() => void fetchOnce(), POLL_MS) : null
    return () => {
      stop = true
      if (timer) clearInterval(timer)
    }
  }, [debugTraces, expId, running])
  const debugToggle = (
    <label className="flex items-center gap-2 text-sm text-gray-300">
      <input
        type="checkbox"
        aria-label="Debug traces level"
        checked={debugTraces}
        onChange={(e) => setDebugTraces(e.target.checked)}
      />
      Debug traces level (show the run events)
    </label>
  )

  return (
    <div className="space-y-4">
      <Card title="Run wizard">
        <div className="flex flex-wrap items-end gap-4">
          <label className="text-sm text-gray-400">
            Manifest
            <select
              aria-label="Manifest"
              value={manifest}
              disabled={running}
              onChange={(e) => {
                setManifest(e.target.value)
                reset()
              }}
              className="block mt-1 px-3 py-2 bg-gray-950 border border-gray-700 rounded-lg text-sm text-gray-200"
            >
              {manifests.length === 0 && <option value="">no manifests found</option>}
              {manifests.map((m) => (
                <option key={m.file} value={m.file}>
                  {m.file}
                </option>
              ))}
            </select>
          </label>
          <fieldset className="text-sm text-gray-400" disabled={running}>
            <legend className="mb-1">Runtime</legend>
            {(['mock', 'real'] as const).map((r) => (
              <label key={r} className="mr-4 text-gray-200">
                <input
                  type="radio"
                  name="runtime"
                  value={r}
                  checked={runtime === r}
                  onChange={() => {
                    setRuntime(r)
                    reset()
                  }}
                  className="mr-1.5"
                />
                {r}
              </label>
            ))}
          </fieldset>
          <button
            onClick={() => void runChecks()}
            disabled={!manifest || checking || running || (runtime === 'real' && !prereqAck)}
            title={runtime === 'real' && !prereqAck ? 'confirm the prerequisites first' : undefined}
            className="px-4 py-2 rounded-lg text-sm font-medium text-white bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 flex items-center gap-2"
          >
            <ListChecks size={14} />
            {checking ? 'Checking...' : 'Run checks and plan'}
          </button>
        </div>
        {runtime === 'real' && (
          <div className="mt-3 text-sm text-gray-300">
            <p className="text-xs text-gray-500 mb-1">Before a real run, make sure that:</p>
            <ul className="list-disc pl-5 text-xs text-gray-400 mb-2">
              <li>the CAO server is running</li>
              <li>CAS skills are installed as CAO profiles</li>
              <li>provider credentials are configured in CAO</li>
            </ul>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                aria-label="Prerequisites confirmed"
                checked={prereqAck}
                onChange={(e) => setPrereqAck(e.target.checked)}
              />
              I confirm these prerequisites.
            </label>
          </div>
        )}
        {fictitious && runtime === 'mock' && (
          <p className="mt-3 text-xs text-amber-300">Mock runtime: all results are fictitious data.</p>
        )}
      </Card>

      {steps.length > 0 && (
        <Card title="Checks">
          <StepList steps={steps} />
          {stoppedAt && (
            <p className="mt-2 text-xs text-red-400">Stopped at step: {stoppedAt}. Fix it and run the checks again.</p>
          )}
        </Card>
      )}

      {plan && (
        <Card title="Plan">
          <PlanSummary plan={plan} />
        </Card>
      )}

      {planReady && plan && !job && (
        <Card title="Approval">
          <ApprovalGate
            runtime={runtime}
            planHash={plan.plan_hash}
            typed={typed}
            acknowledged={yes}
            onTypedChange={setTyped}
            onAcknowledgedChange={setYes}
            onApprove={() => void approveAndRun()}
            busy={starting}
          />
          <div className="mt-3">{debugToggle}</div>
          {refusal && (
            <p className="mt-3 text-sm text-red-400" role="alert">
              Refused ({refusal.name}, exit {refusal.exit_code}): {refusal.message}
            </p>
          )}
        </Card>
      )}

      {job && (
        <Card title="Job">
          <div className="flex items-center gap-3 mb-2 text-sm">
            <span className="font-mono text-gray-300">{job.id}</span>
            <StatusBadge status={job.state} />
            {running && (
              <span className="inline-flex items-center text-sky-400">
                Running
                <RunningDots />
              </span>
            )}
          </div>
          <div className="mb-2">{debugToggle}</div>
          {job.error && <p className="text-sm text-red-400">{job.error}</p>}
          {lines.length > 0 && (
            <pre className="text-xs text-gray-400 bg-gray-950 rounded-lg p-3 max-h-64 overflow-auto" data-testid="job-lines">
              {lines.join('\n')}
            </pre>
          )}
        </Card>
      )}

      {debugTraces && job && (
        <Card title="Debug traces">
          {events.length === 0 ? (
            <p className="text-xs text-gray-500">No events yet.</p>
          ) : (
            <ul className="text-xs font-mono bg-gray-950 rounded-lg p-3 max-h-96 overflow-auto space-y-0.5" data-testid="debug-traces">
              {events.map((e, i) => (
                <li key={e.event_id ?? i} className="text-gray-400 break-all">
                  <span className="text-gray-600">{e.timestamp ?? ''}</span>{' '}
                  <span className="text-emerald-400">{e.event_type}</span>
                  {e.node_id && <span className="text-sky-400"> [{e.node_id}]</span>}
                  {e.payload && <span> {JSON.stringify(e.payload)}</span>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      {job && !running && (
        <Card title="Result">
          {post?.fictitious && <p className="text-xs text-amber-300 mb-2">Mock run: results are fictitious data.</p>}
          {expId ? (
            <p className="text-sm text-gray-300">
              Experiment{' '}
              <button
                onClick={() => onOpenExperiment?.(expId)}
                className="text-emerald-400 hover:underline"
              >
                {expId}
              </button>
              . Open it in the Experiments tab for status, report and export.
            </p>
          ) : (
            <p className="text-sm text-gray-400">The job produced no experiment.</p>
          )}
          {post?.data.usage_reason !== undefined && (
            <p className="mt-2 text-xs text-gray-500">usage: null ({String(post.data.usage_reason)})</p>
          )}
          {post && post.outcome === 'failed' && <p className="mt-2 text-xs text-red-400">{post.message}</p>}
        </Card>
      )}
    </div>
  )
}
