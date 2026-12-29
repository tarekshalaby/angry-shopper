'use client'

import { useRouter, useSearchParams } from 'next/navigation'
import { useState } from 'react'
import { SearchIcon, XIcon } from './icons'

export function SearchBox({ size = 'md', autoFocus = false, placeholder = 'Search for a product or brand' }: {
  size?: 'md' | 'lg'
  autoFocus?: boolean
  placeholder?: string
}) {
  const router = useRouter()
  const params = useSearchParams()
  const [q, setQ] = useState(params.get('q') ?? '')
  const big = size === 'lg'

  return (
    <form
      role="search"
      onSubmit={e => {
        e.preventDefault()
        const term = q.trim()
        if (term) router.push(`/search?q=${encodeURIComponent(term)}`)
      }}
      className={`flex w-full items-center rounded-full border-2 border-ink bg-white transition focus-within:shadow-[0_0_0_4px_rgba(255,74,28,0.18)] ${
        big ? 'h-14 pl-5 pr-1.5' : 'h-11 pl-4 pr-1'
      }`}
    >
      <SearchIcon size={big ? 22 : 18} className="shrink-0 text-muted" />
      <input
        type="search"
        name="q"
        value={q}
        onChange={e => setQ(e.target.value)}
        autoFocus={autoFocus}
        placeholder={placeholder}
        aria-label="Search products"
        enterKeyHint="search"
        className={`min-w-0 flex-1 bg-transparent px-3 outline-none placeholder:text-faint [&::-webkit-search-cancel-button]:hidden ${
          big ? 'text-lg' : 'text-[15px]'
        }`}
      />
      {q && (
        <button type="button" onClick={() => setQ('')} aria-label="Clear search" className="p-2 text-muted hover:text-ink">
          <XIcon size={16} />
        </button>
      )}
      <button
        type="submit"
        className={`shrink-0 rounded-full bg-angry font-bold text-white hover:bg-angry-dark ${
          big ? 'h-11 px-6 text-base' : 'h-9 px-4 text-sm'
        }`}
      >
        Search
      </button>
    </form>
  )
}
