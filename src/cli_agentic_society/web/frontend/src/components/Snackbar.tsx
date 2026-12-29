import { useEffect } from 'react'
import { CheckCircle, Info, XCircle } from 'lucide-react'
import { useStore } from '../store'

const COLORS = {
  success: 'bg-emerald-600 border-emerald-500',
  error: 'bg-red-600 border-red-500',
  info: 'bg-blue-600 border-blue-500',
}

const ICONS = {
  success: <CheckCircle size={18} />,
  error: <XCircle size={18} />,
  info: <Info size={18} />,
}

export function Snackbar() {
  const snackbar = useStore((s) => s.snackbar)
  const hideSnackbar = useStore((s) => s.hideSnackbar)

  useEffect(() => {
    if (!snackbar) return
    const timer = setTimeout(hideSnackbar, 3000)
    return () => clearTimeout(timer)
  }, [snackbar, hideSnackbar])

  if (!snackbar) return null
  return (
    <div
      role="alert"
      className={`fixed bottom-4 right-4 z-50 px-4 py-3 rounded-lg border shadow-lg flex items-center gap-2 text-white ${COLORS[snackbar.type]}`}
    >
      {ICONS[snackbar.type]}
      <span className="text-sm">{snackbar.message}</span>
    </div>
  )
}
