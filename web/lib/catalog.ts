import 'server-only'
import { cache } from 'react'
import { getArea, localize, trackedStores, type Area } from './area'
import { memo } from './memo'
import { db } from './supabase'
import type { StoreSlug } from './stores'
import type { Aisle, Deal, Filters, Item, Overview, Sort, StoreStat } from './item'

const COLUMNS =
  'key,num,slug,title,brand,image_url,aisle,shelf,size_label,vendors,n_stores,best_price,' +
  'best_vendor,max_price,saving,saving_pct,unit_price,unit,sale_pct,sale_vendor,drop_pct,' +
  'drop_amount,drop_vendor,drop_at,rise_pct,rise_at,offers,first_seen_at'


// ── Site-wide data ────────────────────────────────────────────────────────────

const MIN = 60_000

export const getOverview = cache(memo('overview', 30 * MIN, async (): Promise<Overview> => {
  const { data, error } = await db.from('site_stats').select('value').eq('key', 'overview').single()
  if (error) throw error
  return data.value as Overview
}))

export const getStoreStats = cache(memo('stores', 30 * MIN, async (): Promise<Record<StoreSlug, StoreStat>> => {
  const { data, error } = await db.from('site_stats').select('value').eq('key', 'stores').single()
  if (error) throw error
  return data.value as Record<StoreSlug, StoreStat>
}))

export async function getAisle(slug: string): Promise<Aisle | undefined> {
  return (await getOverview()).taxonomy.find(a => a.slug === slug)
}

// ── Listing ───────────────────────────────────────────────────────────────────

/** Catalog items for a listing, as seen from the shopper's neighbourhood (if they picked one). */
export async function listItems(f: Filters): Promise<{ items: Item[]; total: number }> {
  const area = await getArea()
  const { items, total } = await queryItems({ ...f, area: area?.id })
  if (!area) return { items, total }
  const local = await localizeAll(items, area)
  const kept = local.filter(it => {
    if (!it.offers.some(o => o.in_stock)) return false
    if (f.store && !it.offers.some(o => o.vendor === f.store && o.in_stock)) return false
    if (f.deal === 'gap') return it.saving > 0 && (!f.store || it.best_vendor === f.store)
    if (f.deal === 'sale') return it.sale_pct > 0
    if (f.deal === 'drop') return it.drop_pct > 0
    return true
  })
  return { items: kept, total: Math.max(kept.length, total - (items.length - kept.length)) }
}

async function localizeAll(items: Item[], area: Area | null): Promise<Item[]> {
  if (!area) return items
  const tracked = await trackedStores()
  return items.map(it => localize(it, area, tracked))
}

/** One item for the shopper's neighbourhood; falls back to all of Cairo if it can't be had there. */
export async function localizeItem(item: Item): Promise<{ item: Item; area: Area | null; availableHere: boolean }> {
  const area = await getArea()
  if (!area) return { item, area, availableHere: true }
  const local = localize(item, area, await trackedStores())
  const availableHere = local.offers.some(o => o.in_stock)
  return { item: availableHere ? local : item, area, availableHere }
}

const queryItems = memo('list', 10 * MIN, async (f: Filters): Promise<{ items: Item[]; total: number }> => {
  const limit = f.limit ?? 36
  const offset = f.offset ?? 0
  let q = db.from('catalog').select(COLUMNS, { count: 'exact' })

  // Neighbourhood: comparisons need two stores there, everything else one.
  if (f.area != null) q = q.contains(f.compare || f.deal === 'gap' ? 'nb_multi' : 'nb_any', [f.area])

  if (f.aisle) q = q.eq('aisle', f.aisle)
  if (f.shelf) q = q.eq('shelf', f.shelf)
  if (f.store) q = q.contains('vendors', [f.store])
  if (f.compare) q = q.gte('n_stores', 2)
  for (const word of searchWords(f.q)) q = q.ilike('title', `%${word}%`)

  // Scores are only set for deals that pass the sanity checks in build_catalog.py.
  if (f.deal === 'gap') {
    q = q.gt('gap_score', 0)
    if (f.store) q = q.eq('best_vendor', f.store)
  } else if (f.deal === 'sale') {
    q = q.gt('sale_score', 0)
    if (f.store) q = q.eq('sale_vendor', f.store)
  } else if (f.deal === 'drop') {
    q = q.gt('drop_score', 0)
    if (f.store) q = q.eq('drop_vendor', f.store)
  }

  const sort = f.sort ?? defaultSort(f.deal)
  switch (sort) {
    case 'best':
      q = q.order(f.deal === 'sale' ? 'sale_score' : f.deal === 'drop' ? 'drop_score' : 'gap_score', { ascending: false })
      break
    case 'saving': q = q.order('saving', { ascending: false }).order('saving_pct', { ascending: false }); break
    case 'discount': q = q.order('sale_pct', { ascending: false }); break
    case 'drop': q = q.order('drop_pct', { ascending: false }); break
    case 'price': q = q.order('best_price', { ascending: true }); break
    case 'unit': q = q.order('unit_price', { ascending: true, nullsFirst: false }); break
    case 'az': q = q.order('title', { ascending: true }); break
    default:
      q = q.order('n_stores', { ascending: false }).order('gap_score', { ascending: false })
        .order('sale_score', { ascending: false })
  }
  q = q.order('key').range(offset, offset + limit - 1)

  const { data, count, error } = await q
  if (error) throw error
  return { items: (data ?? []) as unknown as Item[], total: count ?? 0 }
})

export function defaultSort(deal?: Deal): Sort {
  return deal ? 'best' : 'recommended'
}

export function searchWords(q?: string): string[] {
  return (q ?? '').toLowerCase().replace(/[%_,()]/g, ' ').split(/\s+/).filter(w => w.length > 1).slice(0, 6)
}

/** Interleave items so no aisle dominates a shelf of deals. */
export function diversify(items: Item[], take: number): Item[] {
  const byAisle = new Map<string, Item[]>()
  for (const it of items) byAisle.set(it.aisle, [...(byAisle.get(it.aisle) ?? []), it])
  const out: Item[] = []
  const queues = [...byAisle.values()]
  while (out.length < take && queues.some(q => q.length)) {
    for (const queue of queues) {
      const next = queue.shift()
      if (next) out.push(next)
      if (out.length >= take) break
    }
  }
  return out
}

/** A diverse sample of the strongest deals of one kind. */
export async function dealShelf(deal: Deal, take = 12, store?: StoreSlug): Promise<Item[]> {
  const { items } = await listItems({ deal, store, limit: take * 8 })
  return diversify(items, take)
}

// ── Single item ───────────────────────────────────────────────────────────────

/** Resolve any product number (anchor or member) to its catalog item. */
export const getItem = memo('item', 10 * MIN, async (num: number): Promise<Item | null> => {
  const { data } = await db.from('catalog').select(COLUMNS).eq('num', num).maybeSingle()
  if (data) return data as unknown as Item
  const { data: product } = await db.from('products').select('group_id').eq('num', num).maybeSingle()
  if (!product?.group_id) return null
  const { data: grouped } = await db.from('catalog').select(COLUMNS).eq('key', product.group_id).maybeSingle()
  return (grouped as unknown as Item) ?? null
})

export async function getItemsByNums(nums: number[]): Promise<Item[]> {
  if (!nums.length) return []
  const { data } = await db.from('catalog').select(COLUMNS).in('num', nums.slice(0, 200))
  const found = (data ?? []) as unknown as Item[]
  const missing = nums.filter(n => !found.some(i => i.num === n))
  const resolved = await Promise.all(missing.slice(0, 50).map(getItem))
  // A shopping list keeps every item, but prices and the cheapest store are for the shopper's area.
  return localizeAll([...found, ...resolved.filter((i): i is Item => !!i)], await getArea())
}

export type HistoryPoint = { vendor: StoreSlug; price: number; at: string }

export async function getHistory(item: Item, days = 90): Promise<HistoryPoint[]> {
  const since = new Date(Date.now() - days * 86_400_000).toISOString()
  const vendorOf = new Map(item.offers.map(o => [o.product_id, o.vendor]))
  const { data } = await db
    .from('price_history')
    .select('product_id,price,scraped_at')
    .in('product_id', [...vendorOf.keys()])
    .gte('scraped_at', since)
    .order('scraped_at', { ascending: true })
  return (data ?? []).map(r => ({
    vendor: vendorOf.get(r.product_id)!,
    price: Number(r.price),
    at: r.scraped_at,
  }))
}

/** Same shelf, same unit, noticeably cheaper per kg / L / piece. */
export async function getCheaperAlternatives(item: Item, take = 10): Promise<Item[]> {
  if (item.unit_price == null || !item.unit) return []
  const { data } = await db
    .from('catalog')
    .select(COLUMNS)
    .eq('shelf', item.shelf)
    .eq('unit', item.unit)
    .neq('key', item.key)
    .lt('unit_price', item.unit_price * 0.9)
    .gt('unit_price', item.unit_price * 0.2)
    .order('n_stores', { ascending: false })
    .order('unit_price', { ascending: true })
    .limit(take * 2)
  return inArea((data ?? []) as unknown as Item[], take)
}

/** Keep the items the shopper can get in their neighbourhood, priced for it. */
async function inArea(items: Item[], take: number): Promise<Item[]> {
  const local = await localizeAll(items, await getArea())
  return local.filter(it => it.offers.some(o => o.in_stock)).slice(0, take)
}

export async function getShelfNeighbours(item: Item, take = 12): Promise<Item[]> {
  const { data } = await db
    .from('catalog')
    .select(COLUMNS)
    .eq('shelf', item.shelf)
    .neq('key', item.key)
    .gte('n_stores', 2)
    .order('saving', { ascending: false })
    .limit(take * 2)
  return inArea((data ?? []) as unknown as Item[], take)
}
