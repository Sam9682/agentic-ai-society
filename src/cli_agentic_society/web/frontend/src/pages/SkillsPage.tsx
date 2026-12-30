import { useCallback, useEffect, useState } from 'react'
import { ArrowLeft, RefreshCw, Upload } from 'lucide-react'
import { api, ApiError, type SkillDetail, type SkillRow, type SkillsSyncResponse } from '../api'
import { useStore } from '../store'
import { Card, btn } from '../components/Card'
import { ConfirmModal } from '../components/ConfirmModal'

const errText = (e: unknown) => (e instanceof ApiError ? e.detail : 'unavailable')

function SkillView({ name, onBack }: { name: string; onBack: () => void }) {
  const [d, setD] = useState<SkillDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .getSkill(name)
      .then(setD)
      .catch((e) => setError(errText(e)))
  }, [name])

  return (
    <div className="space-y-4">
      <button onClick={onBack} className={btn}>
        <ArrowLeft size={14} /> Back
      </button>
      {error && (
        <p className="text-sm text-red-400" role="alert">
          {error}
        </p>
      )}
      {!d && !error && <p className="text-sm text-gray-500">Loading...</p>}
      {d && (
        <>
          <Card title={`${d.name} ${d.version}`}>
            <dl className="text-sm space-y-1">
              {(
                [
                  ['Content hash', d.content_hash],
                  ['Source commit', d.source_commit ?? 'null'],
                  ['Path', d.path],
                  ['Roles', d.roles.join(', ') || 'none'],
                  ['Permissions', d.permissions.join(', ') || 'none'],
                ] as const
              ).map(([k, v]) => (
                <div key={k} className="flex justify-between gap-4">
                  <dt className="text-gray-500">{k}</dt>
                  <dd className="text-gray-200 break-all text-right">{v}</dd>
                </div>
              ))}
            </dl>
          </Card>
          <Card title="SKILL.md">
            <pre
              data-testid="skill-body"
              className="max-h-[32rem] overflow-auto rounded-lg bg-gray-950 p-3 text-xs text-gray-300 whitespace-pre-wrap"
            >
              {d.body}
            </pre>
          </Card>
          <div className="grid gap-4 md:grid-cols-2">
            <Card title="Input schema">
              <pre className="max-h-64 overflow-auto text-xs text-gray-300">
                {JSON.stringify(d.input_schema, null, 2)}
              </pre>
            </Card>
            <Card title="Output schema">
              <pre className="max-h-64 overflow-auto text-xs text-gray-300">
                {JSON.stringify(d.output_schema, null, 2)}
              </pre>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

function SyncCard() {
  const showSnackbar = useStore((s) => s.showSnackbar)
  const [res, setRes] = useState<SkillsSyncResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const run = async (dryRun: boolean) => {
    setBusy(true)
    try {
      const r = await api.syncSkills(dryRun)
      setRes(r)
      setError(null)
      if (!dryRun) showSnackbar({ type: 'success', message: `Synced ${r.items.length} files` })
    } catch (e) {
      setError(errText(e))
      if (!dryRun) showSnackbar({ type: 'error', message: `Sync failed: ${errText(e)}` })
    } finally {
      setBusy(false)
      setConfirm(false)
    }
  }

  return (
    <Card title="Skills sync">
      <p className="text-sm text-gray-400 mb-3">
        Compiles skills into the workspace (runs/local/local). Preview first, then apply.
      </p>
      <div className="flex gap-2">
        <button onClick={() => void run(true)} disabled={busy} className={btn}>
          <RefreshCw size={14} /> Dry run
        </button>
        <button
          onClick={() => setConfirm(true)}
          disabled={busy || !res || !res.dry_run}
          className={`${btn} text-amber-300`}
        >
          <Upload size={14} /> Apply
        </button>
      </div>
      {error && (
        <p className="mt-2 text-sm text-red-400" role="alert">
          {error}
        </p>
      )}
      {res && (
        <div className="mt-3 text-sm" data-testid="sync-result">
          <p className="text-gray-300">
            {res.dry_run ? 'Dry run' : 'Applied'}: {res.items.length} items
            {res.message ? ` (${res.message})` : ''}
          </p>
          <ul className="list-disc pl-5 text-gray-400 break-all">
            {res.items.map((i) => (
              <li key={i.path}>
                {i.action} {i.path}
              </li>
            ))}
          </ul>
        </div>
      )}
      <ConfirmModal
        open={confirm}
        title="Apply skills sync"
        message="Writes the compiled skill files into the workspace."
        details={[{ label: 'Files', value: String(res?.items.length ?? 0) }]}
        variant="warning"
        confirmLabel="Apply"
        loading={busy}
        onConfirm={() => void run(false)}
        onCancel={() => setConfirm(false)}
      />
    </Card>
  )
}

export default function SkillsPage() {
  const [rows, setRows] = useState<SkillRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setRows((await api.listSkills()).skills)
      setError(null)
    } catch (e) {
      setError(errText(e))
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  if (selected) return <SkillView name={selected} onBack={() => setSelected(null)} />

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Skills</h2>
        <button onClick={() => void load()} className={btn}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>
      <Card title="Skills">
        {error ? (
          <p className="text-sm text-red-400" role="alert">
            Skills unavailable: {error}
          </p>
        ) : rows === null ? (
          <p className="text-sm text-gray-500">Loading...</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-gray-500">No skills found.</p>
        ) : (
          <table className="w-full text-sm" data-testid="skills-table">
            <thead>
              <tr className="text-left text-gray-500 border-b border-gray-800">
                <th className="py-1.5 pr-4 font-medium">Name</th>
                <th className="py-1.5 pr-4 font-medium">Version</th>
                <th className="py-1.5 font-medium">Content hash</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name} className="border-b border-gray-800/60 last:border-0">
                  <td className="py-1.5 pr-4">
                    <button
                      onClick={() => setSelected(r.name)}
                      className="text-emerald-400 hover:underline"
                    >
                      {r.name}
                    </button>
                  </td>
                  <td className="py-1.5 pr-4 text-gray-300">{r.version}</td>
                  <td className="py-1.5 text-gray-500 break-all">{r.content_hash}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <SyncCard />
    </div>
  )
}
