import type { Metadata } from 'next'
import Link from 'next/link'
import { notFound, permanentRedirect } from 'next/navigation'
import { AddButton } from '@/components/AddButton'
import { Breadcrumbs, Container, Shelf } from '@/components/Layout'
import { PriceChart, type Series } from '@/components/PriceChart'
import { ProductImage } from '@/components/ProductImage'
import { ShareButtons } from '@/components/ShareButtons'
import { StoreLogo, StoreTitle } from '@/components/StoreBadge'
import { imageSrc } from '@/lib/images'
import { ArrowDownIcon, ArrowUpIcon, ExternalIcon } from '@/components/icons'
import { aisleLook } from '@/lib/aisles'
import { getAisle, getCheaperAlternatives, getHistory, getItem, getShelfNeighbours, getShownStores, localizeItem, type HistoryPoint } from '@/lib/catalog'
import { ago, egp, pct, price, shortDate, unitPrice } from '@/lib/format'
import { itemPath, type Item, type Offer } from '@/lib/item'
import { store } from '@/lib/stores'

export const dynamic = 'force-dynamic'

type Props = { params: Promise<{ num: string; slug?: string[] }> }

async function load(params: Props['params']) {
  const { num } = await params
  const n = Number(num)
  return Number.isInteger(n) && n > 0 ? getItem(n) : null
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const item = await load(params)
  if (!item) return {}
  const where = item.n_stores > 1
    ? `EGP ${price(item.best_price)} at ${store(item.best_vendor).label}, vs up to EGP ${price(item.max_price)} elsewhere.`
    : `EGP ${price(item.best_price)} at ${store(item.best_vendor).label}.`
  return {
    title: item.title,
    description: `${item.title}: ${where} Compare prices across Cairo supermarkets.`,
    alternates: { canonical: itemPath(item) },
    openGraph: { images: item.image_url ? [imageSrc(item.image_url)] : undefined },
  }
}

const cairoDay = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'Africa/Cairo' })

function analyse(item: Item, history: HistoryPoint[]) {
  const today = cairoDay(new Date().toISOString())
  const days = [...new Set([...history.map(h => cairoDay(h.at)), today])].sort()
  const byVendor = new Map<string, Map<string, number>>()
  for (const h of history) {
    const m = byVendor.get(h.vendor) ?? new Map()
    m.set(cairoDay(h.at), h.price)
    byVendor.set(h.vendor, m)
  }
  const series: Series[] = [...byVendor.entries()].map(([vendor, m]) => ({
    vendor,
    points: [...m.entries()].map(([day, p]) => ({ day, price: p })),
  }))

  // Best available price per day, carrying each store's last known price forward.
  const last: Record<string, number> = {}
  const daily = days.map(day => {
    for (const [vendor, m] of byVendor) if (m.has(day)) last[vendor] = m.get(day)!
    const prices = Object.values(last)
    return prices.length ? Math.min(...prices) : item.best_price
  })
  const sorted = [...daily].sort((a, b) => a - b)
  return {
    days,
    series,
    lowest: sorted[0] ?? item.best_price,
    highest: sorted[sorted.length - 1] ?? item.best_price,
    usual: sorted[Math.floor(sorted.length / 2)] ?? item.best_price,
    startedToday: days[0] === today,
    since: days[0],
    changed: series.some(s => s.points.length > 1),
  }
}

export default async function ProductPage({ params }: Props) {
  const { slug } = await params
  const found = await load(params)
  if (!found) notFound()
  if (slug?.[0] !== found.slug || String(found.num) !== (await params).num) permanentRedirect(itemPath(found))
  // Prices and the cheapest store for the shopper's neighbourhood, if they picked one.
  const { item, area, availableHere } = await localizeItem(found)

  const [shown, history, alternatives, neighbours, aisle] = await Promise.all([
    getShownStores(),
    getHistory(item),
    getCheaperAlternatives(item),
    getShelfNeighbours(item),
    getAisle(item.aisle),
  ])
  const shelf = aisle?.shelves.find(s => s.slug === item.shelf)
  const h = analyse(item, history)
  const live = item.offers.filter(o => o.in_stock).sort((a, b) => a.price - b.price)
  const out = item.offers.filter(o => !o.in_stock)
  const best = live[0]
  const tied = live.filter(o => o.price <= best.price + 0.001)
  const multi = live.length > 1
  const shareText = multi
    ? `${item.title}: EGP ${price(best.price)} at ${store(best.vendor).label} vs EGP ${price(item.max_price)} at ${store(live[live.length - 1].vendor).label}.`
    : `${item.title}: EGP ${price(best.price)} at ${store(best.vendor).label}.`

  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'Product',
    name: item.title,
    image: item.image_url ?? undefined,
    offers: {
      '@type': 'AggregateOffer',
      priceCurrency: 'EGP',
      lowPrice: item.best_price,
      highPrice: item.max_price,
      offerCount: live.length,
    },
  }

  return (
    <Container className="pt-5 sm:pt-8">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <Breadcrumbs
        trail={[
          { label: 'Aisles', href: '/aisles' },
          { label: aisle?.label ?? item.aisle, href: `/aisles/${item.aisle}` },
          { label: shelf?.label ?? item.shelf, href: `/aisles/${item.aisle}/${item.shelf}` },
        ]}
      />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-8">
        {/* ── Image + headline ─────────────────────────────────────────── */}
        <div className="lg:sticky lg:top-24 lg:self-start">
          <div className="relative h-56 overflow-hidden rounded-card border border-line bg-white p-4 sm:aspect-square sm:h-auto sm:p-10">
            <ProductImage src={item.image_url} alt={item.title} fallback={aisleLook(item.aisle).emoji} eager />
            {item.size_label && (
              <span className="absolute bottom-3 left-3 rounded-lg bg-ink px-2 py-1 text-xs font-bold uppercase tracking-wide text-white">
                {item.size_label}
              </span>
            )}
          </div>
        </div>

        <div className="min-w-0">
          <h1 className="font-display text-2xl font-extrabold leading-tight tracking-tight sm:text-4xl">{item.title}</h1>
          {area && !availableHere && (
            <p className="mt-2 rounded-xl bg-deal/40 px-3 py-2 text-sm font-semibold">
              None of the stores that deliver to {area.name} have this right now. These are prices elsewhere in Cairo.
            </p>
          )}

          <div className="mt-4 rounded-card border border-line bg-card p-4 sm:p-5">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wider text-muted">{multi ? 'Cheapest today' : 'Price today'}</p>
                <p className="mt-1 flex items-baseline gap-2">
                  <span className="text-base font-semibold text-muted">EGP</span>
                  <span className="font-display text-5xl font-extrabold leading-none tracking-tight tabular">{price(best.price)}</span>
                </p>
                <p className="mt-1.5 flex flex-wrap items-center gap-1.5 text-sm">
                  at
                  {tied.map((o, i) => (
                    <span key={o.vendor} className="flex items-center gap-1.5">
                      {i > 0 && <span className="text-muted">or</span>}
                      <StoreLogo slug={o.vendor} size={20} />
                      <span className="font-bold"><StoreTitle slug={o.vendor} /></span>
                    </span>
                  ))}
                  {best.unit_price && <span className="text-muted">· {unitPrice(best.unit_price, best.unit)}</span>}
                </p>
              </div>
              {multi && item.saving >= 0.5 && (
                <div className="rounded-2xl bg-deal px-4 py-2.5 text-ink">
                  <p className="font-display text-2xl font-extrabold leading-none tabular">Save {egp(item.saving)} EGP</p>
                  <p className="mt-1 text-xs font-semibold">{pct(item.saving_pct)} less than <StoreTitle slug={live[live.length - 1].vendor} /></p>
                </div>
              )}
            </div>
            <div className="mt-4 flex flex-wrap gap-2">
              <AddButton variant="wide" num={item.num} title={item.title} slug={item.slug} image={item.image_url} />
              <ShareButtons text={shareText} path={itemPath(item)} />
            </div>
          </div>

          {/* ── Where to buy ───────────────────────────────────────────── */}
          <section className="mt-6">
            <h2 className="font-display text-xl font-extrabold tracking-tight">Where to buy</h2>
            <p className="text-sm text-muted">
              {area && availableHere
                  ? multi ? `${live.length} stores deliver this to ${area.name}.` : `Only one store delivers this to ${area.name} right now.`
                  : multi ? `Sold at ${live.length} of the ${shown.length} stores we check.` : 'Only one of the stores we check sells this right now.'}
            </p>
            <ul className="mt-3 space-y-2">
              {live.map(o => <OfferRow key={o.vendor} offer={o} best={best} first={multi && o.price <= best.price + 0.001} />)}
              {out.map(o => <OfferRow key={o.vendor} offer={o} best={best} areaName={area?.name} />)}
            </ul>
            <p className="mt-2 text-xs text-faint">Prices from each store&apos;s website. Branch prices can differ.</p>
          </section>

          {/* ── Price history ──────────────────────────────────────────── */}
          <section className="mt-8">
            <h2 className="font-display text-xl font-extrabold tracking-tight">Price history</h2>
            {h.changed ? (
              <div className="mt-3 rounded-card border border-line bg-card p-4">
                <PriceRange lowest={h.lowest} usual={h.usual} highest={h.highest} today={best.price} />
                <div className="mt-5">
                  <PriceChart series={h.series} days={h.days} />
                </div>
              </div>
            ) : (
              <p className="mt-2 rounded-card border border-dashed border-line bg-card p-4 text-sm text-muted">
                {h.startedToday
                  ? 'We started tracking this price today.'
                  : `No price changes since we started tracking it on ${shortDate(`${h.since}T12:00:00Z`)}.`}{' '}
                We check twice a day, so any change will show up here.
              </p>
            )}
          </section>
        </div>
      </div>

      <div className="mt-12 space-y-10">
        <Shelf
          items={alternatives}
          title={`Cheaper per ${item.unit === 'pc' ? 'piece' : item.unit}`}
          subtitle={`Other ${(shelf?.label ?? 'products').toLowerCase()} that cost less per ${item.unit === 'pc' ? 'piece' : item.unit} than ${unitPrice(item.unit_price, item.unit)}`}
          href={`/aisles/${item.aisle}/${item.shelf}?sort=unit`}
        />
        <Shelf
          items={neighbours}
          emphasis="gap"
          title={`More savings in ${shelf?.label ?? 'this shelf'}`}
          href={`/aisles/${item.aisle}/${item.shelf}?sort=saving&compare=1`}
        />
      </div>
    </Container>
  )
}

function OfferRow({ offer: o, best, first = false, areaName }: { offer: Offer; best: Offer; first?: boolean; areaName?: string }) {
  const s = store(o.vendor)
  const diff = o.price - best.price
  const onSale = o.original_price > o.price + 0.01
  const changed = o.prev_price != null && o.changed_at && Math.abs(o.prev_price - o.price) > 0.01
  return (
    <li
      className={`flex items-center gap-3 rounded-2xl border bg-card p-3 sm:p-4 ${
        first ? 'border-save ring-1 ring-save' : 'border-line'
      } ${o.in_stock ? '' : 'opacity-50'}`}
    >
      <StoreLogo slug={s.slug} size={40} />
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-x-2 text-sm font-bold">
          <Link href={`/stores/${s.slug}`} className="hover:underline"><StoreTitle slug={s.slug} /></Link>
          {first && <span className="rounded-full bg-save px-2 py-0.5 text-[10px] font-extrabold uppercase tracking-wide text-white">Cheapest</span>}
          {!o.in_stock && (
            <span className="text-xs font-semibold text-muted">
              {o.not_here ? `Not at the branch that delivers to ${areaName ?? 'you'}` : 'Out of stock'}
            </span>
          )}
        </p>
        <p className="truncate text-xs text-muted" title={o.title}>{o.title}</p>
        {changed && (
          <p className={`mt-0.5 flex items-center gap-1 text-xs font-semibold ${o.price < o.prev_price! ? 'text-save' : 'text-up'}`}>
            {o.price < o.prev_price! ? <ArrowDownIcon size={13} /> : <ArrowUpIcon size={13} />}
            {egp(Math.abs(o.price - o.prev_price!))} EGP {ago(o.changed_at!)}
          </p>
        )}
      </div>
      <div className="text-right">
        <p className="flex items-baseline justify-end gap-1.5">
          {onSale && <s className="text-xs text-faint tabular">{price(o.original_price)}</s>}
          <span className="font-display text-xl font-extrabold tabular">{price(o.price)}</span>
        </p>
        <p className="text-[11px] tabular">
          {o.in_stock && diff > 0.01
            ? <span className="font-semibold text-up">+{egp(diff)} EGP</span>
            : o.unit_price ? <span className="text-muted">{unitPrice(o.unit_price, o.unit)}</span> : null}
        </p>
      </div>
      {o.url && (
        <a
          href={o.url}
          target="_blank"
          rel="nofollow noopener noreferrer"
          aria-label={`Open at ${s.label}`}
          className="hidden h-10 shrink-0 items-center gap-1.5 rounded-full border border-line px-3 text-xs font-bold text-ink-2 hover:border-ink sm:inline-flex"
        >
          Shop <ExternalIcon size={14} />
        </a>
      )}
      {o.url && (
        <a href={o.url} target="_blank" rel="nofollow noopener noreferrer" aria-label={`Open at ${s.label}`}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-line text-ink-2 sm:hidden">
          <ExternalIcon size={16} />
        </a>
      )}
    </li>
  )
}

function PriceRange({ lowest, usual, highest, today }: { lowest: number; usual: number; highest: number; today: number }) {
  const span = highest - lowest || 1
  const at = (v: number) => `${Math.min(100, Math.max(0, ((v - lowest) / span) * 100))}%`
  const verdict = today <= lowest + 0.01 ? 'Lowest price we’ve seen' : today < usual ? 'Below its usual price' : today > usual ? 'Above its usual price' : 'About its usual price'
  return (
    <div>
      <p className="text-sm font-bold">{verdict}</p>
      <div className="relative mt-3 h-2.5 rounded-full bg-[linear-gradient(90deg,#0b8a4c,#ffd84a_55%,#d92d20)]">
        <span className="absolute -top-1.5 h-5.5 w-1.5 -translate-x-1/2 rounded-full bg-ink ring-2 ring-white" style={{ left: at(today) }} />
      </div>
      <div className="mt-2 flex justify-between text-[11px] text-muted tabular">
        <span>Lowest<br /><b className="text-ink">EGP {price(lowest)}</b></span>
        <span className="text-center">Usual<br /><b className="text-ink">EGP {price(usual)}</b></span>
        <span className="text-right">Highest<br /><b className="text-ink">EGP {price(highest)}</b></span>
      </div>
    </div>
  )
}
