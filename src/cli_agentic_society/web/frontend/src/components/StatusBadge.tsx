interface StatusStyle {
  label: string
  dotClass: string
  bgClass: string
  textClass: string
  pulse?: boolean
}

const make = (name: string, label: string, pulse = false): StatusStyle => ({
  label,
  dotClass: `bg-cas-${name}`,
  bgClass: `bg-cas-${name}/10`,
  textClass: `text-cas-${name}`,
  pulse,
})

// Tailwind scans source text, so the class names must appear literally.
// bg-cas-success bg-cas-info bg-cas-accent bg-cas-warning bg-cas-danger bg-cas-neutral
// bg-cas-success/10 bg-cas-info/10 bg-cas-accent/10 bg-cas-warning/10 bg-cas-danger/10 bg-cas-neutral/10
// text-cas-success text-cas-info text-cas-accent text-cas-warning text-cas-danger text-cas-neutral
export const STATUS_CONFIG: Record<string, StatusStyle> = {
  OK: make('success', 'OK'),
  PASS: make('success', 'Pass'),
  COMPLETED: make('accent', 'Completed'),
  SUCCEEDED: make('accent', 'Succeeded'),
  RUNNING: make('info', 'Running', true),
  QUEUED: make('neutral', 'Queued'),
  PLANNED: make('info', 'Planned'),
  WARN: make('warning', 'Warning'),
  WARNING: make('warning', 'Warning'),
  FAIL: make('danger', 'Fail'),
  FAILED: make('danger', 'Failed'),
  ERROR: make('danger', 'Error'),
  CANCELLED: make('neutral', 'Cancelled'),
  STOPPED: make('neutral', 'Stopped'),
}

export const UNKNOWN_CONFIG: StatusStyle = make('neutral', 'Unknown')

export function StatusBadge({ status }: { status: string | null | undefined }) {
  const key = status ? status.toUpperCase() : ''
  const config = STATUS_CONFIG[key] ?? (status ? { ...UNKNOWN_CONFIG, label: status } : UNKNOWN_CONFIG)
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full ${config.bgClass}`}>
      <span className={`w-2 h-2 rounded-full ${config.dotClass} ${config.pulse ? 'animate-pulse' : ''}`} />
      <span className={`text-xs font-medium ${config.textClass}`}>{config.label}</span>
    </span>
  )
}
