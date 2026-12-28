import 'server-only'
import { env } from '@/lib/db'

/** Whether a request comes from our own scrapers: they send the SYNC_TOKEN Worker secret as a bearer token. */
export function fromScraper(req: Request): boolean {
  const token = env().SYNC_TOKEN
  const given = req.headers.get('authorization')?.replace(/^Bearer /, '') ?? ''
  if (!token || given.length !== token.length) return false
  let diff = 0
  for (let i = 0; i < token.length; i++) diff |= token.charCodeAt(i) ^ given.charCodeAt(i)
  return diff === 0
}
