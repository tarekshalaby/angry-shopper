'use client'

import {
  LineChart, Line, XAxis, YAxis, Tooltip,
  ResponsiveContainer, CartesianGrid, Legend,
} from 'recharts'
import { VENDOR_COLOR } from '@/lib/constants'
import { PricePoint } from '@/lib/queries'

export function PriceHistoryChart({ history }: { history: PricePoint[] }) {
  if (!history.length) {
    return (
      <div className="h-48 flex items-center justify-center text-gray-400 text-sm">
        No price history yet
      </div>
    )
  }

  // History only records changes, so carry each store's last price forward to today.
  const vendors = [...new Set(history.map(h => h.vendor_name))]
  const changes: Record<string, Record<string, number>> = {}
  for (const h of history) {
    const d = h.scraped_at.slice(0, 10)
    changes[d] = { ...changes[d], [h.vendor_name]: h.price }
  }
  const today = new Date().toISOString().slice(0, 10)
  const dates = [...new Set([...Object.keys(changes), today])].sort()
  if (dates.length < 2) {
    return (
      <div className="h-24 flex items-center justify-center text-gray-400 text-sm text-center px-4">
        Tracking started today. Price changes will show up here.
      </div>
    )
  }
  const last: Record<string, number> = {}
  const chartData = dates.map(date => {
    Object.assign(last, changes[date])
    return { date, ...last }
  })

  return (
    <ResponsiveContainer width="100%" height={220}>
      <LineChart data={chartData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" />
        <XAxis
          dataKey="date"
          tick={{ fontSize: 11, fill: '#9ca3af' }}
          tickFormatter={d => {
            const dt = new Date(d)
            return `${dt.getDate()} ${dt.toLocaleString('default', { month: 'short' })}`
          }}
        />
        <YAxis
          tick={{ fontSize: 11, fill: '#9ca3af' }}
          tickFormatter={v => `${v}`}
          width={40}
        />
        <Tooltip
          contentStyle={{ borderRadius: '12px', border: '1px solid #e5e7eb', fontSize: 12 }}
          formatter={(v) => [`${v} EGP`]}
        />
        {vendors.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
        {vendors.map(v => (
          <Line
            key={v}
            type="stepAfter"
            dataKey={v}
            stroke={VENDOR_COLOR[v] ?? '#6b7280'}
            strokeWidth={2}
            dot={false}
            connectNulls
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}
