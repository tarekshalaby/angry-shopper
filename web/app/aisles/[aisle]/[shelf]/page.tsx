import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import { AisleHeader } from '@/components/AisleHeader'
import { pageSize, ShowMore, StoreChips, Toolbar, type Params } from '@/components/Filters'
import { Container, EmptyState, Grid } from '@/components/Layout'
import { getAisle, listItems } from '@/lib/catalog'
import type { Sort } from '@/lib/item'
import { isStore } from '@/lib/stores'

export const dynamic = 'force-dynamic'

const SORTS: Sort[] = ['recommended', 'saving', 'discount', 'price', 'unit', 'az']

type Props = { params: Promise<{ aisle: string; shelf: string }>; searchParams: Promise<Params> }

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { aisle: a, shelf: s } = await params
  const shelf = (await getAisle(a))?.shelves.find(x => x.slug === s)
  if (!shelf) return {}
  return {
    title: `${shelf.label} prices`,
    description: `Compare ${shelf.label.toLowerCase()} prices across Hyper One, Seoudi, Spinneys, Metro and Gourmet.`,
  }
}

export default async function ShelfPage({ params, searchParams }: Props) {
  const [{ aisle: aisleSlug, shelf }, sp] = await Promise.all([params, searchParams])
  const aisle = await getAisle(aisleSlug)
  if (!aisle?.shelves.some(s => s.slug === shelf)) notFound()

  const storeSlug = isStore(sp.store) ? sp.store : undefined
  const sort = (SORTS.includes(sp.sort as Sort) ? sp.sort : 'recommended') as Sort
  const compare = sp.compare === '1'
  const limit = pageSize(sp.n)
  const path = `/aisles/${aisleSlug}/${shelf}`
  const { items, total } = await listItems({ aisle: aisleSlug, shelf, store: storeSlug, compare, sort, limit })

  return (
    <Container className="pt-6 sm:pt-8">
      <AisleHeader aisle={aisle} shelf={shelf} />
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
