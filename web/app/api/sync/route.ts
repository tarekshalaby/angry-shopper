import { NextResponse, type NextRequest } from 'next/server'
import { db, env } from '@/lib/db'

export const dynamic = 'force-dynamic'

/**
 * How build_catalog.py (scraper/site_sync.py) fills the site's D1 database after a scrape.
 * Bearer SYNC_TOKEN (a Worker secret; the repo secret SITE_SYNC_TOKEN holds the same value).
 *
 *   GET  /api/sync?table=catalog          → { rows: { key: content_hash } }
 *   GET  /api/sync?table=product_groups   → { rows: { num: key } }
 *   GET  /api/sync?table=price_history    → { max_id }
 *   POST /api/sync { table, upsert?: rows[], delete?: keys[], replace?: true }
 *
 * The scraper compares against what this database really holds (not Supabase), so a sync that
 * failed half-way is repaired by the next one. `replace` swaps a small table's contents atomically.
 */

type Table = { pk: string; columns: string[]; json?: string[] }

const TABLES: Record<string, Table> = {
  catalog: {
    pk: 'key',
    columns: [
      'key', 'num', 'slug', 'title', 'brand', 'image_url', 'aisle', 'shelf', 'size_label', 'vendors',
      'n_stores', 'best_price', 'best_vendor', 'max_price', 'saving', 'saving_pct', 'unit_price', 'unit',
      'sale_pct', 'sale_vendor', 'drop_pct', 'drop_amount', 'drop_vendor', 'drop_at', 'rise_pct', 'rise_at',
      'offers', 'gap_score', 'sale_score', 'drop_score', 'first_seen_at', 'nb_any', 'nb_multi', 'content_hash',
    ],
    json: ['vendors', 'offers', 'nb_any', 'nb_multi'],
  },
  product_groups: { pk: 'num', columns: ['num', 'key'] },
  price_history: { pk: 'id', columns: ['id', 'product_id', 'price', 'scraped_at'] },
  site_stats: { pk: 'key', columns: ['key', 'value'], json: ['value'] },
  neighbourhoods: { pk: 'id', columns: ['id', 'slug', 'name', 'name_ar', 'zone', 'lat', 'lon'] },
  coverage: { pk: 'neighbourhood', columns: ['neighbourhood', 'vendor', 'branch_mask'] },
}

/** D1 runs at most 1,000 queries per invocation; the scraper sends smaller chunks. */
const MAX_ROWS = 900

function authorized(req: NextRequest): boolean {
  const token = env().SYNC_TOKEN
  const given = req.headers.get('authorization')?.replace(/^Bearer /, '') ?? ''
  if (!token || given.length !== token.length) return false
  let diff = 0
  for (let i = 0; i < token.length; i++) diff |= token.charCodeAt(i) ^ given.charCodeAt(i)
  return diff === 0
}

function table(name: string | null): Table | null {
  return name && Object.hasOwn(TABLES, name) ? TABLES[name] : null
}

export async function GET(req: NextRequest) {
  if (!authorized(req)) return NextResponse.json({ error: 'unauthorized' }, { status: 401 })
  const name = req.nextUrl.searchParams.get('table')
  if (name === 'catalog') {
    const { results } = await db().prepare('select key, content_hash from catalog').all<{ key: string; content_hash: string }>()
    return NextResponse.json({ rows: Object.fromEntries(results.map(r => [r.key, r.content_hash])) })
  }
  if (name === 'product_groups') {
    const { results } = await db().prepare('select num, key from product_groups').all<{ num: number; key: string }>()
    return NextResponse.json({ rows: Object.fromEntries(results.map(r => [r.num, r.key])) })
  }
  if (name === 'price_history') {
    const row = await db().prepare('select max(id) as max_id from price_history').first<{ max_id: number | null }>()
    return NextResponse.json({ max_id: row?.max_id ?? 0 })
  }
  return NextResponse.json({ error: 'unknown table' }, { status: 400 })
}

type Body = { table?: string; upsert?: Record<string, unknown>[]; delete?: unknown[]; replace?: boolean }

export async function POST(req: NextRequest) {
  if (!authorized(req)) return NextResponse.json({ error: 'unauthorized' }, { status: 401 })
  const body = (await req.json()) as Body
  const t = table(body.table ?? null)
  if (!t) return NextResponse.json({ error: 'unknown table' }, { status: 400 })
  const rows = body.upsert ?? []
  const keys = body.delete ?? []
  if (rows.length + keys.length > MAX_ROWS) {
    return NextResponse.json({ error: `at most ${MAX_ROWS} rows per request` }, { status: 413 })
  }

  const d = db()
  const statements: D1PreparedStatement[] = []
  if (body.replace) statements.push(d.prepare(`delete from ${body.table}`))
  if (keys.length) {
    statements.push(d.prepare(`delete from ${body.table} where ${t.pk} in (select value from json_each(?))`)
      .bind(JSON.stringify(keys)))
  }
  if (rows.length) {
    const insert = d.prepare(
      `insert or replace into ${body.table} (${t.columns.join(', ')}) values (${t.columns.map(() => '?').join(', ')})`,
    )
    for (const r of rows) {
      statements.push(insert.bind(...t.columns.map(c => {
        const v = r[c]
        if (v === undefined || v === null) return null
        return t.json?.includes(c) ? JSON.stringify(v) : v
      })))
    }
  }
  if (statements.length) await d.batch(statements)
  return NextResponse.json({ upserted: rows.length, deleted: keys.length, replaced: !!body.replace })
}
