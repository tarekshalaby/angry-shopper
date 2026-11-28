'use client'

import { usePathname, useRouter, useSearchParams } from 'next/navigation'

export function SortSelect({ value, options }: { value: string; options: { value: string; label: string }[] }) {
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()

  return (
    <label className="relative inline-flex h-9 items-center rounded-full border border-line bg-card pl-3 pr-8 text-[13px] font-semibold text-ink-2">
      <span className="sr-only">Sort by</span>
      <select
        value={value}
        onChange={e => {
          const next = new URLSearchParams(params.toString())
          next.set('sort', e.target.value)
          next.delete('n')
          router.push(`${pathname}?${next.toString()}`, { scroll: false })
        }}
        className="appearance-none bg-transparent pr-1 outline-none"
      >
        {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <svg className="pointer-events-none absolute right-3" width="12" height="12" viewBox="0 0 12 12" aria-hidden>
        <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      </svg>
    </label>
  )
}
