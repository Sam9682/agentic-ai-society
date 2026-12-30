import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, Ban, Download, FileText, Play, RefreshCw, Trash2 } from 'lucide-react'
import {
  api,
  ApiError,
  type CleanupResponse,
  type ExperimentDetail,
  type ExperimentRow,
  type ExportResponse,
  type ManifestRow,
  type ReportResponse,
} from '../api'
import { useStore } from '../store'
import { StatusBadge } from '../components/StatusBadge'
import { ConfirmModal } from '../components/ConfirmModal'

const errText = (e: unknown) => (e instanceof ApiError ? e.detail : 'unavailable')
const TERMINAL = new Set(['COMPLETED', 'SUCCEEDED', 'CANCELLED'])
const btn =
  'px-3 py-1.5 rounded-lg text-sm text-gray-300 hover:bg-gray-800 flex items-center gap-2 disabled:opacity-50'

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

const num = (v: number | null | undefined, reason?: string | null) =>
  v === null || v === undefined ? (
    <span className="text-gray-500">null{reason ? ` (${reason})` : ''}</span>
  ) : (
    String(v)
  )

export function RunCounts({ runs }: { runs: Record<string, number> }) {
  const entries = Object.entries(runs)
  if (entries.length === 0) return <span className="text-gray-500">no runs</span>
  return (
    <span className="text-xs text-gray-300">
      {entries.map(([k, v]) => `${k}: ${v}`).join(', ')}
    </span>
  )
}

function Fictitious({ show }: { show: boolean }) {
  return show ? <span className="ml-2 text-xs text-amber-300">(fictitious data)</span> : null
}

export function ExperimentList({
  rows,
  onOpen,
}: {
  rows: ExperimentRow[]
  onOpen: (id: string) => void
}) {
  return (
    <table className="w-full text-sm" data-testid="experiments-table">
      <thead>
        <tr className="text-left text-gray-500 border-b border-gray-800">
          <th className="py-1.5 pr-4 font-medium">Experiment</th>
          <th className="py-1.5 pr-4 font-medium">State</th>
          <th className="py-1.5 pr-4 font-medium">Runtime</th>
          <th className="py-1.5 pr-4 font-medium">Runs</th>
          <th className="py-1.5 font-medium">Created</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.experiment_id} className="border-b border-gray-800/60 last:border-0">
            <td className="py-1.5 pr-4">
              <button
                onClick={() => onOpen(r.experiment_id)}
                className="text-emerald-400 hover:underline text-left"
              >
                {r.experiment_id}
              </button>
              <div className="text-xs text-gray-500">{r.name}</div>
            </td>
            <td className="py-1.5 pr-4">
              <StatusBadge status={r.state} />
            </td>
            <td className="py-1.5 pr-4 text-gray-300">
              {r.runtime_mode}
              <Fictitious show={r.fictitious} />
            </td>
            <td className="py-1.5 pr-4">
              <span className="text-gray-200 mr-2">{r.runs_total}</span>
              <RunCounts runs={r.runs} />
            </td>
            <td className="py-1.5 text-gray-400">{r.created_at}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Detail({ id, onBack }: { id: string; onBack: () => void }) {
  const showSnackbar = useStore((s) => s.showSnackbar)
  const [d, setD] = useState<ExperimentDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [report, setReport] = useState<ReportResponse | null>(null)
  const [reportError, setReportError] = useState<string | null>(null)
  const [exported, setExported] = useState<ExportResponse | null>(null)
  const [manifests, setManifests] = useState<ManifestRow[]>([])
  const [manifest, setManifest] = useState('')
  const [runtime, setRuntime] = useState<'mock' | 'real'>('mock')
  const [modal, setModal] = useState<'cancel' | 'resume' | null>(null)

  const load = useCallback(async () => {
    try {
      setD(await api.getExperiment(id))
      setError(null)
    } catch (e) {
      setError(errText(e))
    }
  }, [id])

  useEffect(() => {
    void load()
    api
      .listManifests()
      .then((m) => {
        const valid = m.manifests.filter((x) => x.valid)
        setManifests(valid)
        setManifest((cur) => cur || valid[0]?.file || '')
      })
      .catch(() => setManifests([]))
  }, [load])

  const act = async (name: string, fn: () => Promise<string>) => {
    setBusy(name)
    try {
      showSnackbar({ type: 'success', message: await fn() })
    } catch (e) {
      showSnackbar({ type: 'error', message: `${name} failed: ${errText(e)}` })
    } finally {
      setBusy(null)
    }
  }

  const refresh = () =>
    act('Status', async () => {
      const s = await api.getExperimentStatus(id)
      setD((cur) => (cur ? { ...cur, state: s.state, runs: s.runs } : cur))
      return `State: ${s.state}`
    })

  const viewReport = async () => {
    setBusy('Report')
    try {
      setReport(await api.getReport(id))
      setReportError(null)
    } catch (e) {
      setReport(null)
      setReportError(errText(e))
    } finally {
      setBusy(null)
    }
  }

  const buildReport = () =>
    act('Report build', async () => {
      const r = await api.buildReport(id)
      setReport(r)
      setReportError(null)
      return 'Report built'
    })

  const doExport = () =>
    act('Export', async () => {
      const r = await api.exportExperiment(id)
      setExported(r)
      return `Exported ${r.files.length} files`
    })

  const doCancel = async () => {
    await act('Cancel', async () => {
      const r = await api.cancelExperiment(id)
      await load()
      return r.exit_code === 0
        ? 'Cancelled'
        : `Cancel finished with exit code ${r.exit_code}${r.message ? `: ${r.message}` : ''}`
    })
    setModal(null)
  }

  const doResume = async () => {
    await act('Resume', async () => {
      const j = await api.resumeExperiment(id, {
        manifest,
        runtime,
        confirm_hash: runtime === 'real' ? (d?.plan_hash ?? null) : null,
      })
      await load()
      return `Resume job ${j.job_id} ${j.state}`
    })
    setModal(null)
  }

  if (error) {
    return (
      <div className="space-y-3">
        <button onClick={onBack} className={btn}>
          <ArrowLeft size={14} /> Back
        </button>
        <p className="text-sm text-red-400" role="alert">
          {error}
        </p>
      </div>
    )
  }
  if (!d) return <p className="text-sm text-gray-500">Loading...</p>

  const terminal = TERMINAL.has(d.state.toUpperCase())
  const phaseKeys = Array.from(new Set(d.phases.flatMap((p) => Object.keys(p))))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <button onClick={onBack} className={btn}>
            <ArrowLeft size={14} /> Back
          </button>
          <h2 className="text-base font-semibold text-white">{d.experiment_id}</h2>
          <StatusBadge status={d.state} />
          <Fictitious show={d.fictitious} />
        </div>
        <div className="flex flex-wrap gap-1">
          <button onClick={() => void refresh()} disabled={busy !== null} className={btn}>
            <RefreshCw size={14} /> Refresh status
          </button>
          <button onClick={() => void viewReport()} disabled={busy !== null} className={btn}>
            <FileText size={14} /> View report
          </button>
          <button onClick={() => void buildReport()} disabled={busy !== null} className={btn}>
            <FileText size={14} /> Build report
          </button>
          <button onClick={() => void doExport()} disabled={busy !== null} className={btn}>
            <Download size={14} /> Export
          </button>
          <button
            onClick={() => setModal('resume')}
            disabled={busy !== null || terminal || !manifest}
            className={btn}
          >
            <Play size={14} /> Resume
          </button>
          <button
            onClick={() => setModal('cancel')}
            disabled={busy !== null || terminal}
            className={`${btn} text-red-300`}
          >
            <Ban size={14} /> Cancel
          </button>
        </div>
      </div>

      {d.note && <p className="text-sm text-amber-300">{d.note}</p>}

      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Manifest">
          <dl>
            <Row label="Name">{d.name}</Row>
            <Row label="Kind">{d.kind ?? 'null'}</Row>
            <Row label="Dataset">{d.dataset ?? 'null'}</Row>
            <Row label="Seed">{num(d.seed)}</Row>
            <Row label="Manifest hash">{d.manifest_hash ?? 'null'}</Row>
            <Row label="Plan hash">{d.plan_hash ?? 'null'}</Row>
            <Row label="Policy version">{d.policy_version ?? 'null'}</Row>
            <Row label="Rerun of">{d.rerun_of ?? 'none'}</Row>
            <Row label="Comparability">{d.comparability}</Row>
            <Row label="Runtime">{d.runtime_mode}</Row>
            <Row label="Created">{d.created_at}</Row>
            <Row label="Updated">{d.updated_at}</Row>
          </dl>
        </Card>
        <Card title="Plan and runs">
          <dl>
            <Row label="Runs planned">{num(d.runs_planned)}</Row>
            <Row label="Runs stored">{d.runs_stored}</Row>
            <Row label="Run states">
              <RunCounts runs={d.runs} />
            </Row>
            <Row label="Tokens per run">{num(d.tokens_per_run)}</Row>
            <Row label="Token ceiling">{num(d.token_ceiling)}</Row>
            <Row label="Max sessions">{num(d.max_sessions)}</Row>
            <Row label="Estimated cost">
              {num(d.estimated_cost)}{' '}
              <span className="text-xs text-gray-500">({d.estimated_cost_note})</span>
            </Row>
            <Row label="Artifacts">
              {d.artifact_dir ?? 'null'}
              {d.artifact_dir_exists === false && ' (missing)'}
            </Row>
            <Row label="Events">{d.events_dir}</Row>
          </dl>
          {d.blockers.length > 0 && (
            <ul className="list-disc pl-5 mt-2 text-sm text-red-300">
              {d.blockers.map((b) => (
                <li key={b}>{b}</li>
              ))}
            </ul>
          )}
          {d.missing_capabilities.length > 0 && (
            <p className="mt-2 text-sm text-amber-300">
              Missing capabilities: {d.missing_capabilities.join(', ')}
            </p>
          )}
        </Card>
      </div>

      <Card title="Phases">
        {d.phases.length === 0 ? (
          <p className="text-sm text-gray-500">No phases recorded.</p>
        ) : (
          <table className="w-full text-sm" data-testid="phases-table">
            <thead>
              <tr className="text-left text-gray-500 border-b border-gray-800">
                {phaseKeys.map((k) => (
                  <th key={k} className="py-1.5 pr-4 font-medium">
                    {k}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.phases.map((p, i) => (
                <tr key={i} className="border-b border-gray-800/60 last:border-0">
                  {phaseKeys.map((k) => (
                    <td key={k} className="py-1.5 pr-4 text-gray-300 break-all">
                      {typeof p[k] === 'object' ? JSON.stringify(p[k]) : String(p[k] ?? '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Budget ledger">
          {d.ledger.length === 0 ? (
            <p className="text-sm text-gray-500">null ({d.ledger_reason ?? 'no reason given'})</p>
          ) : (
            <table className="w-full text-sm" data-testid="ledger-table">
              <thead>
                <tr className="text-left text-gray-500 border-b border-gray-800">
                  <th className="py-1.5 pr-4 font-medium">Dimension</th>
                  <th className="py-1.5 pr-4 font-medium">Reserved</th>
                  <th className="py-1.5 pr-4 font-medium">Consumed</th>
                  <th className="py-1.5 font-medium">Released</th>
                </tr>
              </thead>
              <tbody>
                {d.ledger.map((l) => (
                  <tr key={l.dimension} className="border-b border-gray-800/60 last:border-0">
                    <td className="py-1.5 pr-4 text-gray-200">{l.dimension}</td>
                    <td className="py-1.5 pr-4">{num(l.reserved)}</td>
                    <td className="py-1.5 pr-4">{num(l.consumed)}</td>
                    <td className="py-1.5">{num(l.released)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card title="Usage">
          {d.usage.length === 0 ? (
            <p className="text-sm text-gray-500">null ({d.usage_reason ?? 'no reason given'})</p>
          ) : (
            <table className="w-full text-sm" data-testid="usage-table">
              <thead>
                <tr className="text-left text-gray-500 border-b border-gray-800">
                  <th className="py-1.5 pr-3 font-medium">Provenance</th>
                  <th className="py-1.5 pr-3 font-medium">Records</th>
                  <th className="py-1.5 pr-3 font-medium">In</th>
                  <th className="py-1.5 pr-3 font-medium">Out</th>
                  <th className="py-1.5 pr-3 font-medium">Cost (real)</th>
                  <th className="py-1.5 font-medium">Cost (estimated)</th>
                </tr>
              </thead>
              <tbody>
                {d.usage.map((u) => (
                  <tr key={u.provenance} className="border-b border-gray-800/60 last:border-0">
                    <td className="py-1.5 pr-3 text-gray-200">{u.provenance}</td>
                    <td className="py-1.5 pr-3">{u.records}</td>
                    <td className="py-1.5 pr-3">{num(u.input_tokens, d.usage_missing_reasons.input_tokens)}</td>
                    <td className="py-1.5 pr-3">{num(u.output_tokens, d.usage_missing_reasons.output_tokens)}</td>
                    <td className="py-1.5 pr-3">{num(u.cost_real, d.usage_missing_reasons.cost_real)}</td>
                    <td className="py-1.5">{num(u.cost_estimated, d.usage_missing_reasons.cost_estimated)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {Object.entries(d.usage_missing_reasons).length > 0 && (
            <ul className="mt-2 text-xs text-gray-500 space-y-0.5">
              {Object.entries(d.usage_missing_reasons).map(([k, v]) => (
                <li key={k}>
                  {k}: {v}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {(report || reportError) && (
        <Card title="Report">
          {reportError && (
            <p className="text-sm text-amber-300" role="alert">
              {reportError}
            </p>
          )}
          {report && (
            <div className="space-y-2 text-sm">
              {report.banner && <p className="text-amber-300">{report.banner}</p>}
              <dl>
                <Row label="Built now">{report.built ? 'yes' : 'no (existing report)'}</Row>
                <Row label="JSON">{report.json_path}</Row>
                <Row label="HTML">{report.html_path}</Row>
                <Row label="CSV">{report.csv_files.join(', ') || 'none'}</Row>
              </dl>
              <pre className="max-h-96 overflow-auto rounded-lg bg-gray-950 p-3 text-xs text-gray-300">
                {JSON.stringify(report.report, null, 2)}
              </pre>
            </div>
          )}
        </Card>
      )}

      {exported && (
        <Card title="Export">
          <p className="text-sm text-gray-400 mb-2">
            {exported.dir}
            <Fictitious show={exported.fictitious} />
          </p>
          <ul className="list-disc pl-5 text-sm text-gray-300">
            {exported.files.map((f) => (
              <li key={f}>{f}</li>
            ))}
          </ul>
        </Card>
      )}

      <ConfirmModal
        open={modal === 'cancel'}
        title="Cancel experiment"
        message="Stops active jobs of this experiment, then releases its sessions and reserved budget."
        details={[{ label: 'Experiment', value: d.experiment_id }]}
        confirmLabel="Cancel experiment"
        cancelLabel="Keep running"
        loading={busy === 'Cancel'}
        onConfirm={() => void doCancel()}
        onCancel={() => setModal(null)}
      />
      <ConfirmModal
        open={modal === 'resume'}
        title="Resume experiment"
        message={
          runtime === 'real'
            ? 'A real run spends budget. Type the stored plan hash to confirm.'
            : 'Resume with the mock runtime. Results are fictitious.'
        }
        details={[
          { label: 'Experiment', value: d.experiment_id },
          { label: 'Manifest', value: manifest },
          { label: 'Runtime', value: runtime },
        ]}
        variant="warning"
        confirmLabel="Resume"
        confirmationText={runtime === 'real' ? (d.plan_hash ?? undefined) : undefined}
        loading={busy === 'Resume'}
        onConfirm={() => void doResume()}
        onCancel={() => setModal(null)}
      />
      {!terminal && (
        <Card title="Resume settings">
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label className="flex items-center gap-2 text-gray-400">
              Manifest
              <select
                aria-label="Resume manifest"
                value={manifest}
                onChange={(e) => setManifest(e.target.value)}
                className="bg-gray-950 border border-gray-700 rounded-lg px-2 py-1 text-gray-200"
              >
                {manifests.length === 0 && <option value="">no manifests</option>}
                {manifests.map((m) => (
                  <option key={m.file} value={m.file}>
                    {m.file}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2 text-gray-400">
              Runtime
              <select
                aria-label="Resume runtime"
                value={runtime}
                onChange={(e) => setRuntime(e.target.value as 'mock' | 'real')}
                className="bg-gray-950 border border-gray-700 rounded-lg px-2 py-1 text-gray-200"
              >
                <option value="mock">mock</option>
                <option value="real">real</option>
              </select>
            </label>
          </div>
        </Card>
      )}
    </div>
  )
}

function CleanupCard() {
  const showSnackbar = useStore((s) => s.showSnackbar)
  const [preview, setPreview] = useState<CleanupResponse | null>(null)
  const [result, setResult] = useState<CleanupResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const dryRun = async () => {
    setBusy(true)
    setResult(null)
    try {
      setPreview(await api.cleanup(false))
      setError(null)
    } catch (e) {
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }

  const apply = async () => {
    setBusy(true)
    try {
      const r = await api.cleanup(true)
      setResult(r)
      setPreview(null)
      showSnackbar({ type: 'success', message: r.message })
    } catch (e) {
      showSnackbar({ type: 'error', message: `Cleanup failed: ${errText(e)}` })
    } finally {
      setBusy(false)
      setConfirm(false)
    }
  }

  return (
    <Card title="Cleanup">
      <div className="flex items-center gap-2">
        <button onClick={() => void dryRun()} disabled={busy} className={btn}>
          <Trash2 size={14} /> Preview cleanup (dry run)
        </button>
        {preview && preview.paths.length > 0 && (
          <button onClick={() => setConfirm(true)} disabled={busy} className={`${btn} text-red-300`}>
            Apply cleanup
          </button>
        )}
      </div>
      {error && (
        <p className="mt-2 text-sm text-red-400" role="alert">
          {error}
        </p>
      )}
      {(preview ?? result) && (
        <div className="mt-3 text-sm space-y-1" data-testid="cleanup-result">
          <p className="text-gray-300">{(preview ?? result)!.message}</p>
          <p className="text-gray-500">
            Retention: {(preview ?? result)!.retention_days ?? 'null'} days
            {result && ` | deleted: ${result.deleted ?? 'null'}`}
          </p>
          <ul className="list-disc pl-5 text-gray-400 break-all">
            {(preview ?? result)!.paths.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      <ConfirmModal
        open={confirm}
        title="Apply cleanup"
        message="Permanently deletes the listed paths. This cannot be undone."
        details={[{ label: 'Paths', value: String(preview?.paths.length ?? 0) }]}
        confirmLabel="Delete"
        confirmationText="delete"
        loading={busy}
        onConfirm={() => void apply()}
        onCancel={() => setConfirm(false)}
      />
    </Card>
  )
}

export default function ExperimentsPage({ openId = null }: { openId?: string | null }) {
  const [rows, setRows] = useState<ExperimentRow[] | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<string | null>(openId)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const r = await api.listExperiments()
      setRows(r.experiments)
      setMessage(r.message ?? null)
      setError(null)
    } catch (e) {
      setError(errText(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  if (selected) {
    return (
      <Detail
        id={selected}
        onBack={() => {
          setSelected(null)
          void load()
        }}
      />
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Experiments</h2>
        <button onClick={() => void load()} disabled={loading} className={btn}>
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          Refresh
        </button>
      </div>
      <Card title="Experiments">
        {error ? (
          <p className="text-sm text-red-400" role="alert">
            Experiments unavailable: {error}
          </p>
        ) : rows === null ? (
          <p className="text-sm text-gray-500">Loading...</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-gray-500">{message ?? 'No experiments yet.'}</p>
        ) : (
          <ExperimentList rows={rows} onOpen={setSelected} />
        )}
      </Card>
      <CleanupCard />
    </div>
  )
}
