/**
 * Three animated dots that show a process is running. Screen readers get ``label``, unless
 * ``decorative`` is set (inside a labelled control, so its accessible name stays unchanged).
 */
export function RunningDots({ label = 'Running', decorative = false }: { label?: string; decorative?: boolean }) {
  const a11y = decorative ? { 'aria-hidden': true as const } : { role: 'status', 'aria-label': label }
  return (
    <span className="inline-flex items-center gap-0.5 ml-1.5" data-testid="running-dots" {...a11y}>
      {[0, 1, 2].map((i) => (
        <span
          key={i}
          aria-hidden="true"
          className="inline-block w-1 h-1 rounded-full bg-current animate-bounce"
          style={{ animationDelay: `${i * 150}ms` }}
        />
      ))}
    </span>
  )
}
