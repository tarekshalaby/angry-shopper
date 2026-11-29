import Link from 'next/link'
import { store } from '@/lib/stores'

/** The store's own logo mark in a rounded tile: the quickest way to tell stores apart. */
export function StoreLogo({ slug, size = 20, className = '' }: { slug: string; size?: number; className?: string }) {
  const s = store(slug)
  if (!s.logo) {
    return (
      <span
        className={`inline-grid shrink-0 place-items-center rounded-[28%] text-[9px] font-bold text-white ${className}`}
        style={{ width: size, height: size, background: s.color }}
        aria-hidden
      >
        {s.short}
      </span>
    )
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={s.logo}
      alt=""
      width={size}
      height={size}
      className={`inline-block shrink-0 rounded-[28%] ring-1 ring-black/10 ${className}`}
      style={{ width: size, height: size }}
      aria-hidden
    />
  )
}

/**
 * The store's name as text. A store whose prices come from somewhere else (Carrefour, from its Talabat
 * listing) gets a quiet "(via talabat)" after the name: light, faded and slightly smaller, so it's clear
 * without competing with the name. Big headings pass a smaller `viaSize`.
 */
export function StoreTitle({ slug, viaSize = 'text-[0.85em]' }: { slug: string; viaSize?: string }) {
  const s = store(slug)
  if (!s.via) return <>{s.name}</>
  return (
    <>
      {s.name}{' '}
      {/* The space sits outside the span so a narrow tile can wrap "(via talabat)" onto its own line. */}
      <span className={`whitespace-nowrap font-sans font-light tracking-normal opacity-60 ${viaSize}`}>
        {'(via '}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={s.via.mark} alt={s.via.name} className="inline-block h-[0.72em] w-auto align-baseline" />
        {')'}
      </span>
    </>
  )
}

/** Logo + name, in plain text colour. */
export function StoreName({ slug, size = 16, className = '' }: { slug: string; size?: number; className?: string }) {
  return (
    <span className={`inline-flex min-w-0 items-center gap-1.5 font-semibold text-ink ${className}`}>
      <StoreLogo slug={slug} size={size} />
      {/* No truncation: in a narrow column "(via talabat)" wraps under the name instead of becoming "…". */}
      <span className="min-w-0 leading-tight"><StoreTitle slug={slug} /></span>
    </span>
  )
}

export function StorePill({ slug, size = 'md', href }: { slug: string; size?: 'sm' | 'md'; href?: string }) {
  const s = store(slug)
  const cls = `inline-flex items-center gap-1.5 rounded-full border border-line bg-card font-semibold whitespace-nowrap text-ink ${
    size === 'sm' ? 'py-0.5 pl-0.5 pr-2 text-[11px]' : 'py-1 pl-1 pr-2.5 text-xs'
  }`
  const body = (
    <>
      <StoreLogo slug={slug} size={size === 'sm' ? 16 : 20} />
      <StoreTitle slug={s.slug} />
    </>
  )
  return href ? (
    <Link href={href} className={`${cls} hover:border-ink/30`}>{body}</Link>
  ) : (
    <span className={cls}>{body}</span>
  )
}
