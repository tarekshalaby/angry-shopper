import Link from 'next/link'
import { count } from '@/lib/format'
import { getShownStores } from '@/lib/catalog'
import type { StoreSlug } from '@/lib/stores'
import { StoreLogo, StoreTitle } from './StoreBadge'
import { SortSelect } from './SortSelect'
import type { Sort } from '@/lib/item'

export type Params = Record<string, string | undefined>

/** Build a URL from the current params with some keys changed (undefined removes a key). */
export function withParams(path: string, current: Params, changes: Params): string {
  const next = new URLSearchParams()
  for (const [k, v] of Object.entries({ ...current, ...changes })) {
    if (v !== undefined && v !== '') next.set(k, v)
  }
  const qs = next.toString()
  return qs ? `${path}?${qs}` : path
}

export function Chip({ href, active, children }: { href: string; active?: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      scroll={false}
      className={`inline-flex h-9 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-3.5 text-[13px] font-semibold transition ${
        active ? 'border-ink bg-ink text-white' : 'border-line bg-card text-ink-2 hover:border-ink/30'
      }`}
      aria-current={active ? 'true' : undefined}
    >
      {children}
    </Link>
  )
}

export function ChipRow({ children }: { children: React.ReactNode }) {
  return (
    <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 scrollbar-none sm:-mx-6 sm:px-6">{children}</div>
  )
}

export async function StoreChips({ path, params, active }: { path: string; params: Params; active?: StoreSlug }) {
  const stores = await getShownStores()
  return (
    <ChipRow>
      <Chip href={withParams(path, params, { store: undefined, n: undefined })} active={!active}>All stores</Chip>
      {stores.map(s => (
        <Chip key={s.slug} href={withParams(path, params, { store: s.slug, n: undefined })} active={active === s.slug}>
          <StoreLogo slug={s.slug} size={18} className="-ml-1" />
          <StoreTitle slug={s.slug} />
        </Chip>
      ))}
    </ChipRow>
  )
}

export const SORT_LABELS: Record<Sort, string> = {
  best: 'Best deals first',
  recommended: 'Best to compare',
  saving: 'Biggest saving',
  discount: 'Biggest discount',
  drop: 'Biggest price drop',
  price: 'Lowest price',
  unit: 'Lowest price per kg / L',
  az: 'A – Z',
}

export function Toolbar({ path, params, total, sort, sorts, compare }: {
  path: string
  params: Params
  total: number
  sort: Sort
  sorts: Sort[]
  compare?: boolean
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="text-sm text-muted">
        <span className="font-bold text-ink tabular">{count(total)}</span> {total === 1 ? 'product' : 'products'}
      </p>
      <div className="flex items-center gap-2">
        {compare !== undefined && (
          <Link
            href={withParams(path, params, { compare: compare ? undefined : '1', n: undefined })}
            scroll={false}
            className={`inline-flex h-9 items-center gap-2 rounded-full border px-3 text-[13px] font-semibold ${
              compare ? 'border-save bg-save-soft text-save' : 'border-line bg-card text-ink-2'
            }`}
            role="switch"
            aria-checked={compare}
          >
            <span className={`relative h-4 w-7 rounded-full transition ${compare ? 'bg-save' : 'bg-line'}`}>
              <span className={`absolute top-0.5 h-3 w-3 rounded-full bg-white transition-all ${compare ? 'left-3.5' : 'left-0.5'}`} />
            </span>
            At 2+ stores
          </Link>
        )}
        <SortSelect value={sort} options={sorts.map(s => ({ value: s, label: SORT_LABELS[s] }))} />
      </div>
    </div>
  )
}

export function ShowMore({ path, params, shown, total, step = 36 }: {
  path: string
  params: Params
  shown: number
  total: number
  step?: number
}) {
  if (shown >= total) return null
  return (
    <div className="mt-8 flex flex-col items-center gap-2">
      <Link
        href={withParams(path, params, { n: String(shown + step) })}
        scroll={false}
        className="inline-flex h-11 items-center rounded-full bg-ink px-6 text-sm font-bold text-white hover:bg-ink-2"
      >
        Show {Math.min(step, total - shown)} more
      </Link>
      <p className="text-xs text-muted tabular">Showing {count(shown)} of {count(total)}</p>
    </div>
  )
}

export function pageSize(n: string | undefined, step = 36, max = 360): number {
  const v = Number(n)
  return Number.isFinite(v) && v > 0 ? Math.min(Math.ceil(v / step) * step, max) : step
}
