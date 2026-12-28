import { NextResponse } from 'next/server'
import { fromScraper } from '@/lib/auth'
import { signedHeaders } from '@/lib/bot'

export const dynamic = 'force-dynamic'

/** POST /api/bot-signature { host } → { headers }: what a scraper adds to its requests to that site (scraper/bot.py). */
export async function POST(req: Request) {
  if (!fromScraper(req)) return NextResponse.json({ error: 'unauthorized' }, { status: 401 })
  const { host } = await req.json() as { host?: string }
  const headers = await signedHeaders(host ?? '')
  if (!headers) return NextResponse.json({ error: 'no signature for this site' }, { status: 404 })
  return NextResponse.json({ headers }, { headers: { 'Cache-Control': 'no-store' } })
}
