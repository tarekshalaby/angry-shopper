import { Suspense } from 'react'
import Link from 'next/link'
import { SearchBar } from '@/components/SearchBar'
import { ProductCard } from '@/components/ProductCard'
import { getBestDeals, getBestComparisons } from '@/lib/queries'
import { CATEGORIES } from '@/lib/constants'

export const revalidate = 1800

export default async function HomePage() {
  const [comparisons, deals] = await Promise.all([
    getBestComparisons(6),
    getBestDeals(6),
  ])

  return (
    <div className="space-y-10">
      {/* ── Hero ──────────────────────────────────────────────────────────── */}
      <div className="text-center space-y-4 pt-4">
        <h1 className="text-3xl font-bold text-gray-900 tracking-tight">
          Find the cheapest price in Cairo
        </h1>
        <p className="text-gray-400 text-sm">
          Comparing{' '}
          <span className="font-semibold text-[#F26722]">Talabat Mart</span>
          {', '}
          <span className="font-semibold text-[#1e3a8a]">Metro</span>
          {', '}
          <span className="font-semibold text-[#E8002D]">Spinneys</span>
          {', '}
          <span className="font-semibold text-[#1d7a4e]">Gourmet</span>
          {' & '}
          <span className="font-semibold text-[#5BBD2A]">Kheir Zaman</span>
        </p>
        <div className="max-w-xl mx-auto">
          <Suspense>
            <SearchBar placeholder='Try "milk", "yogurt", "pasta"…' autoFocus />
          </Suspense>
        </div>
      </div>

      {/* ── Best comparisons ──────────────────────────────────────────────── */}
      {comparisons.length > 0 && (
        <div>
          <div className="mb-4">
            <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400">
              Best savings across stores
            </h2>
            <p className="text-xs text-gray-400 mt-0.5">
              Same product — biggest price gap between stores
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {comparisons.map(card => (
              <ProductCard key={card.id} card={card} />
            ))}
          </div>
        </div>
      )}

      {/* ── Category grid ─────────────────────────────────────────────────── */}
      <div>
        <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400 mb-4">
          Browse by category
        </h2>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          {CATEGORIES.map(cat => (
            <Link
              key={cat.slug}
              href={`/category/${encodeURIComponent(cat.slug)}`}
              className="flex flex-col items-center gap-2 bg-white rounded-2xl border border-gray-100 p-4 hover:border-gray-200 hover:shadow-sm transition-all text-center"
            >
              <span className="text-2xl">{cat.emoji}</span>
              <span className="text-xs font-medium text-gray-700">{cat.label}</span>
            </Link>
          ))}
        </div>
      </div>

      {/* ── Best deals ────────────────────────────────────────────────────── */}
      {deals.length > 0 && (
        <div>
          <div className="mb-4">
            <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400">
              Best deals today
            </h2>
            <p className="text-xs text-gray-400 mt-0.5">
              Biggest discounts right now
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {deals.map(card => (
              <ProductCard key={card.id} card={card} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
