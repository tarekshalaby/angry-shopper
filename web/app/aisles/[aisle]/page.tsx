import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import { AisleHeader } from '@/components/AisleHeader'
import { pageSize, ShowMore, StoreChips, Toolbar, type Params } from '@/components/Filters'
import { Container, EmptyState, Grid, Shelf } from '@/components/Layout'
import { getAisle, listItems } from '@/lib/catalog'
import type { Sort } from '@/lib/item'
import { isStore } from '@/lib/stores'

export const dynamic = 'force-dynamic'

const SORTS: Sort[] = ['recommended', 'saving', 'discount', 'price', 'unit', 'az']

type Props = { params: Promise<{ aisle: string }>; searchParams: Promise<Params> }

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const aisle = await getAisle((await params).aisle)
  if (!aisle) return {}
  return {
    title: `${aisle.label} prices`,
    description: `Compare ${aisle.label.toLowerCase()} prices at Hyper One, Seoudi, Spinneys, Metro and Gourmet. ${aisle.compare} products sold at more than one store.`,
  }
}

export default async function AislePage({ params, searchParams }: Props) {
  const [{ aisle: slug }, sp] = await Promise.all([params, searchParams])
  const aisle = await getAisle(slug)
  if (!aisle) notFound()

  const storeSlug = isStore(sp.store) ? sp.store : undefined
  const filtered = storeSlug || sp.sort || sp.compare || sp.n
  const path = `/aisles/${slug}`

  // Default view: one scrolling shelf per shelf. Any filter switches to a single grid.
  if (!filtered) {
    const shelves = await Promise.all(
      aisle.shelves.map(s => listItems({ aisle: slug, shelf: s.slug, limit: 14 })),
    )
    const best = await listItems({ aisle: slug, deal: 'gap', limit: 14 })
    return (
      <Container className="pt-6 sm:pt-8">
        <AisleHeader aisle={aisle} />
        <div className="mt-5">
          <StoreChips path={path} params={sp} />
        </div>
        <div className="mt-8 space-y-10">
          <Shelf items={best.items} emphasis="gap" title="Best savings in this aisle" subtitle="Same product, cheaper at another store" href={`${path}?sort=saving&compare=1`} />
          {aisle.shelves.map((s, i) => (
            <Shelf
              key={s.slug}
              items={shelves[i].items}
              title={s.label}
              subtitle={`${shelves[i].total.toLocaleString('en-US')} products`}
              href={`${path}/${s.slug}`}
            />
          ))}
        </div>
      </Container>
    )
  }

  const sort = (SORTS.includes(sp.sort as Sort) ? sp.sort : 'recommended') as Sort
  const compare = sp.compare === '1'
  const limit = pageSize(sp.n)
  const { items, total } = await listItems({ aisle: slug, store: storeSlug, compare, sort, limit })

  return (
    <Container className="pt-6 sm:pt-8">
      <AisleHeader aisle={aisle} />
      <div className="mt-5 space-y-3">
        <StoreChips path={path} params={sp} active={storeSlug} />
        <Toolbar path={path} params={sp} total={total} sort={sort} sorts={SORTS} compare={compare} />
      </div>
      <div className="mt-5">
        {items.length ? <Grid items={items} focus={storeSlug} /> : <EmptyState emoji="🔍" title="Nothing matches these filters" />}
        <ShowMore path={path} params={sp} shown={items.length} total={total} />
      </div>
    </Container>
  )
}
