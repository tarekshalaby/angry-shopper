import type { Metadata } from 'next'
import Link from 'next/link'
import { StoreRanking } from '@/components/Blocks'
import { Container } from '@/components/Layout'
import { StoreLogo, StoreTitle } from '@/components/StoreBadge'
import { aisleLook } from '@/lib/aisles'
import { getOverview, getShownStores, getStoreStats } from '@/lib/catalog'
import { count, lastRead, pct } from '@/lib/format'
import { STORES, type StoreSlug } from '@/lib/stores'

export const dynamic = 'force-dynamic'

export const metadata: Metadata = {
  title: 'Which Cairo supermarket is cheapest?',
  description: 'Hyper One vs Seoudi vs Spinneys vs Metro vs Gourmet: how often each store has the lowest price, aisle by aisle.',
}

/** Green when a store is close to the cheapest price, red when it charges a premium. */
function heat(premium: number): string {
  const t = Math.min(1, Math.max(0, premium / 15))
  const hue = 145 - 145 * t
  return `hsl(${hue} 65% ${92 - t * 10}%)`
}

export default async function StoresPage() {
  const [stats, overview, shown] = await Promise.all([getStoreStats(), getOverview(), getShownStores()])
  const hidden = STORES.filter(s => !shown.includes(s))
  const ranked = [...shown].sort((a, b) => (stats[b.slug]?.cheapest_share ?? 0) - (stats[a.slug]?.cheapest_share ?? 0))
  const aisles = overview.taxonomy.filter(a => ranked.some(s => stats[s.slug]?.aisles[a.slug]))

  return (
    <Container className="pt-6 sm:pt-10">
      <h1 className="font-display text-3xl font-extrabold tracking-tight sm:text-5xl">Which store is cheapest?</h1>
      <p className="mt-2 max-w-2xl text-sm text-muted sm:text-base">
        We line up {count(overview.compare)} identical products sold at more than one store and count who&apos;s cheapest.
        Updated every morning and evening.
      </p>
      {hidden.length > 0 && (
        <p className="mt-3 max-w-2xl rounded-2xl bg-card px-4 py-3 text-sm text-ink-2 ring-1 ring-line">
          <b>Not shown right now:</b>{' '}
          {hidden.map(s => `${s.name} (last read ${lastRead(overview.hidden?.[s.slug])})`).join(', ')}.
          We hide a store when we can&apos;t read its prices for three days, and bring it back once we can.
        </p>
      )}

      <section className="mt-6 rounded-card border border-line bg-card p-5 sm:p-6">
        <h2 className="font-display text-xl font-extrabold">Overall</h2>
        <p className="text-sm text-muted">Share of shared items where the store has the lowest price, and how much more it charges on average.</p>
        <div className="mt-5"><StoreRanking stats={stats} /></div>
      </section>

      <section className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {ranked.map(s => {
          const st = stats[s.slug]
          return (
            <Link key={s.slug} href={`/stores/${s.slug}`} className="group rounded-card border border-line bg-card p-4 transition hover:border-ink/25">
              <p className="flex items-center gap-2.5 font-display text-lg font-extrabold">
                <StoreLogo slug={s.slug} size={32} /> <span><StoreTitle slug={s.slug} /></span>
              </p>
              <p className="mt-2 text-xs text-muted">{s.blurb}</p>
              <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
                <div><dt className="text-muted">Products</dt><dd className="font-bold tabular">{count(st?.products ?? 0)}</dd></div>
                <div><dt className="text-muted">Shared</dt><dd className="font-bold tabular">{count(st?.shared ?? 0)}</dd></div>
              </dl>
              <p className="mt-3 text-xs font-bold group-hover:underline">See {s.name}&apos;s deals →</p>
            </Link>
          )
        })}
      </section>

      <section className="mt-10">
        <h2 className="font-display text-2xl font-extrabold tracking-tight">Head to head</h2>
        <p className="text-sm text-muted">Read across: how often the row store is cheaper than the column store, on items both sell. The rest are ties.</p>
        <div className="mt-4 overflow-x-auto rounded-card border border-line bg-card">
          <table className="w-full min-w-[560px] text-sm">
            <thead>
              <tr className="border-b border-line text-xs text-muted">
                <th className="sticky left-0 bg-card p-3 text-left font-semibold">Cheaper than →</th>
                {ranked.map(s => <StoreHead key={s.slug} slug={s.slug} />)}
              </tr>
            </thead>
            <tbody>
              {ranked.map(a => (
                <tr key={a.slug} className="border-b border-line-2 last:border-0">
                  <th className="sticky left-0 bg-card p-3 text-left font-bold">
                    <span className="flex items-center gap-2 whitespace-nowrap"><StoreLogo slug={a.slug} size={20} /><span><StoreTitle slug={a.slug} /></span></span>
                  </th>
                  {ranked.map(b => {
                    const v = stats[a.slug]?.versus[b.slug]
                    if (a.slug === b.slug) return <td key={b.slug} className="p-3 text-center text-faint">—</td>
                    if (!v) return <td key={b.slug} className="p-3 text-center text-faint">few shared</td>
                    const win = v.cheaper_share >= 50
                    return (
                      <td key={b.slug} className="p-2 text-center">
                        <span className={`inline-block min-w-14 rounded-lg px-2 py-1 font-bold tabular ${win ? 'bg-save-soft text-save' : 'bg-up-soft text-up'}`}>
                          {pct(v.cheaper_share)}
                        </span>
                        <span className="block text-[10px] text-faint tabular">{count(v.n)} items</span>
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="mt-10">
        <h2 className="font-display text-2xl font-extrabold tracking-tight">Aisle by aisle</h2>
        <p className="text-sm text-muted">Average premium over the cheapest store on shared items. Greener is cheaper.</p>
        <div className="mt-4 overflow-x-auto rounded-card border border-line bg-card">
          <table className="w-full min-w-[620px] text-sm">
            <thead>
              <tr className="border-b border-line text-xs text-muted">
                <th className="sticky left-0 bg-card p-3 text-left font-semibold">Aisle</th>
                {ranked.map(s => <StoreHead key={s.slug} slug={s.slug} />)}
              </tr>
            </thead>
            <tbody>
              {aisles.map(a => (
                <tr key={a.slug} className="border-b border-line-2 last:border-0">
                  <th className="sticky left-0 bg-card p-3 text-left font-semibold">
                    <Link href={`/aisles/${a.slug}`} className="hover:underline">{aisleLook(a.slug).emoji} {a.label}</Link>
                  </th>
                  {ranked.map(s => {
                    const cell = stats[s.slug as StoreSlug]?.aisles[a.slug]
                    return (
                      <td key={s.slug} className="p-1.5 text-center">
                        {cell ? (
                          <span className="block rounded-lg px-2 py-2 font-bold tabular" style={{ background: heat(cell.premium) }} title={`${cell.n} shared items, cheapest on ${pct(cell.cheapest_share)}`}>
                            {cell.premium < 0.5 ? 'cheapest' : `+${cell.premium.toFixed(1)}%`}
                          </span>
                        ) : <span className="text-faint">–</span>}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-faint">Only aisles with at least 20 shared items per store are shown.</p>
      </section>
    </Container>
  )
}

function StoreHead({ slug }: { slug: string }) {
  return (
    <th className="p-3 font-bold text-ink">
      <span className="flex flex-col items-center gap-1 whitespace-nowrap">
        <StoreLogo slug={slug} size={24} />
        <span><StoreTitle slug={slug} /></span>
      </span>
    </th>
  )
}
