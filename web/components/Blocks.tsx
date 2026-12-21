import Link from 'next/link'
import { aisleLook } from '@/lib/aisles'
import { getShownStores } from '@/lib/catalog'
import { count, inWords, pct } from '@/lib/format'
import type { Aisle, StoreStat } from '@/lib/item'
import { STORES, type StoreSlug } from '@/lib/stores'
import { ArrowRightIcon } from './icons'
import { StoreLogo, StoreTitle } from './StoreBadge'

export function AisleGrid({ aisles, compact = false }: { aisles: Aisle[]; compact?: boolean }) {
  return (
    <div className={`grid gap-2.5 ${compact ? 'grid-cols-3 sm:grid-cols-4 lg:grid-cols-7' : 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-4'}`}>
      {aisles.map(a => {
        const look = aisleLook(a.slug)
        return (
          <Link
            key={a.slug}
            href={`/aisles/${a.slug}`}
            className="group flex flex-col items-center gap-2 rounded-card border border-line bg-card p-3 text-center transition hover:-translate-y-0.5 hover:border-ink/20 hover:shadow-[0_6px_20px_-12px_rgba(23,20,15,0.4)]"
          >
            <span className="flex h-14 w-14 items-center justify-center rounded-2xl text-[30px]" style={{ background: look.tint }}>
              {look.emoji}
            </span>
            <span className="text-[13px] font-bold leading-tight">{a.label}</span>
            {!compact && <span className="text-[11px] text-muted tabular">{count(a.compare)} compared · {count(a.total)} total</span>}
          </Link>
        )
      })}
    </div>
  )
}

/** Horizontal bars: share of shared items where each store is the cheapest. */
export function StoreRanking({ stats, limit }: { stats: Record<StoreSlug, StoreStat>; limit?: number }) {
  const ranked = STORES
    .map(s => ({ s, st: stats[s.slug] }))
    .filter(r => r.st?.cheapest_share != null)
    .sort((a, b) => (b.st.cheapest_share ?? 0) - (a.st.cheapest_share ?? 0))
    .slice(0, limit)

  return (
    <ol className="space-y-3">
      {ranked.map(({ s, st }, i) => (
        <li key={s.slug}>
          <Link href={`/stores/${s.slug}`} className="group block">
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="flex items-center gap-2 font-bold">
                <span className="w-4 text-faint tabular">{i + 1}</span>
                <StoreLogo slug={s.slug} size={22} />
                <span className="group-hover:underline"><StoreTitle slug={s.slug} /></span>
              </span>
              <span className="text-muted tabular">
                {st.premium != null && st.premium > 0.05 ? `+${st.premium.toFixed(1)}% vs cheapest` : 'often cheapest'}
              </span>
            </div>
            <div className="mt-1.5 flex items-center gap-3">
              <div className="h-3 flex-1 overflow-hidden rounded-full bg-line-2">
                <div className="h-full rounded-full" style={{ width: `${st.cheapest_share}%`, background: s.color }} />
              </div>
              <span className="w-12 text-right font-display text-lg font-extrabold leading-none tabular">{pct(st.cheapest_share ?? 0)}</span>
            </div>
          </Link>
        </li>
      ))}
    </ol>
  )
}

export function StoreRankingCard({ stats }: { stats: Record<StoreSlug, StoreStat> }) {
  return (
    <div className="rounded-card border border-line bg-card p-5 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h2 className="font-display text-xl font-extrabold tracking-tight sm:text-2xl">Who&apos;s cheapest?</h2>
          <p className="mt-0.5 text-sm text-muted">How often each store has the lowest price on items sold at more than one store.</p>
        </div>
        <Link href="/stores" className="flex items-center gap-1 text-sm font-bold hover:text-angry">
          Full comparison <ArrowRightIcon size={16} />
        </Link>
      </div>
      <div className="mt-5">
        <StoreRanking stats={stats} />
      </div>
    </div>
  )
}

export async function HowItWorks() {
  const stores = await getShownStores()
  const steps = [
    { emoji: '⏰', title: 'Twice a day', body: `We read the price of every product listed by ${inWords(stores.length)} Cairo grocery stores.` },
    { emoji: '🔗', title: 'Matched by barcode', body: 'The same product at different stores is lined up, so you compare like with like.' },
    { emoji: '💸', title: 'You save', body: 'See where each item is cheapest, what just dropped, and which store wins your list.' },
  ]
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {steps.map(s => (
        <div key={s.title} className="rounded-card border border-line bg-card p-5">
          <div className="text-3xl">{s.emoji}</div>
          <h3 className="mt-2 font-display text-lg font-extrabold">{s.title}</h3>
          <p className="mt-1 text-sm text-muted">{s.body}</p>
        </div>
      ))}
    </div>
  )
}

/**
 * Every store we have current prices for, as an even grid of logo tiles: full rows on phones (3 or 4 per row), one row from tablet width up.
 * Equal columns keep the rows balanced however long the names are; a long name wraps under its own logo.
 */
export async function StoreLogoRow({ active, className = '' }: { active?: StoreSlug; className?: string }) {
  const stores = await getShownStores()
  return (
    <div className={`grid gap-1.5 sm:gap-2 ${COLS[stores.length] ?? 'grid-cols-4 sm:grid-cols-8'} ${className}`}>
      {stores.map(s => (
        <Link
          key={s.slug}
          href={`/stores/${s.slug}`}
          aria-current={active === s.slug ? 'page' : undefined}
          className={`flex min-w-0 flex-col items-center gap-1 rounded-xl px-1 pb-1.5 pt-2 text-center text-[11px] font-bold leading-tight transition ${
            active === s.slug ? 'bg-ink text-white' : 'bg-card text-ink ring-1 ring-line hover:ring-ink/30'
          }`}
        >
          <StoreLogo slug={s.slug} size={28} />
          <span className="max-w-full">
            <StoreTitle slug={s.slug} />
          </span>
        </Link>
      ))}
    </div>
  )
}

// Tailwind needs whole class names. Phones get rows with no lone tile left over; `sm` and up get one row.
const COLS: Record<number, string> = {
  5: 'grid-cols-5',
  6: 'grid-cols-3 sm:grid-cols-6',
  7: 'grid-cols-4 sm:grid-cols-7',
  8: 'grid-cols-4 sm:grid-cols-8',
  9: 'grid-cols-3 sm:grid-cols-9',
  10: 'grid-cols-5 sm:grid-cols-10',
}
