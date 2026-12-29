import { FlaskConical } from 'lucide-react'
import { useStore } from '../store'

/**
 * Visible in every view while the session runtime is fictitious (mock), and a warning when the
 * active config is the shipped example file.
 */
export function MockBanner() {
  const runtime = useStore((s) => s.session?.runtime)
  if (!runtime) return null
  const fictitious = runtime.fictitious === true || runtime.mode === 'mock'
  const example = runtime.config_is_example === true
  if (!fictitious && !example) return null
  return (
    <div
      role="status"
      data-testid="mock-banner"
      className="border-b border-amber-700/50 bg-amber-900/30 text-amber-200"
    >
      <div className="max-w-7xl mx-auto px-6 py-2 flex items-start gap-2 text-sm">
        <FlaskConical size={16} className="shrink-0 mt-0.5" />
        <div>
          {fictitious && (
            <p>
              <strong className="font-semibold">Mock runtime.</strong> All results shown are
              fictitious and no real agent ran.
            </p>
          )}
          {example && (
            <p>
              <strong className="font-semibold">Example config.</strong> The active configuration
              is an example file, not a real setup.
            </p>
          )}
          {runtime.note && <p className="text-amber-300/80">{runtime.note}</p>}
        </div>
      </div>
    </div>
  )
}
