import { FlaskConical } from 'lucide-react'
import { useStore } from '../store'

/** Visible in every view while the session runtime is `mock`: results are fictitious. */
export function MockBanner() {
  const mode = useStore((s) => s.session?.runtime.mode)
  if (mode !== 'mock') return null
  return (
    <div
      role="status"
      data-testid="mock-banner"
      className="border-b border-amber-700/50 bg-amber-900/30 text-amber-200"
    >
      <div className="max-w-7xl mx-auto px-6 py-2 flex items-center gap-2 text-sm">
        <FlaskConical size={16} className="shrink-0" />
        <span>
          <strong className="font-semibold">Mock runtime.</strong> All results shown are fictitious and
          no real agent ran.
        </span>
      </div>
    </div>
  )
}
