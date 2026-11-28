'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useList } from '@/lib/list'
import { BagIcon, GridIcon, SearchIcon, StoreIcon, TagIcon } from './icons'

const TABS = [
  { href: '/', label: 'Deals', icon: TagIcon, match: (p: string) => p === '/' || p.startsWith('/deals') },
  { href: '/aisles', label: 'Aisles', icon: GridIcon, match: (p: string) => p.startsWith('/aisles') || p.startsWith('/p/') },
  { href: '/search', label: 'Search', icon: SearchIcon, match: (p: string) => p.startsWith('/search') },
  { href: '/stores', label: 'Stores', icon: StoreIcon, match: (p: string) => p.startsWith('/stores') },
  { href: '/list', label: 'My list', icon: BagIcon, match: (p: string) => p.startsWith('/list') },
]

function ListCount({ className = '' }: { className?: string }) {
  const list = useList()
  const n = list.reduce((sum, e) => sum + e.qty, 0)
  if (!n) return null
  return (
    <span className={`flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-angry px-1 text-[10px] font-extrabold text-white tabular ${className}`}>
      {n > 99 ? '99+' : n}
    </span>
  )
}

/** Bottom tab bar on phones. */
export function TabBar() {
  const pathname = usePathname()
  return (
    <nav aria-label="Main" className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-paper/95 backdrop-blur pb-safe md:hidden">
      <ul className="grid grid-cols-5">
        {TABS.map(t => {
          const active = t.match(pathname)
          const Icon = t.icon
          return (
            <li key={t.href}>
              <Link
                href={t.href}
                aria-current={active ? 'page' : undefined}
                className={`relative flex h-16 flex-col items-center justify-center gap-1 text-[11px] font-semibold ${active ? 'text-ink' : 'text-muted'}`}
              >
                <span className={`flex h-7 w-12 items-center justify-center rounded-full ${active ? 'bg-angry-soft text-angry-dark' : ''}`}>
                  <Icon size={21} strokeWidth={active ? 2.4 : 2} />
                </span>
                {t.label}
                {t.href === '/list' && <ListCount className="absolute right-[18%] top-1.5" />}
              </Link>
            </li>
          )
        })}
      </ul>
    </nav>
  )
}

/** Top navigation links on tablets and up. */
export function TopNav() {
  const pathname = usePathname()
  return (
    <nav aria-label="Main" className="hidden items-center gap-1 md:flex">
      {TABS.filter(t => t.href !== '/search').map(t => {
        const active = t.match(pathname)
        return (
          <Link
            key={t.href}
            href={t.href}
            aria-current={active ? 'page' : undefined}
            className={`relative flex h-10 items-center gap-2 rounded-full px-3.5 text-sm font-semibold transition ${
              active ? 'bg-ink text-white' : 'text-ink-2 hover:bg-line-2'
            }`}
          >
            {t.label}
            {t.href === '/list' && <ListCount />}
          </Link>
        )
      })}
    </nav>
  )
}
