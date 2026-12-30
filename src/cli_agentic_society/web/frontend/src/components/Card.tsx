export function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-gray-800 bg-gray-900/60 p-4">
      <h2 className="text-sm font-semibold text-white mb-3">{title}</h2>
      {children}
    </section>
  )
}

export const btn =
  'px-3 py-1.5 rounded-lg text-sm text-gray-300 hover:bg-gray-800 flex items-center gap-2 disabled:opacity-50'

export const input =
  'bg-gray-950 border border-gray-700 rounded-lg px-2 py-1 text-sm text-gray-200'
