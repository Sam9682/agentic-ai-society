import { useState } from 'react'
import { FolderPlus, Hammer } from 'lucide-react'
import { api, ApiError, type BenchmarkBuildResponse, type InitResponse } from '../api'
import { useStore } from '../store'
import { Card, btn, input } from '../components/Card'
import { ConfirmModal } from '../components/ConfirmModal'

const errText = (e: unknown) => (e instanceof ApiError ? e.detail : 'unavailable')

function BenchmarkCard() {
  const showSnackbar = useStore((s) => s.showSnackbar)
  const [seed, setSeed] = useState(0)
  const [perCell, setPerCell] = useState(5)
  const [busy, setBusy] = useState(false)
  const [overwrite, setOverwrite] = useState(false)
  const [res, setRes] = useState<BenchmarkBuildResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  const build = async (ow: boolean) => {
    setBusy(true)
    try {
      const r = await api.buildBenchmark({ seed, per_cell: perCell, overwrite: ow })
      setRes(r)
      setError(null)
      setOverwrite(false)
      showSnackbar({ type: 'success', message: `Benchmark built: ${r.tasks} tasks` })
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setOverwrite(true)
      } else {
        setError(errText(e))
        setOverwrite(false)
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Benchmark">
      <div className="flex flex-wrap items-end gap-4 text-sm">
        <label className="flex flex-col gap-1 text-gray-400">
          Seed
          <input
            type="number"
            aria-label="Seed"
            value={seed}
            onChange={(e) => setSeed(Number(e.target.value))}
            className={`${input} w-28`}
          />
        </label>
        <label className="flex flex-col gap-1 text-gray-400">
          Tasks per cell
          <input
            type="number"
            aria-label="Tasks per cell"
            min={1}
            max={1000}
            value={perCell}
            onChange={(e) => setPerCell(Number(e.target.value))}
            className={`${input} w-28`}
          />
        </label>
        <button
          onClick={() => void build(false)}
          disabled={busy || !Number.isInteger(perCell) || perCell < 1 || perCell > 1000}
          className={btn}
        >
          <Hammer size={14} /> Build benchmark
        </button>
      </div>
      {error && (
        <p className="mt-2 text-sm text-red-400" role="alert">
          {error}
        </p>
      )}
      {res && (
        <div className="mt-3 text-sm text-gray-300" data-testid="benchmark-result">
          <p className="break-all">{res.path}</p>
          <p>
            {res.tasks} tasks, families: {res.families.join(', ')}
          </p>
        </div>
      )}
      <ConfirmModal
        open={overwrite}
        title="Overwrite benchmark"
        message="The benchmark manifest already exists. Building again replaces it."
        details={[
          { label: 'Seed', value: String(seed) },
          { label: 'Tasks per cell', value: String(perCell) },
        ]}
        confirmLabel="Overwrite"
        loading={busy}
        onConfirm={() => void build(true)}
        onCancel={() => setOverwrite(false)}
      />
    </Card>
  )
}

function InitCard() {
  const showSnackbar = useStore((s) => s.showSnackbar)
  const [dir, setDir] = useState('')
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState<InitResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  const init = async () => {
    setBusy(true)
    try {
      const r = await api.initWorkspace(dir.trim())
      setRes(r)
      setError(null)
      showSnackbar({ type: 'success', message: `Workspace initialised: ${r.directory}` })
    } catch (e) {
      setRes(null)
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card title="Workspace init">
      <div className="flex flex-wrap items-end gap-4 text-sm">
        <label className="flex flex-col gap-1 text-gray-400">
          Directory
          <input
            aria-label="Directory"
            value={dir}
            onChange={(e) => setDir(e.target.value)}
            placeholder="my-workspace"
            className={`${input} w-72`}
          />
        </label>
        <button onClick={() => void init()} disabled={busy || dir.trim() === ''} className={btn}>
          <FolderPlus size={14} /> Initialise
        </button>
      </div>
      {error && (
        <p className="mt-2 text-sm text-red-400" role="alert">
          {error}
        </p>
      )}
      {res && (
        <div className="mt-3 text-sm space-y-2" data-testid="init-result">
          <p className="text-gray-300 break-all">{res.directory}</p>
          <ul className="list-disc pl-5 text-gray-400 break-all">
            {res.created.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
          {res.next_steps.length > 0 && (
            <>
              <p className="text-gray-500">Next steps</p>
              <ul className="list-disc pl-5 text-gray-300">
                {res.next_steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </Card>
  )
}

export default function WorkspacePage() {
  return (
    <div className="space-y-6">
      <h2 className="text-base font-semibold text-white">Workspace</h2>
      <InitCard />
      <BenchmarkCard />
    </div>
  )
}
