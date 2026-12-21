import type { StoreSlug } from './stores'

// ── Types ─────────────────────────────────────────────────────────────────────

export type Offer = {
  vendor: StoreSlug
  price: number
  original_price: number
  in_stock: boolean
  url: string | null
  num: number
  product_id: string
  title: string
  size: string | null
  unit_price: number | null
  unit: string | null
  prev_price: number | null
  changed_at: string | null
  /** Bit i = in stock at the store's branch i (stores that stock per branch). */
  branches?: number
  /** Set by localize(): in stock somewhere, but not at a branch that delivers to the shopper. */
  not_here?: boolean
}

export type Item = {
  key: string
  num: number
  slug: string
  title: string
  brand: string | null
  image_url: string | null
  aisle: string
  shelf: string
  size_label: string | null
  vendors: StoreSlug[]
  n_stores: number
  best_price: number
  best_vendor: StoreSlug
  max_price: number
  saving: number
  saving_pct: number
  unit_price: number | null
  unit: string | null
  sale_pct: number
  sale_vendor: StoreSlug | null
  drop_pct: number
  drop_amount: number | null
  drop_vendor: StoreSlug | null
  drop_at: string | null
  rise_pct: number
  rise_at: string | null
  offers: Offer[]
  first_seen_at: string | null
}

export type Shelf = { slug: string; label: string; count: number }
export type Aisle = { slug: string; label: string; total: number; compare: number; shelves: Shelf[] }

export type Overview = {
  items: number
  compare: number
  offers: number
  on_sale: number
  drops: number
  rises: number
  checked_at: string
  built_at: string
  /** Stores left out because their prices are too old → when they were last read. */
  hidden?: Partial<Record<StoreSlug, string | null>>
  taxonomy: Aisle[]
}

export type StoreStat = {
  products: number
  shared: number
  premium: number | null
  cheapest_share: number | null
  aisles: Record<string, { premium: number; cheapest_share: number; n: number }>
  versus: Record<string, { n: number; cheaper_share: number; avg_diff: number }>
}

export type Sort = 'best' | 'recommended' | 'saving' | 'discount' | 'drop' | 'price' | 'unit' | 'az'
export type Deal = 'gap' | 'sale' | 'drop'

export type Filters = {
  aisle?: string
  shelf?: string
  store?: StoreSlug
  compare?: boolean
  deal?: Deal
  q?: string
  sort?: Sort
  limit?: number
  offset?: number
  /** Neighbourhood id: only items deliverable there (set from the area cookie, not the URL). */
  area?: number
}

// ── Helpers ───────────────────────────────────────────────────────────────────

export function offerAt(item: Item, store?: StoreSlug | null): Offer | undefined {
  return store ? item.offers.find(o => o.vendor === store && o.in_stock) : undefined
}

export function liveOffers(item: Item): Offer[] {
  return item.offers.filter(o => o.in_stock).sort((a, b) => a.price - b.price)
}

export function itemPath(item: Pick<Item, 'num' | 'slug'>): string {
  return `/p/${item.num}/${item.slug}`
}
