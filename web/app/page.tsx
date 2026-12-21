import { Suspense } from 'react'
import { AisleGrid, HowItWorks, StoreLogoRow, StoreRankingCard } from '@/components/Blocks'
import { HeroExample } from '@/components/HeroExample'
import { Container, Shelf } from '@/components/Layout'
import { SearchBox } from '@/components/SearchBox'
import { ArrowDownIcon, ClockIcon, TagIcon } from '@/components/icons'
import { dealShelf, getOverview, getShownStores, getStoreStats, listItems } from '@/lib/catalog'
import { checked, count, inWords } from '@/lib/format'

// Rendered per request: Cloudflare Workers has no ISR cache configured, and data changes daily.
export const dynamic = 'force-dynamic'

const STAPLE_AISLES = ['dairy-eggs', 'pantry', 'household']

export default async function Home() {
  const [overview, shown, stats, hero, drops, gaps, sales, ...staples] = await Promise.all([
    getOverview(),
    getShownStores(),
    getStoreStats(),
    listItems({ deal: 'gap', sort: 'best', limit: 60 }),
    dealShelf('drop', 12),
    dealShelf('gap', 12),
    dealShelf('sale', 12),
    ...STAPLE_AISLES.map(aisle => listItems({ aisle, deal: 'gap', limit: 12 })),
  ])
  // Showcase: a strong, everyday deal sold at 3+ stores.
  const heroPick = hero.items.find(i => i.n_stores >= 3 && !['beauty', 'household'].includes(i.aisle)) ?? hero.items[0]
  const aisleLabel = (slug: string) => overview.taxonomy.find(a => a.slug === slug)?.label ?? slug

  return (
    <>
      <section className="border-b border-line bg-[radial-gradient(ellipse_at_top_right,#ffe1d6_0%,transparent_55%)]">
        <Container className="grid grid-cols-1 items-center gap-10 py-5 sm:py-14 lg:grid-cols-[minmax(0,7fr)_minmax(0,4fr)]">
          <div className="min-w-0">
          <p className="inline-flex items-center gap-1.5 rounded-full bg-card px-3 py-1 text-xs font-semibold text-muted ring-1 ring-line">
            <ClockIcon size={14} /> Prices checked {checked(overview.checked_at)}
          </p>
          <h1 className="mt-3 max-w-3xl font-display text-[29px] font-extrabold leading-[1.03] tracking-tight sm:mt-4 sm:text-6xl">
            Stop overpaying for groceries in Cairo.
          </h1>
          <p className="mt-2 max-w-2xl text-[14px] text-ink-2 sm:mt-3 sm:text-lg">
            We compare <b className="tabular">{count(overview.offers)}</b> prices across {inWords(shown.length)} grocery stores twice
            a day and show you where each item is cheapest today.
          </p>
          <div className="mt-4 max-w-2xl sm:mt-6">
            <Suspense>
              <SearchBox size="lg" placeholder="Milk, rice, Nescafé, diapers…" />
            </Suspense>
          </div>
          <div className="mt-4 max-w-2xl sm:mt-5">
            <StoreLogoRow />
          </div>
          <dl className="mt-4 grid max-w-2xl grid-cols-3 gap-2 sm:mt-6">
            {[
              { n: overview.compare, label: 'items at 2+ stores' },
              { n: overview.on_sale, label: 'on sale today' },
              overview.drops > 0
                ? { n: overview.drops, label: 'price drops this week' }
                : { n: overview.items, label: 'products tracked' },
            ].map(s => (
              <div key={s.label} className="rounded-2xl bg-card/80 px-3 py-2.5 ring-1 ring-line">
                <dt className="sr-only">{s.label}</dt>
                <dd className="font-display text-xl font-extrabold leading-none tabular sm:text-3xl">{count(s.n)}</dd>
                <dd className="mt-1 text-[11px] font-medium leading-tight text-muted sm:text-xs">{s.label}</dd>
              </div>
            ))}
          </dl>
          </div>
          {heroPick && (
            <div className="hidden lg:block">
              <HeroExample item={heroPick} />
            </div>
          )}
        </Container>
      </section>

      <Container className="mt-8 space-y-10 sm:mt-10 sm:space-y-12">
        <Shelf
          items={drops}
          emphasis="drop"
          title="Just got cheaper"
          subtitle="Prices that dropped in the last 7 days"
          href="/deals?type=drop"
          icon={<ArrowDownIcon size={22} className="text-save" />}
        />
        <Shelf
          items={gaps}
          emphasis="gap"
          title="Same item, cheaper elsewhere"
          subtitle="Identical products with the biggest price gap between stores"
          href="/deals?type=gap"
        />
        <Shelf
          items={sales}
          emphasis="sale"
          title="Biggest discounts today"
          subtitle="Store promotions, biggest cut off the usual price first"
          href="/deals?type=sale"
          icon={<TagIcon size={20} className="text-angry" />}
        />

        <section>
          <div className="mb-3">
            <h2 className="font-display text-xl font-extrabold tracking-tight sm:text-2xl">Browse the aisles</h2>
            <p className="mt-0.5 text-sm text-muted">No searching needed: pick an aisle, then a shelf.</p>
          </div>
          <AisleGrid aisles={overview.taxonomy} compact />
        </section>

        <StoreRankingCard stats={stats} />

        {STAPLE_AISLES.map((aisle, i) => (
          <Shelf
            key={aisle}
            items={staples[i].items}
            emphasis="gap"
            title={`${aisleLabel(aisle)}: where to save`}
            subtitle="Everyday items with the biggest gap between stores"
            href={`/aisles/${aisle}?sort=saving&compare=1`}
          />
        ))}

        <section>
          <h2 className="mb-3 font-display text-xl font-extrabold tracking-tight sm:text-2xl">How it works</h2>
          <HowItWorks />
        </section>
      </Container>
    </>
  )
}
