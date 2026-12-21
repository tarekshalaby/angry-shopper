import 'server-only'
import { cache } from 'react'
import { getArea, localize, trackedStores, type Area } from './area'
import { db, NotReadyError } from './db'
import { memo } from './memo'
import { STORES, type Store, type StoreSlug } from './stores'
import type { Aisle, Deal, Filters, Item, Overview, Sort, StoreStat } from './item'

const COLUMNS =
  'key, num, slug, title, brand, image_url, aisle, shelf, size_label, vendors, n_stores, best_price, ' +
  'best_vendor, max_price, saving, saving_pct, unit_price, unit, sale_pct, sale_vendor, drop_pct, ' +
  'drop_amount, drop_vendor, drop_at, rise_pct, rise_at, offers, first_seen_at'

type Row = Omit<Item, 'vendors' | 'offers'> & { vendors: string; offers: string }

function toItem(r: Row): Item {
  return { ...r, vendors: JSON.parse(r.vendors), offers: JSON.parse(r.offers) }
}

async function select(sql: string, ...params: unknown[]): Promise<Item[]> {
  const { results } = await db().prepare(`select ${COLUMNS} from catalog ${sql}`).bind(...params).all<Row>()
  return results.map(toItem)
}

async function stat<T>(key: string): Promise<T> {
  const row = await db().prepare('select value from site_stats where key = ?').bind(key).first<{ value: string }>()
  if (!row) throw new NotReadyError()
  return JSON.parse(row.value) as T
}


// ── Site-wide data ────────────────────────────────────────────────────────────

const MIN = 60_000

export const getOverview = cache(memo('overview', 10 * MIN, () => stat<Overview>('overview')))

export const getStoreStats = cache(memo('stores', 10 * MIN, () => stat<Record<StoreSlug, StoreStat>>('stores')))

/** The stores whose prices are on the site now (build_catalog.py hides a store it can't scrape for days). */
export async function getShownStores(): Promise<Store[]> {
  const { hidden } = await getOverview()
  return STORES.filter(s => !hidden || !(s.slug in hidden))
}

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
  const where: string[] = []
  const params: unknown[] = []
  const add = (clause: string, ...values: unknown[]) => { where.push(clause); params.push(...values) }

  // Neighbourhood: comparisons need two stores there, everything else one.
  if (f.area != null) {
    const col = f.compare || f.deal === 'gap' ? 'nb_multi' : 'nb_any'
    add(`exists (select 1 from json_each(${col}) where value = ?)`, f.area)
  }
  if (f.aisle) add('aisle = ?', f.aisle)
  if (f.shelf) add('shelf = ?', f.shelf)
  if (f.store) add('exists (select 1 from json_each(vendors) where value = ?)', f.store)
  if (f.compare) add('n_stores >= 2')
  for (const word of searchWords(f.q)) add('title like ?', `%${word}%`)

  // Scores are only set for deals that pass the sanity checks in build_catalog.py.
  if (f.deal === 'gap') {
    add('gap_score > 0')
    if (f.store) add('best_vendor = ?', f.store)
  } else if (f.deal === 'sale') {
    add('sale_score > 0')
    if (f.store) add('sale_vendor = ?', f.store)
  } else if (f.deal === 'drop') {
    add('drop_score > 0')
    if (f.store) add('drop_vendor = ?', f.store)
  }

  let order: string
  switch (f.sort ?? defaultSort(f.deal)) {
    case 'best':
      order = `${f.deal === 'sale' ? 'sale_score' : f.deal === 'drop' ? 'drop_score' : 'gap_score'} desc`
      break
    case 'saving': order = 'saving desc, saving_pct desc'; break
    case 'discount': order = 'sale_pct desc'; break
    case 'drop': order = 'drop_pct desc'; break
    case 'price': order = 'best_price asc'; break
    case 'unit': order = 'unit_price is null, unit_price asc'; break
    case 'az': order = 'title asc'; break
    default: order = 'n_stores desc, gap_score desc, sale_score desc'
  }

  const filter = where.length ? `where ${where.join(' and ')}` : ''
  const [rows, count] = await db().batch([
    db().prepare(`select ${COLUMNS} from catalog ${filter} order by ${order}, key limit ? offset ?`)
      .bind(...params, limit, offset),
    db().prepare(`select count(*) as n from catalog ${filter}`).bind(...params),
  ])
  return {
    items: (rows.results as Row[]).map(toItem),
    total: (count.results[0] as { n: number } | undefined)?.n ?? 0,
  }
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
  const [item] = await select('where num = ?', num)
  if (item) return item
  const [grouped] = await select('where key = (select key from product_groups where num = ?)', num)
  if (grouped) return grouped
  // Before the first sync every product is missing: fail as "not ready", not as a 404 that
  // tells search engines the page is gone.
  await getOverview()
  return null
})

export async function getItemsByNums(nums: number[]): Promise<Item[]> {
  if (!nums.length) return []
  const wanted = nums.slice(0, 200)
  const found = await select('where num in (select value from json_each(?))', JSON.stringify(wanted))
  const missing = wanted.filter(n => !found.some(i => i.num === n))
  const resolved = await Promise.all(missing.slice(0, 50).map(getItem))
  // A shopping list keeps every item, but prices and the cheapest store are for the shopper's area.
  return localizeAll([...found, ...resolved.filter((i): i is Item => !!i)], await getArea())
}

export type HistoryPoint = { vendor: StoreSlug; price: number; at: string }

export async function getHistory(item: Item, days = 90): Promise<HistoryPoint[]> {
  const since = new Date(Date.now() - days * 86_400_000).toISOString()
  const vendorOf = new Map(item.offers.map(o => [o.product_id, o.vendor]))
  const { results } = await db()
    .prepare(
      'select product_id, price, scraped_at from price_history ' +
      'where product_id in (select value from json_each(?)) and scraped_at >= ? order by scraped_at',
    )
    .bind(JSON.stringify([...vendorOf.keys()]), since)
    .all<{ product_id: string; price: number; scraped_at: string }>()
  return results.map(r => ({ vendor: vendorOf.get(r.product_id)!, price: Number(r.price), at: r.scraped_at }))
}

/** Same shelf, same unit, noticeably cheaper per kg / L / piece. */
export async function getCheaperAlternatives(item: Item, take = 10): Promise<Item[]> {
  if (item.unit_price == null || !item.unit) return []
  const items = await select(
    'where shelf = ? and unit = ? and key != ? and unit_price < ? and unit_price > ? ' +
    'order by n_stores desc, unit_price asc limit ?',
    item.shelf, item.unit, item.key, item.unit_price * 0.9, item.unit_price * 0.2, take * 2,
  )
  return inArea(items, take)
}

/** Keep the items the shopper can get in their neighbourhood, priced for it. */
async function inArea(items: Item[], take: number): Promise<Item[]> {
  const local = await localizeAll(items, await getArea())
  return local.filter(it => it.offers.some(o => o.in_stock)).slice(0, take)
}

export async function getShelfNeighbours(item: Item, take = 12): Promise<Item[]> {
  const items = await select(
    'where shelf = ? and key != ? and n_stores >= 2 order by saving desc limit ?',
    item.shelf, item.key, take * 2,
  )
  return inArea(items, take)
}
