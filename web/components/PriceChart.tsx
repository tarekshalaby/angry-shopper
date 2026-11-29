'use client'

import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { store } from '@/lib/stores'
import { StoreLogo, StoreTitle } from './StoreBadge'

export type Series = { vendor: string; points: { day: string; price: number }[] }

/** Step chart of each store's price; history stores changes only, so lines step and carry forward. */
export function PriceChart({ series, days }: { series: Series[]; days: string[] }) {
  const last: Record<string, number> = {}
  const data = days.map(day => {
    for (const s of series) {
      const p = s.points.find(pt => pt.day === day)
      if (p) last[s.vendor] = p.price
    }
    return { day, ...last }
  })

  return (
    <div>
    <div className="h-56 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 8, left: -8, bottom: 0 }}>
          <CartesianGrid stroke="#f1ece4" vertical={false} />
          <XAxis
            dataKey="day"
            tick={{ fontSize: 11, fill: '#a8a199' }}
            tickLine={false}
            axisLine={false}
            minTickGap={24}
            tickFormatter={d => new Date(d).toLocaleDateString('en-US', { day: 'numeric', month: 'short' })}
          />
          <YAxis
            tick={{ fontSize: 11, fill: '#a8a199' }}
            tickLine={false}
            axisLine={false}
            width={48}
            domain={['auto', 'auto']}
          />
          <Tooltip
            contentStyle={{ borderRadius: 12, border: '1px solid #e8e2d8', fontSize: 12 }}
            labelFormatter={d => new Date(d).toLocaleDateString('en-US', { weekday: 'short', day: 'numeric', month: 'short' })}
            formatter={(v, name) => [`EGP ${v}`, store(String(name)).label]}
          />
          {series.map(s => (
            <Line
              key={s.vendor}
              type="stepAfter"
              dataKey={s.vendor}
              stroke={store(s.vendor).color}
              strokeWidth={2.5}
              dot={false}
              connectNulls
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
    <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1.5 text-xs font-semibold text-ink-2">
      {series.map(s => (
        <li key={s.vendor} className="flex items-center gap-1.5">
          <span className="h-[3px] w-4 rounded-full" style={{ background: store(s.vendor).color }} aria-hidden />
          <StoreLogo slug={s.vendor} size={16} />
          <StoreTitle slug={s.vendor} />
        </li>
      ))}
    </ul>
    </div>
  )
}
