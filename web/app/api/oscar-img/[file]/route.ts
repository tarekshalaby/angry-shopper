import { BOT_USER_AGENT } from '@/lib/bot'

/**
 * Oscar's product photos are only served over plain HTTP (from the server its app uses), which a
 * browser won't load on an HTTPS page. This relays one photo at a time from that folder only:
 * GET /api/oscar-img/6224011241366.webp
 * It asks by host name: Cloudflare Workers can't fetch a bare IP address. (Plain HTTP because the
 * site's HTTPS certificate has expired.)
 */
const ORIGIN = 'http://www.oscarstores.com/Content/Products/'
const FILE = /^[\w-]{1,40}\.(webp|jpe?g|png)$/i

export async function GET(_req: Request, { params }: { params: Promise<{ file: string }> }) {
  const { file } = await params
  if (!FILE.test(file)) return new Response('Not found', { status: 404 })
  let upstream: Response
  try {
    upstream = await fetch(ORIGIN + file, {
      headers: { 'User-Agent': BOT_USER_AGENT },
      signal: AbortSignal.timeout(8000),
    })
  } catch {
    return new Response('Upstream unavailable', { status: 502 })
  }
  const type = upstream.headers.get('content-type') ?? ''
  if (!upstream.ok || !type.startsWith('image/')) return new Response('Not found', { status: 404 })
  return new Response(upstream.body, {
    headers: {
      'Content-Type': type,
      // Photos are named after the product, so they rarely change: let browsers and Cloudflare keep them.
      'Cache-Control': 'public, max-age=604800, s-maxage=2592000',
    },
  })
}
