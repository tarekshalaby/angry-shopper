import 'server-only'

type Entry = { at: number; value: unknown }

const store = new Map<string, Entry>()
const MAX_ENTRIES = 500

/**
 * Cache async results in the Worker isolate's memory. Prices change twice a day, so reusing a
 * query result for a few minutes takes most load off the database. Failed calls and missing
 * (null) results are not cached.
 *
 * Only settled values are shared. Workers tie a promise to the request that created it: another
 * request awaiting an in-flight one hangs, then fails, once the first request ends.
 */
export function memo<A extends unknown[], R>(name: string, ttlMs: number, fn: (...args: A) => Promise<R>) {
  return async (...args: A): Promise<R> => {
    const key = `${name}:${JSON.stringify(args)}`
    const hit = store.get(key)
    if (hit && Date.now() - hit.at < ttlMs) return hit.value as R

    const value = await fn(...args)
    // "Not found" isn't cached: the item may arrive with the next sync.
    if (value == null) return value
    store.delete(key)
    store.set(key, { at: Date.now(), value })
    if (store.size > MAX_ENTRIES) store.delete(store.keys().next().value!)
    return value
  }
}
