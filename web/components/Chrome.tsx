import Link from 'next/link'
import { Suspense } from 'react'
import { cookies } from 'next/headers'
import { AREA_COOKIE, getNeighbourhoods } from '@/lib/area'
import { getOverview, getShownStores } from '@/lib/catalog'
import { count, inWords } from '@/lib/format'
import { STORES } from '@/lib/stores'
import { AreaPicker } from './AreaPicker'
import { Logo } from './Logo'
import { Container } from './Layout'
import { TopNav } from './Nav'
import { SearchBox } from './SearchBox'
import { StoreTitle } from './StoreBadge'

export async function Header() {
  const [neighbourhoods, overview, jar] = await Promise.all([
    getNeighbourhoods().catch(() => []), getOverview().catch(() => null), cookies(),
  ])
  const current = jar.get(AREA_COOKIE)?.value ?? null
  const products = overview && Math.floor(overview.items / 1000) * 1000
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-paper/90 backdrop-blur">
      <Container className="flex h-16 items-center gap-4">
        <Link href="/" aria-label="The Angry Shopper home" className="shrink-0">
          <Logo />
        </Link>
        <div className="hidden flex-1 lg:mx-auto lg:block lg:max-w-xl">
          <Suspense>
            <SearchBox placeholder={products ? `Search ${count(products)} products…` : undefined} />
          </Suspense>
        </div>
        <div className="ml-auto flex items-center gap-3 lg:ml-0">
          {neighbourhoods.length > 0 && (
            <AreaPicker
              neighbourhoods={neighbourhoods.map(({ slug, name, name_ar, zone, lat, lon }) => ({ slug, name, name_ar, zone, lat, lon }))}
              current={current}
            />
          )}
          <TopNav />
        </div>
      </Container>
    </header>
  )
}

export async function Footer() {
  const stores = await getShownStores().catch(() => STORES)
  return (
    <footer className="mt-20 border-t border-line bg-card pb-24 md:pb-10">
      <Container className="grid gap-8 py-10 text-sm sm:grid-cols-3">
        <div>
          <Logo />
          <p className="mt-3 max-w-xs text-muted">
            Grocery prices from {inWords(stores.length)} Cairo stores, checked twice a day, so you stop overpaying.
          </p>
        </div>
        <div>
          <h3 className="font-bold">Browse</h3>
          <ul className="mt-2 space-y-1.5 text-muted">
            <li><Link href="/deals" className="hover:text-ink">Today&apos;s deals</Link></li>
            <li><Link href="/aisles" className="hover:text-ink">All aisles</Link></li>
            <li><Link href="/stores" className="hover:text-ink">Which store is cheapest?</Link></li>
            <li><Link href="/list" className="hover:text-ink">My shopping list</Link></li>
            <li><Link href="/about" className="hover:text-ink">How it works</Link></li>
          </ul>
        </div>
        <div>
          <h3 className="font-bold">Stores we check</h3>
          <ul className="mt-2 space-y-1.5 text-muted">
            {stores.map(s => (
              <li key={s.slug}><Link href={`/stores/${s.slug}`} className="hover:text-ink"><StoreTitle slug={s.slug} /></Link></li>
            ))}
          </ul>
        </div>
      </Container>
      <Container>
        <p className="border-t border-line pt-6 text-xs leading-relaxed text-faint">
          Prices are copied from each store&apos;s own website and may differ in branches or change during the day.
          The Angry Shopper isn&apos;t affiliated with any store. Always check the price before you pay.
        </p>
      </Container>
    </footer>
  )
}
