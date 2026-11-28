import Link from 'next/link'
import { aisleLook } from '@/lib/aisles'
import { egp, price } from '@/lib/format'
import { itemPath, liveOffers, type Item } from '@/lib/item'
import { store } from '@/lib/stores'
import { ProductImage } from './ProductImage'

/** A real product priced at several stores; bars show how much more each store charges. */
export function HeroExample({ item }: { item: Item }) {
  const offers = liveOffers(item)
  const min = offers[0].price
  const maxExtra = offers[offers.length - 1].price - min || 1
  return (
    <Link
      href={itemPath(item)}
      className="block rotate-1 rounded-[1.5rem] border border-line bg-card p-5 shadow-[0_20px_60px_-30px_rgba(23,20,15,0.45)] transition hover:rotate-0"
    >
      <p className="text-[11px] font-bold uppercase tracking-[0.18em] text-angry">Same product, today</p>
      <div className="mt-3 flex items-center gap-4">
        <div className="h-20 w-20 shrink-0 rounded-2xl bg-white p-1.5 ring-1 ring-line-2">
          <ProductImage src={item.image_url} alt={item.title} fallback={aisleLook(item.aisle).emoji} eager />
        </div>
        <p className="font-display text-xl font-extrabold leading-tight">{item.title}</p>
      </div>
      <ul className="mt-5 space-y-2">
        {offers.map(o => {
          const extra = o.price - min
          const best = extra < 0.005
          return (
            <li key={o.vendor} className="grid grid-cols-[5.5rem_1fr_4.5rem] items-center gap-3 text-sm">
              <span className="truncate font-bold" style={{ color: store(o.vendor).color }}>{store(o.vendor).name}</span>
              {best ? (
                <span className="justify-self-start rounded-full bg-save px-2.5 py-0.5 text-[11px] font-extrabold uppercase tracking-wide text-white">Cheapest</span>
              ) : (
                <span className="flex items-center gap-2">
                  <span className="h-2.5 rounded-full bg-up/80" style={{ width: `${Math.max(6, (extra / maxExtra) * 100)}%` }} />
                  <span className="shrink-0 text-xs font-bold text-up tabular">+{egp(extra)}</span>
                </span>
              )}
              <span className={`text-right font-display text-base font-extrabold tabular ${best ? 'text-save' : ''}`}>{price(o.price)}</span>
            </li>
          )
        })}
      </ul>
      <p className="mt-4 rounded-xl bg-deal px-3 py-2 text-center text-sm font-extrabold">
        Pay {egp(maxExtra)} EGP less by picking the right store
      </p>
    </Link>
  )
}
