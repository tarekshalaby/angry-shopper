import 'server-only'
import { cookies } from 'next/headers'
import { memo } from './memo'
import { db } from './supabase'
import type { Item, Offer } from './item'
import type { StoreSlug } from './stores'

/**
 * The shopper's neighbourhood (a cookie set by the area picker) and what it means for each offer.
 *
 * Stores that stock per branch have products.branch_mask (bit i = in stock at the store's branch i),
 * carried into catalog offers as `branches`. `coverage` says which branches deliver to each
 * neighbourhood. An offer is available in a neighbourhood when the store delivers there and, for a
 * store with branch data, one of the delivering branches has it. Stores without any coverage data
 * count as available wherever they have stock.
 */

export const AREA_COOKIE = 'area'

export type Neighbourhood = {
  id: number; slug: string; name: string; name_ar: string | null; zone: string | null; lat: number; lon: number
}
export type Area = Neighbourhood & {
  /** store → mask of the branches delivering here (as a string: masks can pass 2^31). */
  coverage: Partial<Record<StoreSlug, string>>
}

const MIN = 60_000

export const getNeighbourhoods = memo('neighbourhoods', 60 * MIN, async (): Promise<Neighbourhood[]> => {
  const { data, error } = await db.from('neighbourhoods').select('id,slug,name,name_ar,zone,lat,lon').not('id', 'is', null).order('name')
  if (error) throw error
  return (data ?? []) as Neighbourhood[]
})

/** Every store with branch coverage, and each neighbourhood's masks. */
const getCoverage = memo('coverage', 60 * MIN, async () => {
  const [{ data: rows, error }, { data: vendors }] = await Promise.all([
    db.from('coverage').select('neighbourhood,vendor_id,branch_mask'),
    db.from('vendors').select('id,slug'),
  ])
  if (error) throw error
  const slugOf = new Map((vendors ?? []).map(v => [v.id as string, v.slug as StoreSlug]))
  const tracked = new Set<StoreSlug>()
  const byArea: Record<string, Partial<Record<StoreSlug, string>>> = {}
  for (const r of rows ?? []) {
    const v = slugOf.get(r.vendor_id)
    if (!v) continue
    tracked.add(v)
    ;(byArea[r.neighbourhood] ??= {})[v] = String(r.branch_mask)
  }
  return { tracked: [...tracked], byArea }
})

/** The neighbourhood the shopper picked, or null for "all of Cairo". */
export async function getArea(): Promise<Area | null> {
  const slug = (await cookies()).get(AREA_COOKIE)?.value
  if (!slug) return null
  const [all, cov] = await Promise.all([getNeighbourhoods(), getCoverage()])
  const n = all.find(x => x.slug === slug)
  return n ? { ...n, coverage: cov.byArea[n.slug] ?? {} } : null
}

export async function trackedStores(): Promise<Set<StoreSlug>> {
  return new Set((await getCoverage()).tracked)
}

function deliversHere(o: Offer, area: Area, tracked: Set<StoreSlug>): boolean {
  if (!tracked.has(o.vendor)) return true
  const mask = area.coverage[o.vendor]
  if (mask == null) return false
  return o.branches == null || (BigInt(o.branches) & BigInt(mask)) !== BigInt(0)
}

/**
 * The item as seen from one neighbourhood: offers the shopper can't get there are marked
 * unavailable (kept, so the product page can say so), and the summary fields are recomputed.
 */
export function localize(item: Item, area: Area | null, tracked: Set<StoreSlug>): Item {
  if (!area) return item
  const offers = item.offers.map(o =>
    o.in_stock && !deliversHere(o, area, tracked) ? { ...o, in_stock: false, not_here: true } : o)
  const live = offers.filter(o => o.in_stock).sort((a, b) => a.price - b.price)
  if (!live.length) return { ...item, offers }
  const best = live[0]
  const worst = live[live.length - 1]
  const saving = live.length > 1 ? Math.round((worst.price - best.price) * 100) / 100 : 0
  const keep = (v: StoreSlug | null) => (v && live.some(o => o.vendor === v) ? v : null)
  return {
    ...item,
    offers,
    vendors: [...new Set(live.map(o => o.vendor))],
    n_stores: new Set(live.map(o => o.vendor)).size,
    best_price: best.price,
    best_vendor: best.vendor,
    max_price: worst.price,
    saving,
    saving_pct: saving > 0 ? Math.round((saving / worst.price) * 1000) / 10 : 0,
    unit_price: best.unit_price ?? item.unit_price,
    sale_vendor: keep(item.sale_vendor),
    sale_pct: keep(item.sale_vendor) ? item.sale_pct : 0,
    drop_vendor: keep(item.drop_vendor),
    drop_pct: keep(item.drop_vendor) ? item.drop_pct : 0,
    drop_amount: keep(item.drop_vendor) ? item.drop_amount : null,
  }
}
