import type { Metadata } from 'next'
import Link from 'next/link'
import { notFound } from 'next/navigation'
import { Container, Shelf } from '@/components/Layout'
import { StoreLogo, StoreTitle } from '@/components/StoreBadge'
import { aisleLook } from '@/lib/aisles'
import { dealShelf, getOverview, getStoreStats } from '@/lib/catalog'
import { count, lastRead, pct } from '@/lib/format'
import { isStore, store } from '@/lib/stores'
import { StoreLogoRow } from '@/components/Blocks'

export const dynamic = 'force-dynamic'

type Props = { params: Promise<{ store: string }> }

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const slug = (await params).store
  if (!isStore(slug)) return {}
  const s = store(slug)
  return {
    title: `${s.label} prices & deals`,
    description: `Today's deals at ${s.label}, where it's the cheapest Cairo supermarket and where you'll pay more.`,
  }
}

export default async function StorePage({ params }: Props) {
  const slug = (await params).store
  if (!isStore(slug)) notFound()
  const s = store(slug)

  const [stats, overview, cheapest, sales, drops] = await Promise.all([
    getStoreStats(),
    getOverview(),
    dealShelf('gap', 14, slug),
    dealShelf('sale', 14, slug),
    dealShelf('drop', 14, slug),
  ])
  const hidden = !!overview.hidden && slug in overview.hidden
  const st = hidden ? undefined : stats[slug]
  const aisles = Object.entries(st?.aisles ?? {})
    .map(([a, v]) => ({ slug: a, label: overview.taxonomy.find(t => t.slug === a)?.label ?? a, ...v }))
    .sort((a, b) => a.premium - b.premium)
  const maxPremium = Math.max(10, ...aisles.map(a => a.premium))

  return (
    <>
      <section className="border-b border-line" style={{ background: `linear-gradient(180deg, ${s.tint}, transparent)` }}>
        <Container className="py-8 sm:py-12">
          <StoreLogoRow active={slug} className="max-w-3xl" />
          <h1 className="mt-5 flex items-center gap-3 font-display text-4xl font-extrabold tracking-tight sm:gap-4 sm:text-6xl">
            <StoreLogo slug={s.slug} size={56} className="sm:h-[72px]! sm:w-[72px]!" />
            <span><StoreTitle slug={s.slug} viaSize="text-[0.4em]" /></span>
          </h1>
          <p className="mt-2 max-w-xl text-sm text-ink-2 sm:text-base">{s.blurb}</p>
          {hidden && (
            <p className="mt-5 max-w-xl rounded-2xl bg-card px-4 py-3 text-sm text-ink-2 ring-1 ring-line">
              <b>We can&apos;t show {s.name}&apos;s prices right now.</b> We last read them {lastRead(overview.hidden?.[slug])},
              and we&apos;d rather show none than old ones. They&apos;ll be back as soon as we can read them again.
            </p>
          )}
          {st && (
            <dl className="mt-6 grid max-w-3xl grid-cols-2 gap-2 sm:grid-cols-4">
              {[
                { v: count(st.products), l: 'products listed' },
                { v: count(st.shared), l: 'also sold elsewhere' },
                { v: st.cheapest_share != null ? pct(st.cheapest_share) : '–', l: 'of those cheapest here' },
                { v: st.premium != null ? `+${st.premium.toFixed(1)}%` : '–', l: 'avg. vs the cheapest' },
              ].map(x => (
                <div key={x.l} className="rounded-2xl bg-card px-3 py-3 ring-1 ring-line">
                  <dd className="font-display text-2xl font-extrabold leading-none tabular">{x.v}</dd>
                  <dt className="mt-1 text-[11px] font-medium text-muted">{x.l}</dt>
                </div>
              ))}
            </dl>
          )}
          {s.apps ? (
            <p className="mt-5 text-sm font-semibold">
              Shop in the {s.name} app:{' '}
              <a href={s.apps.ios} target="_blank" rel="nofollow noopener noreferrer" className="underline">iPhone ↗</a>
              {' · '}
              <a href={s.apps.android} target="_blank" rel="nofollow noopener noreferrer" className="underline">Android ↗</a>
            </p>
          ) : (
            <a href={`https://${s.site}`} target="_blank" rel="nofollow noopener noreferrer" className="mt-5 inline-block text-sm font-semibold underline">
              Shop at {s.site} ↗
            </a>
          )}
        </Container>
      </section>

      <Container className="mt-8 space-y-10">
        <Shelf items={cheapest} focus={slug} emphasis="gap" title={`Cheapest at ${s.name}`} subtitle="Items that cost more at the other stores" href={`/deals?type=gap&store=${slug}`} />
        <Shelf items={sales} focus={slug} emphasis="sale" title={`On sale at ${s.name}`} href={`/deals?type=sale&store=${slug}`} />
        <Shelf items={drops} focus={slug} emphasis="drop" title="Just got cheaper" href={`/deals?type=drop&store=${slug}`} />

        {aisles.length > 0 && (
          <section className="rounded-card border border-line bg-card p-5 sm:p-6">
            <h2 className="font-display text-xl font-extrabold tracking-tight sm:text-2xl">Where {s.name} is cheap, and where it isn&apos;t</h2>
            <p className="text-sm text-muted">Average premium over the cheapest store, on items sold at more than one store.</p>
            <ul className="mt-5 space-y-2.5">
              {aisles.map(a => (
                <li key={a.slug}>
                  <Link href={`/aisles/${a.slug}?store=${slug}`} className="group grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-3 text-sm">
                    <span className="truncate font-semibold group-hover:underline">{aisleLook(a.slug).emoji} {a.label}</span>
                    <span className="h-2.5 overflow-hidden rounded-full bg-line-2">
                      <span
                        className="block h-full rounded-full"
                        style={{ width: `${Math.max(3, (a.premium / maxPremium) * 100)}%`, background: a.premium < 3 ? '#0b8a4c' : a.premium < 8 ? '#e0a400' : '#d92d20' }}
                      />
                    </span>
                    <span className="w-24 text-right text-xs tabular text-muted">
                      {a.premium < 0.5 ? 'cheapest' : `+${a.premium.toFixed(1)}%`} · {pct(a.cheapest_share)} best
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}
      </Container>
    </>
  )
}
