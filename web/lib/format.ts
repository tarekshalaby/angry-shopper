const TZ = 'Africa/Cairo'

/** 49.95 → "49.95", 50 → "50", 1234.5 → "1,234.50" */
export function price(n: number): string {
  const whole = Number.isInteger(n)
  return n.toLocaleString('en-US', {
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: 2,
  })
}

/** Rounded EGP amount for savings: 12.45 → "12", 0.6 → "0.6" */
export function egp(n: number): string {
  return n >= 10 ? Math.round(n).toLocaleString('en-US') : String(Math.round(n * 10) / 10)
}

export function pct(n: number): string {
  return `${Math.round(n)}%`
}

export function unitPrice(value: number | null, unit: string | null): string | null {
  if (value == null || !unit) return null
  const label = unit === 'pc' ? 'each' : `/ ${unit}`
  return `EGP ${price(Math.round(value * 100) / 100)} ${label}`
}

export function count(n: number): string {
  return n.toLocaleString('en-US')
}

const WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten']

/** Small counts in running text: 6 → "six" */
export function inWords(n: number): string {
  return WORDS[n] ?? count(n)
}

export function timeOfDay(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-US', { timeZone: TZ, hour: 'numeric', minute: '2-digit' })
}

export function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { timeZone: TZ, day: 'numeric', month: 'short' })
}

/** "today", "yesterday", "3 days ago", "12 Nov" */
export function ago(iso: string): string {
  const day = (d: Date) => d.toLocaleDateString('en-CA', { timeZone: TZ })
  const then = new Date(iso)
  const diff = Math.round((Date.parse(day(new Date())) - Date.parse(day(then))) / 86_400_000)
  if (diff <= 0) return 'today'
  if (diff === 1) return 'yesterday'
  if (diff < 7) return `${diff} days ago`
  return shortDate(iso)
}

/** When a hidden store's prices were last read: "on 14 Dec" */
export function lastRead(iso: string | null | undefined): string {
  return iso ? `on ${shortDate(iso)}` : 'over a month ago'
}

/** "checked 5:12 AM today" */
export function checked(iso: string): string {
  const when = ago(iso)
  return when === 'today' || when === 'yesterday' ? `${timeOfDay(iso)} ${when}` : when
}
