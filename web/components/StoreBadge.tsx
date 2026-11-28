import Link from 'next/link'
import { store } from '@/lib/stores'

export function StoreDot({ slug, size = 8 }: { slug: string; size?: number }) {
  return (
    <span
      className="inline-block shrink-0 rounded-full"
      style={{ width: size, height: size, background: store(slug).color }}
      aria-hidden
    />
  )
}

export function StoreName({ slug, className = '' }: { slug: string; className?: string }) {
  return (
    <span className={`font-semibold ${className}`} style={{ color: store(slug).color }}>
      {store(slug).name}
    </span>
  )
}

export function StorePill({ slug, size = 'md', href }: { slug: string; size?: 'sm' | 'md'; href?: string }) {
  const s = store(slug)
  const cls = `inline-flex items-center gap-1.5 rounded-full font-semibold whitespace-nowrap ${
    size === 'sm' ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs'
  }`
  const body = (
    <>
      <StoreDot slug={slug} size={size === 'sm' ? 6 : 7} />
      {s.name}
    </>
  )
  return href ? (
    <Link href={href} className={`${cls} hover:brightness-95`} style={{ background: s.tint, color: s.color }}>{body}</Link>
  ) : (
    <span className={cls} style={{ background: s.tint, color: s.color }}>{body}</span>
  )
}
