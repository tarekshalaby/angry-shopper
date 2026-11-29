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

/** Logo + name, in plain text colour. */
export function StoreName({ slug, size = 16, className = '' }: { slug: string; size?: number; className?: string }) {
  return (
    <span className={`inline-flex min-w-0 items-center gap-1.5 font-semibold text-ink ${className}`}>
      <StoreLogo slug={slug} size={size} />
      <span className="truncate">{store(slug).name}</span>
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
      {s.name}
    </>
  )
  return href ? (
    <Link href={href} className={`${cls} hover:border-ink/30`}>{body}</Link>
  ) : (
    <span className={cls}>{body}</span>
  )
}
