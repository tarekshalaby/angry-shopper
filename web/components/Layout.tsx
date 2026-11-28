import Link from 'next/link'
import type { Deal, Item } from '@/lib/item'
import type { StoreSlug } from '@/lib/stores'
import { ArrowRightIcon } from './icons'
import { ItemTile } from './ItemTile'

export function SectionHeader({ title, subtitle, href, cta = 'See all', icon }: {
  title: string
  subtitle?: React.ReactNode
  href?: string
  cta?: string
  icon?: React.ReactNode
}) {
  return (
    <div className="mb-3 flex items-end justify-between gap-4">
      <div className="min-w-0">
        <h2 className="flex items-center gap-2 font-display text-xl font-extrabold tracking-tight sm:text-2xl">
          {icon}
          {title}
        </h2>
        {subtitle && <p className="mt-0.5 text-sm text-muted">{subtitle}</p>}
      </div>
      {href && (
        <Link href={href} className="flex shrink-0 items-center gap-1 text-sm font-bold text-ink hover:text-angry">
          {cta} <ArrowRightIcon size={16} />
        </Link>
      )}
    </div>
  )
}

/** Horizontally scrolling row of tiles. */
export function Shelf({ items, focus, emphasis, ...header }: {
  items: Item[]
  focus?: StoreSlug
  emphasis?: Deal
} & Parameters<typeof SectionHeader>[0]) {
  if (!items.length) return null
  return (
    <section>
      <SectionHeader {...header} />
      <div className="-mx-4 flex snap-x snap-mandatory gap-3 overflow-x-auto px-4 pb-2 scrollbar-none sm:-mx-6 sm:px-6">
        {items.map(item => (
          <div key={item.key} className="w-[44vw] max-w-[200px] shrink-0 snap-start sm:w-[200px]">
            <ItemTile item={item} focus={focus} emphasis={emphasis} />
          </div>
        ))}
      </div>
    </section>
  )
}

export function Grid({ items, focus, emphasis }: { items: Item[]; focus?: StoreSlug; emphasis?: Deal }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
      {items.map(item => <ItemTile key={item.key} item={item} focus={focus} emphasis={emphasis} />)}
    </div>
  )
}

export function Container({ children, className = '' }: { children: React.ReactNode; className?: string }) {
  return <div className={`mx-auto w-full max-w-7xl px-4 sm:px-6 ${className}`}>{children}</div>
}

export function Breadcrumbs({ trail }: { trail: { label: string; href?: string }[] }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-3 flex flex-wrap items-center gap-1 text-xs text-muted">
      {trail.map((t, i) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && <span className="text-faint">/</span>}
          {t.href ? <Link href={t.href} className="hover:text-ink hover:underline">{t.label}</Link> : <span className="text-ink-2">{t.label}</span>}
        </span>
      ))}
    </nav>
  )
}

export function EmptyState({ emoji, title, children }: { emoji: string; title: string; children?: React.ReactNode }) {
  return (
    <div className="rounded-card border border-dashed border-line bg-card px-6 py-14 text-center">
      <div className="text-5xl">{emoji}</div>
      <h3 className="mt-3 font-display text-xl font-extrabold">{title}</h3>
      {children && <div className="mx-auto mt-2 max-w-md text-sm text-muted">{children}</div>}
    </div>
  )
}
