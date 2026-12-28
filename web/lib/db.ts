import 'server-only'
import { getCloudflareContext } from '@opennextjs/cloudflare'

/**
 * The site's database: Cloudflare D1 (binding DB in wrangler.jsonc), filled by build_catalog.py
 * through /api/sync after every scrape. Page views never reach Supabase, so crawlers can't use up
 * its free plan, and the site keeps the last good prices if a scrape or Supabase fails.
 *
 * `next dev` gets a local D1 through initOpenNextCloudflareForDev() in next.config.ts.
 */
export function db(): D1Database {
  return getCloudflareContext().env.DB
}

export type Env = CloudflareEnv & { SYNC_TOKEN?: string; BOT_KEY?: string }

export function env(): Env {
  return getCloudflareContext().env as Env
}

/** Thrown while the site's database is still empty (before the first sync). */
export class NotReadyError extends Error {
  constructor() {
    super('Prices are not loaded yet')
    this.name = 'NotReadyError'
  }
}
