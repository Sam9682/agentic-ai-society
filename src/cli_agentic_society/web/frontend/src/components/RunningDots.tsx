/** Three animated dots that show a process is running. Screen readers get the label. */
export function RunningDots({ label = 'Running' }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-0.5 ml-0.5" role="status" aria-label={label} data-testid="running-dots">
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
