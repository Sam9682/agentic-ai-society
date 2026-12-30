import { useCallback, useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { api, ApiError, type ConfigResponse, type DoctorResponse } from '../api'
import { useStore } from '../store'
import { StatusBadge } from '../components/StatusBadge'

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

const errText = (e: unknown) => (e instanceof ApiError ? e.detail : 'unavailable')

export default function HomePage() {
  const session = useStore((s) => s.session)
  const [doctor, setDoctor] = useState<DoctorResponse | null>(null)
  const [config, setConfig] = useState<ConfigResponse | null>(null)
  const [doctorError, setDoctorError] = useState<string | null>(null)
  const [configError, setConfigError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    const [d, c] = await Promise.allSettled([api.getDoctor(), api.getConfig()])
    if (d.status === 'fulfilled') {
      setDoctor(d.value)
      setDoctorError(null)
    } else {
      setDoctorError(errText(d.reason))
    }
    if (c.status === 'fulfilled') {
      setConfig(c.value)
      setConfigError(null)
    } else {
      setConfigError(errText(c.reason))
    }
    setLoading(false)
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const runtime = session?.runtime
  const fictitious = runtime?.fictitious === true || runtime?.mode === 'mock'

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Environment</h2>
        <button
          onClick={() => void load()}
          disabled={loading}
          className="px-3 py-1.5 rounded-lg text-sm text-gray-300 hover:bg-gray-800 flex items-center gap-2 disabled:opacity-50"
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          Refresh
        </button>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Session">
          {session ? (
            <dl>
              <Row label="Version">{session.version}</Row>
              <Row label="Workspace">{session.workspace}</Row>
              <Row label="Write token">{session.token_set ? 'set' : 'not set'}</Row>
              <Row label="Runtime mode">
                <span data-testid="runtime-mode">{runtime?.mode ?? 'unknown'}</span>
                {fictitious && (
                  <span className="ml-2 text-xs text-amber-300">(fictitious data)</span>
                )}
              </Row>
              <Row label="Runtime source">{runtime?.source ?? 'none'}</Row>
              {runtime?.reason && <Row label="Reason">{runtime.reason}</Row>}
              {runtime?.config_path && <Row label="Config file">{runtime.config_path}</Row>}
            </dl>
          ) : (
            <p className="text-sm text-gray-500">Session not loaded.</p>
          )}
        </Card>

        <Card title="Configuration">
          {configError ? (
            <p className="text-sm text-red-400" role="alert">
              Configuration unavailable: {configError}
            </p>
          ) : config ? (
            <dl>
              <Row label="Config file">{config.config_path}</Row>
              <Row label="Runtime">
                {config.runtime} <span className="text-gray-500">({config.runtime_source})</span>
              </Row>
              <Row label="Policy">
                {config.policy.name} ({config.policy.mode})
              </Row>
              <Row label="Token ceiling">{config.policy.max_total_tokens}</Row>
              <Row label="Max parallel agents">{config.policy.max_parallel_agents}</Row>
              <Row label="Network forbidden">{config.policy.forbid_network ? 'yes' : 'no'}</Row>
              <Row label="Default model">{config.default_model ?? 'none'}</Row>
              <Row label="Models">
                {config.models.length === 0
                  ? 'none'
                  : config.models.map((m) => `${m.ref} (${m.backend}/${m.name})`).join(', ')}
              </Row>
              <Row label="Runs dir">{config.store.runs_dir}</Row>
              <Row label="Database">{config.store.db_path}</Row>
              <Row label="Hidden tests">
                {config.store.hidden_tests_configured ? 'configured' : 'not configured'}
              </Row>
              <Row label="CAO API token">
                {config.environment.cao_api_token_set ? 'set' : 'not set'}
              </Row>
              <Row label="CAO base URL">
                {config.environment.cao_base_url_valid
                  ? 'valid'
                  : `invalid${config.environment.cao_base_url_error ? `: ${config.environment.cao_base_url_error}` : ''}`}
              </Row>
            </dl>
          ) : (
            <p className="text-sm text-gray-500">Loading...</p>
          )}
        </Card>
      </div>

      <Card title="Doctor">
        {doctorError ? (
          <p className="text-sm text-red-400" role="alert">
            Doctor unavailable: {doctorError}
          </p>
        ) : doctor ? (
          <div className="space-y-3">
            <div className="flex items-center gap-3 text-sm">
              <StatusBadge status={doctor.ok ? 'OK' : 'FAIL'} />
              <span className="text-gray-400">exit code {doctor.exit_code}</span>
            </div>
            {doctor.fatal && (
              <p className="text-sm text-red-400" role="alert">
                {doctor.fatal}
              </p>
            )}
            <table className="w-full text-sm" data-testid="doctor-table">
              <thead>
                <tr className="text-left text-gray-500 border-b border-gray-800">
                  <th className="py-1.5 pr-4 font-medium">Check</th>
                  <th className="py-1.5 pr-4 font-medium">Status</th>
                  <th className="py-1.5 font-medium">Detail</th>
                </tr>
              </thead>
              <tbody>
                {doctor.checks.map((c) => (
                  <tr key={c.check} className="border-b border-gray-800/60 last:border-0">
                    <td className="py-1.5 pr-4 text-gray-200">{c.check}</td>
                    <td className="py-1.5 pr-4">
                      <StatusBadge status={c.status} />
                    </td>
                    <td className="py-1.5 text-gray-400 break-all">{c.detail}</td>
                  </tr>
                ))}
                {doctor.checks.length === 0 && (
                  <tr>
                    <td colSpan={3} className="py-3 text-gray-500">
                      No checks reported.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
            {doctor.problems.length > 0 && (
              <ul className="list-disc pl-5 text-sm text-amber-300">
                {doctor.problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <p className="text-sm text-gray-500">Loading...</p>
        )}
      </Card>
    </div>
  )
}
