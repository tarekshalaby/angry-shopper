import { NextResponse } from 'next/server'
import { db } from '@/lib/db'

export const dynamic = 'force-dynamic'

/**
 * How fresh the site's data is, for .github/workflows/health.yml:
 * { built_at, checked_at, synced_at, stores: { slug: last time its prices were read },
 *   hidden: { slug: same, for stores left out because their prices are too old } }.
 */
export async function GET() {
  const { results } = await db()
    .prepare("select key, value from site_stats where key in ('overview', 'freshness')")
    .all<{ key: string; value: string }>()
  const stats = Object.fromEntries(results.map(r => [r.key, JSON.parse(r.value)]))
  const overview = stats.overview as { built_at?: string; checked_at?: string; hidden?: Record<string, string | null> } | undefined
  const freshness = stats.freshness as { synced_at?: string; stores?: Record<string, string> } | undefined
  return NextResponse.json(
    {
      built_at: overview?.built_at ?? null,
      checked_at: overview?.checked_at ?? null,
      synced_at: freshness?.synced_at ?? null,
      stores: freshness?.stores ?? {},
      hidden: overview?.hidden ?? {},
    },
    { headers: { 'Cache-Control': 'no-store' } },
  )
}
