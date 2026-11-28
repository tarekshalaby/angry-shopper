import { notFound } from 'next/navigation'
import { getProductDetail } from '@/lib/queries'
import { PriceHistoryChart } from '@/components/PriceHistoryChart'
import { SafeImage } from '@/components/SafeImage'
import { formatPrice, priceChange } from '@/lib/utils'
import { VENDOR_COLOR, VENDOR_BG } from '@/lib/constants'

export const revalidate = 900

function StoreLink({ url }: { url: string | null }) {
  if (!url) return null
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="shrink-0 text-xs font-medium text-gray-500 hover:text-gray-900 underline underline-offset-2"
    >
      View ↗
    </a>
  )
}

export default async function ProductPage({
  params,
}: {
  params: Promise<{ id: string }>
}) {
  const { id } = await params
  const { card, history } = await getProductDetail(id)

  if (!card) notFound()

  const cheapest    = card.stores[0]
  const mostExp     = card.stores[card.stores.length - 1]
  const saving      = card.stores.length > 1 ? +(mostExp.price - cheapest.price).toFixed(2) : 0
  const change      = priceChange(cheapest.price, cheapest.prev_price, cheapest.prev_scraped_at)
  const cheapColor  = VENDOR_COLOR[cheapest.vendor_name] ?? '#6b7280'

  return (
    <div className="max-w-2xl mx-auto space-y-4">

      {/* ── Product header ──────────────────────────────────────────────── */}
      <div className="bg-white rounded-2xl border border-gray-100 p-6">
        <div className="flex gap-5 items-start">
          {/* Image — bigger on detail page */}
          <div className="flex-shrink-0 w-28 h-28 rounded-2xl bg-gray-50 border border-gray-100 overflow-hidden flex items-center justify-center">
            {card.image_url ? (
              <SafeImage
                src={card.image_url}
                alt={card.title}
                width={112}
                height={112}
                className="object-contain w-full h-full"
              />
            ) : (
              <span className="text-4xl">🛒</span>
            )}
          </div>

          {/* Info */}
          <div className="flex-1 min-w-0">
            <h1 className="text-lg font-bold text-gray-900 leading-snug mb-3">
              {card.title}
            </h1>

            {/* Best price */}
            <div className="flex items-baseline gap-2 flex-wrap">
              <span className="text-3xl font-bold text-gray-900">
                {formatPrice(cheapest.price)}
              </span>
              {change && (
                <span
                  className={`text-sm font-semibold px-2 py-0.5 rounded-full ${
                    change.direction === 'up'
                      ? 'bg-red-50 text-red-600'
                      : 'bg-emerald-50 text-emerald-700'
                  }`}
                >
                  {change.direction === 'up' ? '↑' : '↓'} {change.deltaEgp.toFixed(0)} EGP
                </span>
              )}
            </div>

            {/* Store + saving line */}
            <p className="text-sm text-gray-500 mt-1">
              Best price at{' '}
              <span className="font-semibold" style={{ color: cheapColor }}>
                {cheapest.vendor_name}
              </span>
              {saving > 0.5 && (
                <span className="text-emerald-600 font-semibold ml-2">
                  · Save {formatPrice(saving)}
                </span>
              )}
            </p>
          </div>
        </div>
      </div>

      {/* ── Store comparison (only if more than one store) ──────────────── */}
      {card.stores.length > 1 && (
        <div className="bg-white rounded-2xl border border-gray-100 p-6">
          <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400 mb-4">
            Compare stores
          </h2>
          <div className="space-y-2">
            {card.stores.map((s, i) => {
              const color  = VENDOR_COLOR[s.vendor_name] ?? '#6b7280'
              const bg     = VENDOR_BG[s.vendor_name]   ?? '#f9fafb'
              const isBest = i === 0
              const storeChange = priceChange(s.price, s.prev_price, s.prev_scraped_at)
              const hasDiscount = s.original_price > s.price + 0.01

              return (
                <div
                  key={s.vendor_name}
                  className="flex items-center gap-3 rounded-xl px-4 py-3"
                  style={{
                    background: bg,
                    outline: isBest ? `1.5px solid ${color}` : undefined,
                  }}
                >
                  {/* Store name */}
                  <div className="w-28 shrink-0">
                    <span className="text-sm font-bold" style={{ color }}>
                      {s.vendor_name}
                    </span>
                    {isBest && (
                      <span
                        className="block text-[10px] font-bold uppercase mt-0.5"
                        style={{ color }}
                      >
                        Best price
                      </span>
                    )}
                  </div>

                  {/* Price */}
                  <div className="flex-1">
                    <span
                      className={`font-bold ${isBest ? 'text-gray-900 text-lg' : 'text-gray-600'}`}
                    >
                      {formatPrice(s.price)}
                    </span>
                    {hasDiscount && (
                      <span className="text-xs text-gray-400 line-through ml-2">
                        {formatPrice(s.original_price)}
                      </span>
                    )}
                  </div>

                  {/* Price change */}
                  <div className="text-right shrink-0">
                    {storeChange && (
                      <span
                        className={`text-xs font-semibold ${
                          storeChange.direction === 'up' ? 'text-red-500' : 'text-emerald-600'
                        }`}
                      >
                        {storeChange.direction === 'up' ? '↑' : '↓'}{' '}
                        {storeChange.deltaEgp.toFixed(0)} EGP
                        <span className="text-gray-400 font-normal block text-[11px]">
                          {storeChange.date}
                        </span>
                      </span>
                    )}
                  </div>

                  <StoreLink url={s.url} />
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* ── Single-store info (when only at one store) ───────────────────── */}
      {card.stores.length === 1 && (
        <div className="bg-white rounded-2xl border border-gray-100 p-6">
          <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400 mb-4">
            Store &amp; price
          </h2>
          {(() => {
            const s       = card.stores[0]
            const color   = VENDOR_COLOR[s.vendor_name] ?? '#6b7280'
            const bg      = VENDOR_BG[s.vendor_name]   ?? '#f9fafb'
            const storeChange = priceChange(s.price, s.prev_price, s.prev_scraped_at)
            const hasDiscount = s.original_price > s.price + 0.01

            return (
              <div
                className="flex items-center gap-4 rounded-xl px-4 py-3"
                style={{ background: bg }}
              >
                <span className="text-sm font-bold" style={{ color }}>{s.vendor_name}</span>
                <span className="font-bold text-gray-900 text-lg ml-auto">
                  {formatPrice(s.price)}
                </span>
                {hasDiscount && (
                  <span className="text-sm text-gray-400 line-through">
                    {formatPrice(s.original_price)}
                  </span>
                )}
                {storeChange && (
                  <span
                    className={`text-sm font-semibold ${
                      storeChange.direction === 'up' ? 'text-red-500' : 'text-emerald-600'
                    }`}
                  >
                    {storeChange.direction === 'up' ? '↑' : '↓'} {storeChange.deltaEgp.toFixed(0)} EGP
                  </span>
                )}
                <StoreLink url={s.url} />
              </div>
            )
          })()}
        </div>
      )}

      {/* ── Price history ────────────────────────────────────────────────── */}
      <div className="bg-white rounded-2xl border border-gray-100 p-6">
        <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400 mb-4">
          Price history · last 90 days
        </h2>
        <PriceHistoryChart history={history} />
      </div>

    </div>
  )
}
