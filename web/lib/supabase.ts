import 'server-only'
import { createClient } from '@supabase/supabase-js'

/** How long a database read is reused. The catalog is rebuilt twice a day. */
const CACHE_SECONDS = 30 * 60

/**
 * Database reads go through Cloudflare's cache for the data centre the Worker runs in, so every
 * Worker instance there shares one copy. (lib/memo.ts only shares within one instance, and crawlers
 * spread across many: without this the free plan's database egress ran out.) Outside Workers
 * (next dev) there is no `caches.default`, and reads go straight to the database.
 */
async function cachedFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const request = new Request(input, init)
  const cache = (globalThis as { caches?: { default?: Cache } }).caches?.default
  if (request.method !== 'GET' || !cache) return fetch(request)

  // The count preference changes the response, so it is part of the key.
  const key = new URL(request.url)
  const prefer = request.headers.get('prefer')
  if (prefer) key.searchParams.set('__prefer', prefer)
  const keyRequest = new Request(key.toString())

  const hit = await cache.match(keyRequest)
  if (hit) {
    // Stored as 200 (the cache refuses 206), with the real status alongside.
    const status = Number(hit.headers.get('x-db-status') ?? 200)
    return new Response(hit.body, { status, headers: hit.headers })
  }

  const response = await fetch(request)
  if (!response.ok) return response
  const body = await response.arrayBuffer()
  // fetch has already decompressed the body, so drop the headers that describe the wire format.
  const plain = new Headers(response.headers)
  for (const h of ['content-encoding', 'content-length', 'set-cookie']) plain.delete(h)
  const stored = new Headers(plain)
  stored.set('cache-control', `public, max-age=${CACHE_SECONDS}`)
  stored.set('x-db-status', String(response.status))
  await cache.put(keyRequest, new Response(body, { status: 200, headers: stored })).catch(() => {})
  return new Response(body, { status: response.status, headers: plain })
}

// Server-side only: uses the service-role key, which must never reach the browser.
export const db = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL!,
  process.env.SUPABASE_SERVICE_KEY!,
  { auth: { persistSession: false }, global: { fetch: cachedFetch } },
)
