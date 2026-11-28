import { priceChange } from '@/lib/utils'

export function PriceChange({
  current,
  prev,
  prevDate,
  verbose = false,
}: {
  current: number
  prev: number | null
  prevDate: string | null
  verbose?: boolean
}) {
  const change = priceChange(current, prev, prevDate)
  if (!change) return null

  const isUp = change.direction === 'up'
  const color = isUp ? 'text-red-500' : 'text-emerald-600'
  const arrow = isUp ? '↑' : '↓'
  const egp   = change.deltaEgp.toFixed(2)

  return (
    <span className={`text-[11px] font-medium ${color}`}>
      {arrow} {egp} EGP
      {verbose && <span className="text-gray-400 font-normal"> · {change.date}</span>}
    </span>
  )
}
