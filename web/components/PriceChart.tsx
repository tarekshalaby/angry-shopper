'use client'

import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { store } from '@/lib/stores'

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
            formatter={(v, name) => [`EGP ${v}`, store(String(name)).name]}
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
  )
}
