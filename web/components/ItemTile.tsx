import Link from 'next/link'
import { aisleLook } from '@/lib/aisles'
import { egp, pct, price, unitPrice } from '@/lib/format'
import { itemPath, liveOffers, offerAt, type Deal, type Item, type Offer } from '@/lib/item'
import { store, type StoreSlug } from '@/lib/stores'
import { AddButton } from './AddButton'
import { ProductImage } from './ProductImage'
import { StoreLogo, StoreName, StoreTitle } from './StoreBadge'

type Ribbon = { label: string; tone: 'drop' | 'sale' | 'gap' }

function ribbon(item: Item, emphasis?: Deal, focus?: Offer): Ribbon | null {
  // When browsing one store, only describe that store's own deal.
  const mine = (vendor: string | null) => !focus || vendor === focus.vendor
  const drop: Ribbon | null =
    item.drop_pct > 0 && mine(item.drop_vendor) ? { label: `↓ ${pct(item.drop_pct)} this week`, tone: 'drop' } : null
  const sale: Ribbon | null =
    item.sale_pct >= 10 && mine(item.sale_vendor) ? { label: `−${pct(item.sale_pct)}`, tone: 'sale' } : null
  const gap: Ribbon | null =
    item.n_stores > 1 && item.saving >= 2 && mine(item.best_vendor) ? { label: `Save ${egp(item.saving)} EGP`, tone: 'gap' } : null
  const order = emphasis === 'sale' ? [sale, drop, gap] : emphasis === 'gap' ? [gap, drop, sale] : [drop, gap, sale]
  return order.find(Boolean) ?? null
}

const RIBBON_STYLE = {
  drop: 'bg-save text-white',
  sale: 'bg-angry text-white',
  gap: 'bg-deal text-ink',
} as const

export function ItemTile({ item, focus, emphasis }: { item: Item; focus?: StoreSlug; emphasis?: Deal }) {
  const offers = liveOffers(item)
  const focused = offerAt(item, focus)
  const shown = focused ?? offers[0]
  const others = offers.filter(o => o.vendor !== shown.vendor)
  const r = ribbon(item, emphasis, focused)
  const onSale = shown.original_price > shown.price + 0.01
  const cheaperElsewhere = focused && focused.vendor !== item.best_vendor ? focused.price - item.best_price : 0
  const unit = unitPrice(shown.unit_price, shown.unit)

  return (
    <article className="group relative flex h-full flex-col overflow-hidden rounded-card border border-line bg-card transition hover:border-ink/15 hover:shadow-[0_6px_24px_-12px_rgba(23,20,15,0.35)]">
      <Link href={itemPath(item)} className="flex h-full flex-col">
        <div className="relative aspect-square bg-white p-3">
          <ProductImage src={item.image_url} alt={item.title} fallback={aisleLook(item.aisle).emoji} />
          {r && (
            <span className={`absolute left-2 top-2 rounded-lg px-2 py-1 text-[11px] font-extrabold leading-none tracking-tight ${RIBBON_STYLE[r.tone]}`}>
              {r.label}
            </span>
          )}
          {item.size_label && (
            <span className="absolute bottom-2 left-2 rounded-md bg-ink/85 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-white">
              {item.size_label}
            </span>
          )}
        </div>

        <div className="flex flex-1 flex-col gap-1.5 border-t border-line-2 px-3 pb-3 pt-2.5">
          <h3 className="line-clamp-2 min-h-[2.4em] text-[13px] font-medium leading-[1.2] text-ink-2 group-hover:text-ink">
            {item.title}
          </h3>

          <div className="mt-auto">
            <div className="flex items-baseline gap-1.5">
              <span className="text-[11px] font-semibold text-muted">EGP</span>
              <span className="font-display text-[22px] font-extrabold leading-none tracking-tight tabular">
                {price(shown.price)}
              </span>
              {onSale && (
                <s className="text-[11px] text-faint tabular">{price(shown.original_price)}</s>
              )}
            </div>
            <p className="mt-1 flex items-center gap-1 text-[12px] text-muted">
              <span className="shrink-0">{item.n_stores > 1 && !focused ? 'Best at' : 'At'}</span>
              <StoreName slug={shown.vendor} size={16} />
            </p>
            {unit && <p className="text-[11px] text-faint tabular">{unit}</p>}
            {cheaperElsewhere > 0.5 && (
              <p className="mt-1 text-[11px] font-semibold text-save">
                {egp(cheaperElsewhere)} EGP less at <StoreTitle slug={item.best_vendor} />
              </p>
            )}
          </div>

          {others.length > 0 && (
            <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-t border-dashed border-line pt-1.5">
              {others.slice(0, 4).map(o => (
                <span key={o.vendor} className="flex items-center gap-1 text-[11px] text-muted tabular" title={`${store(o.vendor).label}: EGP ${price(o.price)}`}>
                  <StoreLogo slug={o.vendor} size={14} />
                  {price(o.price)}
                </span>
              ))}
            </div>
          )}
        </div>
      </Link>

      <div className="absolute right-2 top-2">
        <AddButton num={item.num} title={item.title} slug={item.slug} image={item.image_url} />
      </div>
    </article>
  )
}
