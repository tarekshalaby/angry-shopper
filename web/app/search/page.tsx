import { Suspense } from 'react'
import { ProductCard } from '@/components/ProductCard'
import { searchProducts } from '@/lib/queries'

export const revalidate = 900

async function Results({ query }: { query: string }) {
  if (!query.trim()) return null
  const cards = await searchProducts(query)

  if (!cards.length) {
    return (
      <div className="text-center py-16 text-gray-400">
        <p className="text-4xl mb-3">🔍</p>
        <p className="font-medium">No results for &ldquo;{query}&rdquo;</p>
        <p className="text-sm mt-1">Try a shorter or different search term</p>
      </div>
    )
  }

  const multiStore  = cards.filter(c => c.stores.length > 1)
  const singleStore = cards.filter(c => c.stores.length === 1)

  return (
    <div className="space-y-10">
      {/* ── Multi-store: the core value ───────────────────────────────────── */}
      {multiStore.length > 0 && (
        <section>
          <div className="flex items-baseline justify-between mb-4">
            <div>
              <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400">
                Compare prices — {multiStore.length} product{multiStore.length !== 1 ? 's' : ''}
              </h2>
              <p className="text-xs text-gray-400 mt-0.5">
                Available at both Talabat Mart &amp; Metro · tap to see full history
              </p>
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {multiStore.map(card => <ProductCard key={card.id} card={card} />)}
          </div>
        </section>
      )}

      {/* ── Single-store ─────────────────────────────────────────────────── */}
      {singleStore.length > 0 && (
        <section>
          <div className="mb-4">
            <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400">
              {multiStore.length > 0 ? 'At one store only' : 'Results'} — {singleStore.length} product{singleStore.length !== 1 ? 's' : ''}
            </h2>
            {multiStore.length === 0 && (
              <p className="text-xs text-gray-400 mt-0.5">
                No price comparison available for these yet
              </p>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {singleStore.map(card => <ProductCard key={card.id} card={card} />)}
          </div>
        </section>
      )}
    </div>
  )
}

export default async function SearchPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string }>
}) {
  const { q = '' } = await searchParams

  return (
    <div>
      {q && (
        <p className="text-sm text-gray-500 mb-6">
          Results for <span className="font-semibold text-gray-900">&ldquo;{q}&rdquo;</span>
        </p>
      )}
      <Suspense
        key={q}
        fallback={
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {Array.from({ length: 9 }).map((_, i) => (
              <div key={i} className="h-40 bg-white rounded-2xl border border-gray-100 animate-pulse" />
            ))}
          </div>
        }
      >
        <Results query={q} />
      </Suspense>
    </div>
  )
}
