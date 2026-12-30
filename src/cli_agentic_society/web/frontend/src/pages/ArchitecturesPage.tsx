import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, CheckCircle, RefreshCw } from 'lucide-react'
import {
  api,
  ApiError,
  type ArchitectureDetail,
  type ArchitectureRow,
  type ValidateResponse,
  type ValidationRow,
} from '../api'
import { Card, btn } from '../components/Card'
import { StatusBadge } from '../components/StatusBadge'

const errText = (e: unknown) => (e instanceof ApiError ? e.detail : 'unavailable')

type Rec = Record<string, unknown>
const arr = (v: unknown): Rec[] => (Array.isArray(v) ? (v as Rec[]) : [])
const str = (v: unknown) => (v === undefined || v === null ? '' : String(v))

function Validation({ rows }: { rows: ValidationRow[] }) {
  return (
    <ul className="space-y-1 text-sm" data-testid="validation-result">
      {rows.map((r) => (
        <li key={r.file}>
          <StatusBadge status={r.status} /> <span className="text-gray-200">{r.file}</span>
          {r.hash && <span className="text-xs text-gray-500 ml-2">{r.hash}</span>}
          {r.errors.length > 0 && (
            <ul className="list-disc pl-8 text-red-300">
              {r.errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ul>
  )
}

function ArchView({ file, onBack }: { file: string; onBack: () => void }) {
  const [d, setD] = useState<ArchitectureDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [val, setVal] = useState<ValidateResponse | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api
      .getArchitecture(file)
      .then(setD)
      .catch((e) => setError(errText(e)))
  }, [file])

  const validate = async () => {
    setBusy(true)
    try {
      setVal(await api.validateArchitectures([file]))
      setError(null)
    } catch (e) {
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }

  const a = d?.architecture ?? {}
  const nodes = arr(a.nodes)
  const edges = arr(a.edges)
  const coordination = (a.coordination ?? {}) as Rec

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className={btn}>
          <ArrowLeft size={14} /> Back
        </button>
        <h2 className="text-base font-semibold text-white">{file}</h2>
        <button onClick={() => void validate()} disabled={busy} className={btn}>
          <CheckCircle size={14} /> Validate
        </button>
      </div>
      {error && (
        <p className="text-sm text-red-400" role="alert">
          {error}
        </p>
      )}
      {val && (
        <Card title="Validation">
          <Validation rows={val.results} />
        </Card>
      )}
      {!d && !error && <p className="text-sm text-gray-500">Loading...</p>}
      {d && (
        <>
          <Card title="Summary">
            <dl className="text-sm space-y-1">
              {(
                [
                  ['Id', str(a.id)],
                  ['Version', str(a.version)],
                  ['Family', str(a.family)],
                  ['Model', str(a.model_ref)],
                  ['Coordination', `${str(coordination.kind)} (termination: ${str(coordination.termination)})`],
                  ['Entrypoints', arr(a.entrypoints).join(', ') || str(a.entrypoints)],
                  ['Outputs', arr(a.outputs).join(', ') || str(a.outputs)],
                  ['Nodes / edges', `${nodes.length} / ${edges.length}`],
                  ['Hash', d.hash],
                ] as const
              ).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4">
                  <dt className="text-gray-500">{k}</dt>
                  <dd className="text-gray-200 break-all text-right">{v}</dd>
                </div>
              ))}
            </dl>
            {str(a.description) && <p className="mt-2 text-sm text-gray-400">{str(a.description)}</p>}
          </Card>
          <div className="grid gap-4 md:grid-cols-2">
            <Card title="Nodes">
              <table className="w-full text-sm" data-testid="nodes-table">
                <thead>
                  <tr className="text-left text-gray-500 border-b border-gray-800">
                    <th className="py-1.5 pr-3 font-medium">Id</th>
                    <th className="py-1.5 pr-3 font-medium">Kind</th>
                    <th className="py-1.5 font-medium">Role / skills</th>
                  </tr>
                </thead>
                <tbody>
                  {nodes.map((n) => (
                    <tr key={str(n.id)} className="border-b border-gray-800/60 last:border-0">
                      <td className="py-1.5 pr-3 text-gray-200">{str(n.id)}</td>
                      <td className="py-1.5 pr-3 text-gray-300">{str(n.kind)}</td>
                      <td className="py-1.5 text-gray-400">
                        {[str(n.role), ...arr(n.skills).map(String)].filter(Boolean).join(', ')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
            <Card title="Edges">
              {edges.length === 0 ? (
                <p className="text-sm text-gray-500">No edges.</p>
              ) : (
                <ul className="text-sm space-y-1 text-gray-300" data-testid="edges-list">
                  {edges.map((e, i) => (
                    <li key={i}>
                      {str(e.from ?? e.from_)} → {str(e.to)}{' '}
                      <span className="text-xs text-gray-500">
                        on {str(e.event)}
                        {e.condition ? ', conditional' : ''}
                        {e.max_iterations ? `, max ${str(e.max_iterations)} iterations` : ''}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

export default function ArchitecturesPage() {
  const [rows, setRows] = useState<ArchitectureRow[] | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [val, setVal] = useState<ValidateResponse | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const r = await api.listArchitectures()
      setRows(r.architectures)
      setMessage(r.message ?? null)
      setError(null)
    } catch (e) {
      setError(errText(e))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const validateAll = async () => {
    setBusy(true)
    try {
      setVal(await api.validateArchitectures())
      setError(null)
    } catch (e) {
      setVal(null)
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }

  if (selected) return <ArchView file={selected} onBack={() => setSelected(null)} />

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Architectures</h2>
        <div className="flex gap-1">
          <button onClick={() => void validateAll()} disabled={busy} className={btn}>
            <CheckCircle size={14} /> Validate all
          </button>
          <button onClick={() => void load()} className={btn}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>
      <Card title="Architectures">
        {error ? (
          <p className="text-sm text-red-400" role="alert">
            Architectures unavailable: {error}
          </p>
        ) : rows === null ? (
          <p className="text-sm text-gray-500">Loading...</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-gray-500">{message ?? 'No architectures found.'}</p>
        ) : (
          <table className="w-full text-sm" data-testid="architectures-table">
            <thead>
              <tr className="text-left text-gray-500 border-b border-gray-800">
                <th className="py-1.5 pr-4 font-medium">File</th>
                <th className="py-1.5 pr-4 font-medium">Name</th>
                <th className="py-1.5 pr-4 font-medium">Nodes</th>
                <th className="py-1.5 pr-4 font-medium">Coordination</th>
                <th className="py-1.5 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.file} className="border-b border-gray-800/60 last:border-0">
                  <td className="py-1.5 pr-4">
                    <button
                      onClick={() => setSelected(r.file)}
                      className="text-emerald-400 hover:underline"
                    >
                      {r.file}
                    </button>
                  </td>
                  <td className="py-1.5 pr-4 text-gray-300">{r.name}</td>
                  <td className="py-1.5 pr-4 text-gray-300">{r.nodes}</td>
                  <td className="py-1.5 pr-4 text-gray-300">{r.coordination}</td>
                  <td className="py-1.5 text-gray-300">{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {val && (
        <Card title={val.all_valid ? 'Validation: all valid' : 'Validation: errors found'}>
          <Validation rows={val.results} />
        </Card>
      )}
    </div>
  )
}
