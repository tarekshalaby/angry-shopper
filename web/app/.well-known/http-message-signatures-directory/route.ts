import { keyDirectory } from '@/lib/bot'

export const dynamic = 'force-dynamic'

/** Our bot's public key, where Cloudflare looks for it. */
export async function GET() {
  return await keyDirectory() ?? new Response('Not found', { status: 404 })
}
