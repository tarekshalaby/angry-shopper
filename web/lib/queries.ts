import { supabase } from './supabase'

type PriceRow = {
  product_id: string
  price: number
  original_price: number
  discount_pct: number
  scraped_at: string
}

// ── Types ──────────────────────────────────────────────────────────────────────

export type StorePrice = {
  vendor_name: string
  price: number
  original_price: number
  discount_pct: number
  scraped_at: string
  prev_price: number | null
  prev_scraped_at: string | null
}

export type ProductCard = {
  id: string
  sku: string
  title: string
  image_url: string | null
  stores: StorePrice[]
  cheapest_vendor: string
  cheapest_price: number
}

export type PricePoint = {
  price: number
  scraped_at: string
  vendor_name: string
}

// ── Helpers ───────────────────────────────────────────────────────────────────

// Build a map of vendor_id → vendor_name
async function vendorMap(): Promise<Record<string, string>> {
  const { data } = await supabase.from('vendors').select('id,name')
  const map: Record<string, string> = {}
  for (const v of data ?? []) map[v.id] = v.name
  return map
}

// Assemble StorePrice rows from joined product + latest_prices data,
// enriched with previous price for change detection.
async function enrichWithPriceChange(
  storePrices: Omit<StorePrice, 'prev_price' | 'prev_scraped_at'>[],
  productIds: string[],
  productIdToVendorName: Record<string, string>
): Promise<StorePrice[]> {
  if (productIds.length === 0) return []
  const { data: prev } = await supabase
    .from('previous_prices')
    .select('product_id, price, scraped_at')
    .in('product_id', productIds)

  const prevMap: Record<string, { price: number; scraped_at: string }> = {}
  for (const p of prev ?? []) prevMap[p.product_id] = { price: p.price, scraped_at: p.scraped_at }

  return storePrices.map((s, i) => ({
    ...s,
    prev_price: prevMap[productIds[i]]?.price ?? null,
    prev_scraped_at: prevMap[productIds[i]]?.scraped_at ?? null,
  }))
}

// Group products into cards — linked products share one card
async function buildCards(
  products: Array<{ id: string; sku: string; title: string; image_url: string | null; vendor_id: string }>,
  priceMap: Record<string, { price: number; original_price: number; discount_pct: number; scraped_at: string }>,
  vmap: Record<string, string>
): Promise<ProductCard[]> {
  // Only keep products that have a current price
  const available = products.filter(p => priceMap[p.id])

  if (available.length === 0) return []

  // Fetch links for these products.
  // Use two separate .in() queries instead of a single huge .or() to avoid
  // URL-length limits when the ID list is large.
  const ids = available.map(p => p.id)
  const [{ data: linksA }, { data: linksB }] = await Promise.all([
    supabase.from('product_links').select('product_a_id,product_b_id').in('product_a_id', ids),
    supabase.from('product_links').select('product_a_id,product_b_id').in('product_b_id', ids),
  ])
  const links = [...(linksA ?? []), ...(linksB ?? [])]

  // Build union-find clusters
  const parent: Record<string, string> = {}
  for (const id of ids) parent[id] = id
  const find = (x: string): string =>
    parent[x] === x ? x : (parent[x] = find(parent[x]))
  const union = (a: string, b: string) => { parent[find(a)] = find(b) }
  for (const l of links ?? []) {
    if (find(l.product_a_id) !== find(l.product_b_id)) union(l.product_a_id, l.product_b_id)
  }

  // Group by cluster root
  const clusters: Record<string, typeof available> = {}
  for (const p of available) {
    const root = find(p.id)
    clusters[root] = clusters[root] ?? []
    clusters[root].push(p)
  }

  // Fetch prev prices for change detection
  const prevData = await supabase
    .from('previous_prices')
    .select('product_id, price, scraped_at')
    .in('product_id', ids)
  const prevMap: Record<string, { price: number; scraped_at: string }> = {}
  for (const p of prevData.data ?? []) prevMap[p.product_id] = p

  const cards: ProductCard[] = []
  const seen = new Set<string>()

  for (const p of available) {
    const root = find(p.id)
    if (seen.has(root)) continue
    seen.add(root)

    const group = clusters[root]
    const stores: StorePrice[] = group.map(g => {
      const ph = priceMap[g.id]
      return {
        vendor_name:     vmap[g.vendor_id] ?? 'Unknown',
        price:           ph.price,
        original_price:  ph.original_price,
        discount_pct:    ph.discount_pct,
        scraped_at:      ph.scraped_at,
        prev_price:      prevMap[g.id]?.price ?? null,
        prev_scraped_at: prevMap[g.id]?.scraped_at ?? null,
      }
    }).sort((a, b) => a.price - b.price)

    const cheapest = stores[0]
    // Pick best title (from Talabat if available, otherwise whatever's first)
    const best = group.find(g => vmap[g.vendor_id] !== 'Metro' || group.length === 1) ?? group[0]

    cards.push({
      id:              best.id,
      sku:             best.sku,
      title:           best.title,
      image_url:       best.image_url ?? group.find(g => g.image_url)?.image_url ?? null,
      stores,
      cheapest_vendor: cheapest.vendor_name,
      cheapest_price:  cheapest.price,
    })
  }

  return cards
}

// ── Public query functions ────────────────────────────────────────────────────

/** Search products by title. Returns up to 60 grouped cards. */
export async function searchProducts(query: string): Promise<ProductCard[]> {
  const vmap = await vendorMap()

  const { data: products } = await supabase
    .from('products')
    .select('id,sku,title,image_url,vendor_id')
    .ilike('title', `%${query}%`)
    .limit(120)

  if (!products?.length) return []

  const ids = products.map(p => p.id)
  const { data: prices } = await supabase
    .from('latest_prices')
    .select('product_id,price,original_price,discount_pct,scraped_at')
    .in('product_id', ids)

  const priceMap: Record<string, PriceRow> = {}
  for (const p of prices ?? []) priceMap[p.product_id] = p

  return buildCards(products, priceMap, vmap)
}

/** Best deals today — highest discount_pct from latest prices. */
export async function getBestDeals(limit = 12): Promise<ProductCard[]> {
  const vmap = await vendorMap()

  const { data: prices } = await supabase
    .from('latest_prices')
    .select('product_id,price,original_price,discount_pct,scraped_at')
    .gt('discount_pct', 5)
    .order('discount_pct', { ascending: false })
    .limit(limit * 3) // fetch extra to allow for grouping

  if (!prices?.length) return []

  const ids = prices.map(p => p.product_id)
  const { data: products } = await supabase
    .from('products')
    .select('id,sku,title,image_url,vendor_id')
    .in('id', ids)

  const priceMap: Record<string, PriceRow> = {}
  for (const p of prices) priceMap[p.product_id] = p

  const cards = await buildCards(products ?? [], priceMap, vmap)
  return cards.slice(0, limit)
}

/** Single product + all linked products, with full price history. */
export async function getProductDetail(sku: string): Promise<{
  card: ProductCard | null
  history: PricePoint[]
}> {
  const vmap = await vendorMap()

  // Find the product
  const { data: product } = await supabase
    .from('products')
    .select('id,sku,title,image_url,vendor_id')
    .eq('sku', sku)
    .single()

  if (!product) return { card: null, history: [] }

  // Find all linked products
  const { data: links } = await supabase
    .from('product_links')
    .select('product_a_id,product_b_id')
    .or(`product_a_id.eq.${product.id},product_b_id.eq.${product.id}`)

  const linkedIds = new Set<string>([product.id])
  for (const l of links ?? []) {
    linkedIds.add(l.product_a_id)
    linkedIds.add(l.product_b_id)
  }
  const allIds = [...linkedIds]

  // Latest prices
  const { data: products } = await supabase
    .from('products')
    .select('id,sku,title,image_url,vendor_id')
    .in('id', allIds)

  const { data: prices } = await supabase
    .from('latest_prices')
    .select('product_id,price,original_price,discount_pct,scraped_at')
    .in('product_id', allIds)

  const priceMap: Record<string, PriceRow> = {}
  for (const p of prices ?? []) priceMap[p.product_id] = p

  const cards = await buildCards(products ?? [], priceMap, vmap)
  const card = cards[0] ?? null

  // Price history (last 30 days, all linked products)
  const cutoff = new Date(Date.now() - 30 * 24 * 60 * 60 * 1000).toISOString()
  const { data: history } = await supabase
    .from('price_history')
    .select('product_id,vendor_id,price,scraped_at')
    .in('product_id', allIds)
    .gte('scraped_at', cutoff)
    .order('scraped_at', { ascending: true })

  const historyPoints: PricePoint[] = (history ?? []).map(h => ({
    price:       h.price,
    scraped_at:  h.scraped_at,
    vendor_name: vmap[h.vendor_id] ?? 'Unknown',
  }))

  return { card, history: historyPoints }
}

/**
 * Products with the biggest price spread across stores — shows off the comparison value.
 * Returns multi-store cards sorted by absolute saving (highest first).
 */
export async function getBestComparisons(limit = 8): Promise<ProductCard[]> {
  const vmap = await vendorMap()

  // Pull all linked product IDs (both sides of every link)
  const { data: links } = await supabase
    .from('product_links')
    .select('product_a_id,product_b_id')
    .limit(2000)

  if (!links?.length) return []

  const linkedIds = new Set<string>()
  for (const l of links) {
    linkedIds.add(l.product_a_id)
    linkedIds.add(l.product_b_id)
  }
  const ids = [...linkedIds]

  const [{ data: products }, { data: prices }] = await Promise.all([
    supabase.from('products').select('id,sku,title,image_url,vendor_id').in('id', ids),
    supabase
      .from('latest_prices')
      .select('product_id,price,original_price,discount_pct,scraped_at')
      .in('product_id', ids),
  ])

  const priceMap: Record<string, PriceRow> = {}
  for (const p of prices ?? []) priceMap[p.product_id] = p

  const cards = await buildCards(products ?? [], priceMap, vmap)

  // Keep only multi-store cards; sort by biggest absolute saving desc
  return cards
    .filter(c => c.stores.length > 1)
    .sort((a, b) => {
      const sa = a.stores[a.stores.length - 1].price - a.stores[0].price
      const sb = b.stores[b.stores.length - 1].price - b.stores[0].price
      return sb - sa
    })
    .slice(0, limit)
}

/**
 * Products in a category.
 *
 * slug is a partial match against the `categories.name` column (e.g. "beverage",
 * "dairy", "snack").  Falls back to a title keyword search if no category is found.
 */
export async function getCategoryProducts(slug: string, limit = 60): Promise<ProductCard[]> {
  const vmap = await vendorMap()

  // 1. Find matching category IDs
  const { data: cats } = await supabase
    .from('categories')
    .select('id')
    .ilike('name', `%${slug}%`)

  let subcatIds: string[] = []

  if (cats?.length) {
    const catIds = cats.map(c => c.id)
    const { data: subcats } = await supabase
      .from('subcategories')
      .select('id')
      .in('category_id', catIds)
    subcatIds = subcats?.map(s => s.id) ?? []
  }

  // 2. If no category match, fall back to title keyword search
  if (!subcatIds.length) {
    return searchProducts(slug).then(cards => cards.slice(0, limit))
  }

  const { data: products } = await supabase
    .from('products')
    .select('id,sku,title,image_url,vendor_id')
    .in('subcategory_id', subcatIds)
    .limit(limit * 3)

  if (!products?.length) {
    return searchProducts(slug).then(cards => cards.slice(0, limit))
  }

  const ids = products.map(p => p.id)

  const { data: prices } = await supabase
    .from('latest_prices')
    .select('product_id,price,original_price,discount_pct,scraped_at')
    .in('product_id', ids)

  const priceMap: Record<string, PriceRow> = {}
  for (const p of prices ?? []) priceMap[p.product_id] = p

  const cards = await buildCards(products, priceMap, vmap)
  return cards.slice(0, limit)
}
