import { Construction } from 'lucide-react'

export function Placeholder({ title }: { title: string }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-gray-500">
      <Construction size={32} className="mb-3" />
      <h2 className="text-base font-semibold text-gray-300">{title}</h2>
      <p className="text-sm mt-1">This page is not implemented yet.</p>
    </div>
  )
}
