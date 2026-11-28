/** Format a price in Egyptian Pounds */
export function formatPrice(price: number): string {
  return `${price.toLocaleString('en-EG', { minimumFractionDigits: 0, maximumFractionDigits: 2 })} EGP`
}

/** Relative time: "3 days ago", "today", etc. */
export function relativeDate(dateStr: string): string {
  const ms = Date.now() - new Date(dateStr).getTime()
  const days = Math.floor(ms / 86_400_000)
  if (days === 0) return 'today'
  if (days === 1) return 'yesterday'
  if (days < 7) return `${days} days ago`
  if (days < 30) return `${Math.floor(days / 7)}w ago`
  return `${Math.floor(days / 30)}mo ago`
}

/** Price change summary for a store price */
export function priceChange(
  current: number,
  prev: number | null,
  prevDate: string | null
): { direction: 'up' | 'down' | 'same'; delta: number; deltaEgp: number; date: string } | null {
  if (prev === null || prevDate === null) return null
  const deltaEgp = current - prev
  if (Math.abs(deltaEgp) < 0.01) return null
  const delta = Math.round((deltaEgp / prev) * 100)
  return {
    direction: deltaEgp > 0 ? 'up' : 'down',
    delta: Math.abs(delta),
    deltaEgp: Math.abs(deltaEgp),
    date: relativeDate(prevDate),
  }
}
