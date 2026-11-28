'use client'

import { usePathname } from 'next/navigation'
import { SearchBar } from './SearchBar'

/** Renders the search bar in the header on every page EXCEPT the homepage,
 *  which has its own prominent hero search bar. */
export function HeaderSearch() {
  const pathname = usePathname()
  if (pathname === '/') return null
  return <SearchBar />
}
