import Link from 'next/link'
import { ProductCard as ProductCardType, StorePrice } from '@/lib/queries'
import { VENDOR_COLOR, VENDOR_BG } from '@/lib/constants'
import { formatPrice, priceChange } from '@/lib/utils'
import { SafeImage } from './SafeImage'

// ── Sub-components ───────────────────────────────────────────────────────────

function StoreCell({
  vendorName,
  price,
  originalPrice,
  isCheapest,
}: {
  vendorName: string
  price: number
  originalPrice: number
  isCheapest: boolean
}) {
  const color = VENDOR_COLOR[vendorName] ?? '#6b7280'
  const bg    = VENDOR_BG[vendorName]   ?? '#f9fafb'
  const hasDiscount = originalPrice > price + 0.01

  return (
    <div
      className="rounded-xl px-2.5 py-2.5 text-center"
      style={{
        background: bg,
        outline: isCheapest ? `1.5px solid ${color}` : undefined,
      }}
    >
      <div
        className="text-[10px] font-bold uppercase tracking-wide truncate mb-1"
        style={{ color }}
      >
        {vendorName}
      </div>
      <div
        className={`font-bold leading-none ${isCheapest ? 'text-gray-900' : 'text-gray-400'}`}
        style={{ fontSize: isCheapest ? '15px' : '13px' }}
      >
        {formatPrice(price)}
      </div>
      {hasDiscount && (
        <div className="text-[10px] text-gray-400 line-through mt-0.5">
          {formatPrice(originalPrice)}
        </div>
      )}
    </div>
  )
}

function SingleStoreRow({ store }: { store: StorePrice }) {
  const color     = VENDOR_COLOR[store.vendor_name] ?? '#6b7280'
  const bg        = VENDOR_BG[store.vendor_name]   ?? '#f9fafb'
  const hasDiscount = store.original_price > store.price + 0.01

  return (
    <div className="flex items-center gap-2.5 rounded-xl px-3 py-2.5" style={{ background: bg }}>
      <span className="text-[11px] font-bold" style={{ color }}>
        {store.vendor_name}
      </span>
      <span className="font-bold text-gray-900 text-sm ml-auto">
        {formatPrice(store.price)}
      </span>
      {hasDiscount && (
        <span className="text-[11px] text-gray-400 line-through">
          {formatPrice(store.original_price)}
        </span>
      )}
    </div>
  )
}

// ── Main card ─────────────────────────────────────────────────────────────────

export function ProductCard({ card }: { card: ProductCardType }) {
  const cheapest     = card.stores[0]
  const mostExp      = card.stores[card.stores.length - 1]
  const saving       = card.stores.length > 1 ? +(mostExp.price - cheapest.price).toFixed(2) : 0
  const isMultiStore = card.stores.length > 1

  // Show price change for the cheapest store
  const change = priceChange(cheapest.price, cheapest.prev_price, cheapest.prev_scraped_at)

  return (
    <Link
      href={`/product/${encodeURIComponent(card.sku)}`}
      className="group block bg-white rounded-2xl border border-gray-100 hover:border-gray-200 hover:shadow-md transition-all duration-150 overflow-hidden"
    >
      {/* ── Header: image + title + change badge ─────────────────────────── */}
      <div className="flex gap-3 p-4 pb-3">
        {/* Image */}
        <div className="flex-shrink-0 w-16 h-16 rounded-xl bg-gray-50 border border-gray-100 overflow-hidden flex items-center justify-center">
          {card.image_url ? (
            <SafeImage
              src={card.image_url}
              alt={card.title}
              width={64}
              height={64}
              className="object-contain w-full h-full"
            />
          ) : (
            <span className="text-2xl">🛒</span>
          )}
        </div>

        {/* Title + change badge */}
        <div className="flex-1 min-w-0">
          <h3 className="text-sm font-semibold text-gray-800 leading-snug line-clamp-2 group-hover:text-gray-900">
            {card.title}
          </h3>
          {change && (
            <span
              className={`inline-flex items-center gap-0.5 text-[11px] font-semibold mt-1.5 px-1.5 py-0.5 rounded-full ${
                change.direction === 'up'
                  ? 'bg-red-50 text-red-600'
                  : 'bg-emerald-50 text-emerald-700'
              }`}
            >
              {change.direction === 'up' ? '↑' : '↓'} {change.deltaEgp.toFixed(0)} EGP · {change.date}
            </span>
          )}
        </div>
      </div>

      {/* ── Store prices ─────────────────────────────────────────────────── */}
      <div className="px-4 pb-4 space-y-2">
        {isMultiStore ? (
          <>
            {/* Side-by-side store comparison (up to 3) */}
            <div
              className="grid gap-2"
              style={{ gridTemplateColumns: `repeat(${Math.min(card.stores.length, 3)}, 1fr)` }}
            >
              {card.stores.slice(0, 3).map(s => (
                <StoreCell
                  key={s.vendor_name}
                  vendorName={s.vendor_name}
                  price={s.price}
                  originalPrice={s.original_price}
                  isCheapest={s.vendor_name === card.cheapest_vendor}
                />
              ))}
            </div>
            {/* Saving callout */}
            {saving > 0.5 && (
              <p className="text-xs font-semibold text-emerald-600 text-center">
                Save {formatPrice(saving)} at {cheapest.vendor_name}
              </p>
            )}
          </>
        ) : (
          <SingleStoreRow store={cheapest} />
        )}
      </div>
    </Link>
  )
}
