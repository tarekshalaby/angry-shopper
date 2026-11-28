import { VENDOR_COLOR, VENDOR_BG } from '@/lib/constants'
import { formatPrice } from '@/lib/utils'

export function PriceChip({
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
      className="flex flex-col items-start rounded-xl px-3 py-2 text-sm"
      style={{ background: bg, borderLeft: `3px solid ${color}` }}
    >
      <span className="text-[11px] font-semibold mb-0.5" style={{ color }}>
        {vendorName}
      </span>
      <div className="flex items-baseline gap-1.5">
        <span className={`font-bold text-base ${isCheapest ? 'text-gray-900' : 'text-gray-700'}`}>
          {formatPrice(price)}
        </span>
        {hasDiscount && (
          <span className="text-[11px] text-gray-400 line-through">
            {formatPrice(originalPrice)}
          </span>
        )}
      </div>
      {isCheapest && (
        <span className="text-[10px] font-bold mt-0.5" style={{ color }}>
          CHEAPEST
        </span>
      )}
    </div>
  )
}
