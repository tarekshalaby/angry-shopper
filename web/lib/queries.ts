import { supabase } from './supabase'
import { CATEGORIES } from './constants'

// ── Types ──────────────────────────────────────────────────────────────────────

export type StorePrice = {
  product_id: string
  vendor_name: string
  price: number
  original_price: number
  discount_pct: number
  scraped_at: string
  prev_price: number | null
  prev_scraped_at: string | null
  url: string | null
}

export type ProductCard = {
  id: string            // representative product id, used for /product/[id]
  title: string
  image_url: string | null
  stores: StorePrice[]  // one per vendor, cheapest first
  cheapest_vendor: string
  cheapest_price: number
}

export type PricePoint = {
  price: number
  scraped_at: string
  vendor_name: string
}

type ProductRow = {
  id: string
  group_id: string | null
  vendor_id: string
  title: string
  image_url: string | null
  url: string | null
}

type PriceRow = {
  product_id: string
  price: number
  original_price: number
  discount_pct: number
  scraped_at: string
}

// PostgREST filters go in the URL; keep id lists short enough to fit.
const ID_CHUNK = 150

function chunks<T>(items: T[], size = ID_CHUNK): T[][] {
  const out: T[][] = []
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size))
  return out
}

const groupKey = (p: { id: string; group_id: string | null }) => p.group_id ?? p.id

// ── Helpers ───────────────────────────────────────────────────────────────────

async function vendorMap(): Promise<Record<string, string>> {
  const { data } = await supabase.from('vendors').select('id,name')
  return Object.fromEntries((data ?? []).map(v => [v.id, v.name]))
}

async function fetchByIds<T>(table: string, columns: string, column: string, ids: string[]): Promise<T[]> {
  const results = await Promise.all(
    chunks(ids).map(c => supabase.from(table).select(columns).in(column, c))
  )
  return results.flatMap(r => (r.data ?? []) as T[])
}

/** Build comparison cards for the given group keys, preserving their order. */
async function cardsForGroups(groupKeys: string[]): Promise<ProductCard[]> {
  const keys = [...new Set(groupKeys)]
  if (!keys.length) return []

  const cols = 'id,group_id,vendor_id,title,image_url,url'
  const [grouped, singles, vmap] = await Promise.all([
    fetchByIds<ProductRow>('products', cols, 'group_id', keys),
    fetchByIds<ProductRow>('products', cols, 'id', keys),
    vendorMap(),
  ])
  const products = [...new Map([...grouped, ...singles].map(p => [p.id, p])).values()]
  const ids = products.map(p => p.id)

  const [prices, prevs] = await Promise.all([
    fetchByIds<PriceRow>('latest_prices', 'product_id,price,original_price,discount_pct,scraped_at', 'product_id', ids),
    fetchByIds<{ product_id: string; price: number; scraped_at: string }>(
      'previous_prices', 'product_id,price,scraped_at', 'product_id', ids
    ),
  ])
  const priceMap = new Map(prices.map(p => [p.product_id, p]))
  const prevMap = new Map(prevs.map(p => [p.product_id, p]))

  const byGroup = new Map<string, ProductRow[]>()
  for (const p of products) {
    if (!priceMap.has(p.id)) continue
    const k = groupKey(p)
    byGroup.set(k, [...(byGroup.get(k) ?? []), p])
  }

  const cards: ProductCard[] = []
  for (const key of keys) {
    const members = byGroup.get(key)
    if (!members) continue

    // One entry per store: the cheapest listing if a store has duplicates.
    const perVendor = new Map<string, StorePrice>()
    for (const m of members) {
      const ph = priceMap.get(m.id)!
      const vendor = vmap[m.vendor_id] ?? 'Unknown'
      const current = perVendor.get(vendor)
      if (current && current.price <= ph.price) continue
      perVendor.set(vendor, {
        product_id:      m.id,
        vendor_name:     vendor,
        price:           Number(ph.price),
        original_price:  Number(ph.original_price),
        discount_pct:    Number(ph.discount_pct),
        scraped_at:      ph.scraped_at,
        prev_price:      prevMap.has(m.id) ? Number(prevMap.get(m.id)!.price) : null,
        prev_scraped_at: prevMap.get(m.id)?.scraped_at ?? null,
        url:             m.url,
      })
    }
    const stores = [...perVendor.values()].sort((a, b) => a.price - b.price)
    const rep = members.find(m => m.image_url) ?? members[0]

    cards.push({
      id:              rep.id,
      title:           rep.title,
      image_url:       rep.image_url,
      stores,
      cheapest_vendor: stores[0].vendor_name,
      cheapest_price:  stores[0].price,
    })
  }
  return cards
}

const summaryKeys = (data: { group_id: string }[] | null) => (data ?? []).map(r => r.group_id)

// ── Public query functions ────────────────────────────────────────────────────

/** Search by title; every word must appear. Multi-store items first. */
export async function searchProducts(query: string, limit = 60): Promise<ProductCard[]> {
  const words = query.trim().split(/\s+/).filter(Boolean).slice(0, 6)
  if (!words.length) return []

  let q = supabase.from('products').select('id,group_id')
  for (const w of words) q = q.ilike('title', `%${w.replace(/[%_]/g, '')}%`)
  const { data } = await q.limit(400)

  const keys = [...new Set((data ?? []).map(groupKey))]
  const cards = await cardsForGroups(keys)
  return cards
    .sort((a, b) => b.stores.length - a.stores.length)
    .slice(0, limit)
}

/** Same product at several stores, ranked by how much you save at the cheapest one. */
export async function getBestComparisons(limit = 6): Promise<ProductCard[]> {
  const { data } = await supabase.from('group_summary').select('group_id')
    .gte('n_stores', 2).gte('min_price', 20).lte('saving_pct', 50)
    .order('saving_pct', { ascending: false }).limit(limit)
  return cardsForGroups(summaryKeys(data))
}

/** Biggest current discounts at any store. */
export async function getBestDeals(limit = 6): Promise<ProductCard[]> {
  const { data } = await supabase.from('group_summary').select('group_id')
    .gte('max_discount_pct', 10).lte('max_discount_pct', 60).gte('min_price', 20)
    .order('max_discount_pct', { ascending: false }).limit(limit)
  return cardsForGroups(summaryKeys(data))
}

/** Products in a category: comparable items first, then by biggest saving. */
export async function getCategoryProducts(slug: string, limit = 60): Promise<ProductCard[]> {
  const cat = CATEGORIES.find(c => c.slug === slug)
  if (!cat) return searchProducts(slug, limit)

  const filter = cat.match.map(m => `category.ilike.%${m}%`).join(',')
  const { data } = await supabase.from('group_summary').select('group_id')
    .or(filter)
    .order('n_stores', { ascending: false })
    .order('saving', { ascending: false })
    .limit(limit)
  return cardsForGroups(summaryKeys(data))
}

/** One product with every store that carries it, plus 90 days of price history. */
export async function getProductDetail(id: string): Promise<{
  card: ProductCard | null
  history: PricePoint[]
}> {
  const { data: product } = await supabase
    .from('products').select('id,group_id').eq('id', id).maybeSingle()
  if (!product) return { card: null, history: [] }

  const key = groupKey(product)
  const [[card], vmap, members] = await Promise.all([
    cardsForGroups([key]),
    vendorMap(),
    product.group_id
      ? supabase.from('products').select('id').eq('group_id', product.group_id).then(r => r.data ?? [])
      : Promise.resolve([{ id: product.id }]),
  ])
  if (!card) return { card: null, history: [] }

  const cutoff = new Date(Date.now() - 90 * 86_400_000).toISOString()
  const shown = new Set(card.stores.map(s => s.product_id))
  const { data: history } = await supabase
    .from('price_history')
    .select('vendor_id,price,scraped_at')
    .in('product_id', members.map(m => m.id).filter(m => shown.has(m)))
    .gte('scraped_at', cutoff)
    .order('scraped_at', { ascending: true })

  return {
    card,
    history: (history ?? []).map(h => ({
      price:       Number(h.price),
      scraped_at:  h.scraped_at,
      vendor_name: vmap[h.vendor_id] ?? 'Unknown',
    })),
  }
}
