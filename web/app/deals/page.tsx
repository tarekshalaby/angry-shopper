import type { Metadata } from 'next'
import Link from 'next/link'
import { Chip, ChipRow, pageSize, ShowMore, StoreChips, Toolbar, withParams, type Params } from '@/components/Filters'
import { Container, EmptyState, Grid } from '@/components/Layout'
import { defaultSort, getOverview, listItems } from '@/lib/catalog'
import type { Deal, Sort } from '@/lib/item'
import { isStore, store } from '@/lib/stores'

export const dynamic = 'force-dynamic'

const TYPES: { deal: Deal; label: string; title: string; blurb: string }[] = [
  {
    deal: 'gap', label: 'Cheaper elsewhere', title: 'Same item, cheaper elsewhere',
    blurb: 'Identical products (matched by barcode) where one store is clearly cheaper than the others.',
  },
  {
    deal: 'sale', label: 'On sale', title: 'Biggest discounts today',
    blurb: 'Store promotions right now. Suspicious “was” prices on weighed items are filtered out.',
  },
  {
    deal: 'drop', label: 'Price drops', title: 'Just got cheaper',
    blurb: 'Products whose price went down in the last 7 days, according to our twice-daily checks.',
  },
]

const SORTS: Record<Deal, Sort[]> = {
  gap: ['best', 'saving', 'price', 'unit'],
  sale: ['best', 'discount', 'price', 'unit'],
  drop: ['best', 'drop', 'price'],
}

type Props = { searchParams: Promise<Params> }

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const { type: wanted } = await searchParams
  const type = TYPES.find(t => t.deal === wanted) ?? TYPES[0]
  return { title: type.title, description: type.blurb }
}

export default async function DealsPage({ searchParams }: Props) {
  const params = await searchParams
  const type = TYPES.find(t => t.deal === params.type) ?? TYPES[0]
  const storeSlug = isStore(params.store) ? params.store : undefined
  const sort = (SORTS[type.deal].includes(params.sort as Sort) ? params.sort : defaultSort(type.deal)) as Sort
  const limit = pageSize(params.n)

  const [overview, { items, total }] = await Promise.all([
    getOverview(),
    listItems({ deal: type.deal, store: storeSlug, aisle: params.aisle, sort, limit }),
  ])
  const path = '/deals'

  return (
    <Container className="pt-6 sm:pt-10">
      <h1 className="font-display text-3xl font-extrabold tracking-tight sm:text-4xl">{type.title}</h1>
      <p className="mt-1 max-w-2xl text-sm text-muted sm:text-base">{type.blurb}</p>

      <div className="mt-5 inline-flex rounded-full bg-line-2 p-1">
        {TYPES.map(t => (
          <Link
            key={t.deal}
            href={withParams(path, { store: params.store }, { type: t.deal })}
            className={`rounded-full px-3.5 py-2 text-[13px] font-bold transition sm:px-4 ${
              t.deal === type.deal ? 'bg-card text-ink shadow-sm' : 'text-muted hover:text-ink'
            }`}
            aria-current={t.deal === type.deal ? 'page' : undefined}
          >
            {t.label}
          </Link>
        ))}
      </div>

      <div className="mt-5 space-y-3">
        <StoreChips path={path} params={params} active={storeSlug} />
        <ChipRow>
          <Chip href={withParams(path, params, { aisle: undefined, n: undefined })} active={!params.aisle}>All aisles</Chip>
          {overview.taxonomy.map(a => (
            <Chip key={a.slug} href={withParams(path, params, { aisle: a.slug, n: undefined })} active={params.aisle === a.slug}>
              {a.label}
            </Chip>
          ))}
        </ChipRow>
        <Toolbar path={path} params={params} total={total} sort={sort} sorts={SORTS[type.deal]} />
      </div>

      <div className="mt-5">
        {items.length ? (
          <Grid items={items} emphasis={type.deal} focus={storeSlug} />
        ) : type.deal === 'drop' ? (
          <EmptyState emoji="📉" title="No price drops yet">
            We started tracking prices recently. As stores change their prices, drops show up here within a day.
            Meanwhile, check what&apos;s <Link href="/deals?type=gap" className="font-semibold text-ink underline">cheaper elsewhere</Link>.
          </EmptyState>
        ) : (
          <EmptyState emoji="🔍" title="Nothing matches these filters">
            Try another aisle{storeSlug ? ` or a store other than ${store(storeSlug).label}` : ''}.
          </EmptyState>
        )}
        <ShowMore path={path} params={params} shown={items.length} total={total} />
      </div>
    </Container>
  )
}
