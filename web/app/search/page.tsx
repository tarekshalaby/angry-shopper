import type { Metadata } from 'next'
import Link from 'next/link'
import { Suspense } from 'react'
import { AisleGrid } from '@/components/Blocks'
import { pageSize, ShowMore, StoreChips, Toolbar, type Params } from '@/components/Filters'
import { Container, EmptyState, Grid } from '@/components/Layout'
import { SearchBox } from '@/components/SearchBox'
import { getOverview, listItems } from '@/lib/catalog'
import type { Sort } from '@/lib/item'
import { isStore } from '@/lib/stores'

export const dynamic = 'force-dynamic'

const SORTS: Sort[] = ['recommended', 'saving', 'discount', 'price', 'unit']
const POPULAR = ['Milk', 'Eggs', 'Rice', 'Sunflower oil', 'Sugar', 'Nescafe', 'Tuna', 'Cheese', 'Chicken', 'Pampers', 'Persil', 'Pasta']

type Props = { searchParams: Promise<Params> }

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const q = (await searchParams).q?.trim()
  return { title: q ? `“${q}” prices` : 'Search', robots: q ? { index: false } : undefined }
}

export default async function SearchPage({ searchParams }: Props) {
  const sp = await searchParams
  const q = sp.q?.trim() ?? ''
  const storeSlug = isStore(sp.store) ? sp.store : undefined
  const sort = (SORTS.includes(sp.sort as Sort) ? sp.sort : 'recommended') as Sort
  const compare = sp.compare === '1'
  const limit = pageSize(sp.n)

  // The header has its own search box from the lg breakpoint up.
  const header = (
    <div className="max-w-2xl lg:hidden">
      <Suspense>
        <SearchBox autoFocus={!q} placeholder="Search for a product or brand" />
      </Suspense>
    </div>
  )

  if (!q) {
    const { taxonomy } = await getOverview()
    return (
      <Container className="pt-6 sm:pt-10">
        <h1 className="mb-4 font-display text-3xl font-extrabold tracking-tight">Search</h1>
        {header}
        <h2 className="mt-8 text-sm font-bold text-muted">Popular</h2>
        <div className="mt-2 flex flex-wrap gap-2">
          {POPULAR.map(p => (
            <Link key={p} href={`/search?q=${encodeURIComponent(p)}`} className="rounded-full border border-line bg-card px-3.5 py-2 text-sm font-semibold hover:border-ink">
              {p}
            </Link>
          ))}
        </div>
        <h2 className="mb-3 mt-10 text-sm font-bold text-muted">Or browse an aisle</h2>
        <AisleGrid aisles={taxonomy} compact />
      </Container>
    )
  }

  const { items, total } = await listItems({ q, store: storeSlug, compare, sort, limit })
  const path = '/search'

  return (
    <Container className="pt-6 sm:pt-8">
      {header}
      <h1 className="mt-6 font-display text-2xl font-extrabold tracking-tight sm:text-3xl lg:mt-2">
        Results for <span className="text-angry">“{q}”</span>
      </h1>
      <div className="mt-4 space-y-3">
        <StoreChips path={path} params={sp} active={storeSlug} />
        <Toolbar path={path} params={sp} total={total} sort={sort} sorts={SORTS} compare={compare} />
      </div>
      <div className="mt-5">
        {items.length ? (
          <Grid items={items} focus={storeSlug} />
        ) : (
          <EmptyState emoji="🤷" title={`Nothing found for “${q}”`}>
            Try fewer words, a brand name, or check the spelling. Searching “nescafe” works better than “nescafe gold 200g jar”.
          </EmptyState>
        )}
        <ShowMore path={path} params={sp} shown={items.length} total={total} />
      </div>
    </Container>
  )
}
