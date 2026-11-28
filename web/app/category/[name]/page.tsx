import { ProductCard } from '@/components/ProductCard'
import { getCategoryProducts } from '@/lib/queries'
import { CATEGORIES } from '@/lib/constants'

export const revalidate = 1800

export default async function CategoryPage({
  params,
}: {
  params: Promise<{ name: string }>
}) {
  const { name } = await params
  const slug = decodeURIComponent(name)

  // Find the display label for this slug
  const cat = CATEGORIES.find(c => c.slug === slug)

  const cards = await getCategoryProducts(slug, 60)

  const multiStore  = cards.filter(c => c.stores.length > 1)
  const singleStore = cards.filter(c => c.stores.length === 1)

  return (
    <div>
      <div className="mb-6">
        <h1 className="text-xl font-bold text-gray-900">
          {cat ? `${cat.emoji} ${cat.label}` : slug}
        </h1>
        <p className="text-sm text-gray-500 mt-1">
          {multiStore.length > 0
            ? `${multiStore.length} sold at more than one store, ranked by biggest price gap`
            : `${cards.length} products`}
        </p>
      </div>

      {cards.length === 0 && (
        <div className="text-center py-16 text-gray-400">
          <p className="text-4xl mb-3">🛒</p>
          <p className="font-medium">No products found in this category yet</p>
        </div>
      )}

      <div className="space-y-10">
        {multiStore.length > 0 && (
          <section>
            <div className="mb-4">
              <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400">
                Compare prices — {multiStore.length} product{multiStore.length !== 1 ? 's' : ''}
              </h2>
              <p className="text-xs text-gray-400 mt-0.5">Available at multiple stores</p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {multiStore.map(card => <ProductCard key={card.id} card={card} />)}
            </div>
          </section>
        )}

        {singleStore.length > 0 && (
          <section>
            <div className="mb-4">
              <h2 className="text-xs font-bold uppercase tracking-widest text-gray-400">
                {multiStore.length > 0 ? 'At one store only' : 'All products'} — {singleStore.length}
              </h2>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {singleStore.map(card => <ProductCard key={card.id} card={card} />)}
            </div>
          </section>
        )}
      </div>
    </div>
  )
}
