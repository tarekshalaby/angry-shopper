import 'server-only'

type Entry = { at: number; value: Promise<unknown> }

const store = new Map<string, Entry>()
const MAX_ENTRIES = 500

/**
 * Cache async results in the Worker isolate's memory. Prices change once a day, so
 * reusing a query result for a few minutes takes most load off the database.
 * Failed calls are not cached.
 */
export function memo<A extends unknown[], R>(name: string, ttlMs: number, fn: (...args: A) => Promise<R>) {
  return (...args: A): Promise<R> => {
    const key = `${name}:${JSON.stringify(args)}`
    const hit = store.get(key)
    if (hit && Date.now() - hit.at < ttlMs) return hit.value as Promise<R>

    const value = fn(...args)
    store.set(key, { at: Date.now(), value })
    value.catch(() => store.delete(key))
    if (store.size > MAX_ENTRIES) store.delete(store.keys().next().value!)
    return value
  }
}
