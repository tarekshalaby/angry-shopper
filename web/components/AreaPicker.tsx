'use client'

import { useRouter } from 'next/navigation'
import { useEffect, useMemo, useRef, useState, useTransition } from 'react'
import { CheckIcon, ChevronDownIcon, LocateIcon, PinIcon, SearchIcon, XIcon } from './icons'

export type PickerNeighbourhood = { slug: string; name: string; name_ar: string | null; zone: string | null; lat: number; lon: number }

const COOKIE = 'area'
const ZONES: [string, string][] = [
  ['giza', 'Dokki, Mohandeseen & Giza'],
  ['central', 'Central Cairo'],
  ['north', 'North Cairo'],
  ['east', 'Heliopolis & Nasr City'],
  ['south', 'Maadi & south'],
  ['new-cairo', 'New Cairo & east'],
  ['west', 'Sheikh Zayed & October'],
]

function setArea(slug: string | null) {
  document.cookie = slug
    ? `${COOKIE}=${encodeURIComponent(slug)}; path=/; max-age=31536000; samesite=lax`
    : `${COOKIE}=; path=/; max-age=0; samesite=lax`
}

function distance(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const k = Math.cos(((a.lat + b.lat) / 2) * (Math.PI / 180))
  return Math.hypot(a.lat - b.lat, (a.lon - b.lon) * k)
}

/**
 * "Delivering to …": the shopper's neighbourhood decides which branch of each store counts, so
 * prices, the cheapest store and what's in stock match what they can actually order.
 * Saved in a cookie (the server renders with it); location is matched in the browser only.
 */
export function AreaPicker({ neighbourhoods, current }: { neighbourhoods: PickerNeighbourhood[]; current: string | null }) {
  const router = useRouter()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [locating, setLocating] = useState<'idle' | 'busy' | 'failed'>('idle')
  const [pending, startTransition] = useTransition()
  const dialog = useRef<HTMLDialogElement>(null)
  const chosen = neighbourhoods.find(n => n.slug === current) ?? null

  useEffect(() => {
    const d = dialog.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase()
    const match = (n: PickerNeighbourhood) => !q || n.name.toLowerCase().includes(q) || (n.name_ar ?? '').includes(query.trim())
    return ZONES.map(([zone, label]) => ({ zone, label, items: neighbourhoods.filter(n => n.zone === zone && match(n)) }))
      .filter(g => g.items.length)
  }, [neighbourhoods, query])

  function choose(slug: string | null) {
    setArea(slug)
    setOpen(false)
    setQuery('')
    startTransition(() => router.refresh())
  }

  function locate() {
    if (!('geolocation' in navigator)) return setLocating('failed')
    setLocating('busy')
    navigator.geolocation.getCurrentPosition(
      pos => {
        const here = { lat: pos.coords.latitude, lon: pos.coords.longitude }
        const nearest = [...neighbourhoods].sort((a, b) => distance(a, here) - distance(b, here))[0]
        setLocating('idle')
        // Further than ~15 km from every neighbourhood we list: probably outside Greater Cairo.
        if (!nearest || distance(nearest, here) > 0.14) return setLocating('failed')
        choose(nearest.slug)
      },
      () => setLocating('failed'),
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 600_000 },
    )
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`inline-flex max-w-[44vw] items-center gap-1.5 rounded-full bg-card py-1.5 pl-2 pr-2.5 text-xs font-bold ring-1 ring-line hover:ring-ink/30 sm:max-w-none ${pending ? 'opacity-60' : ''}`}
        aria-haspopup="dialog"
      >
        <PinIcon size={15} className="shrink-0 text-angry" />
        <span className="truncate">{chosen ? chosen.name : 'All of Cairo'}</span>
        <ChevronDownIcon size={14} className="shrink-0 text-muted" />
      </button>

      <dialog
        ref={dialog}
        onClose={() => setOpen(false)}
        onClick={e => { if (e.target === dialog.current) setOpen(false) }}
        className="m-auto w-[min(92vw,28rem)] max-h-[85vh] overflow-hidden rounded-card bg-paper p-0 text-ink shadow-2xl backdrop:bg-ink/40"
      >
        <div className="flex max-h-[85vh] flex-col">
          <div className="border-b border-line p-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="font-display text-xl font-extrabold tracking-tight">Where do you shop?</h2>
                <p className="mt-0.5 text-sm text-muted">
                  Each store delivers from its nearest branch, and branches stock different things. Pick your area to see
                  what you can actually order.
                </p>
              </div>
              <button type="button" onClick={() => setOpen(false)} aria-label="Close" className="rounded-full p-1 text-muted hover:text-ink">
                <XIcon size={20} />
              </button>
            </div>
            <button
              type="button"
              onClick={locate}
              disabled={locating === 'busy'}
              className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-ink px-3 py-2.5 text-sm font-bold text-white disabled:opacity-60"
            >
              <LocateIcon size={17} />
              {locating === 'busy' ? 'Finding you…' : 'Use my location'}
            </button>
            {locating === 'failed' && (
              <p className="mt-2 text-xs text-up">Couldn&apos;t match your location to an area we cover. Pick one below.</p>
            )}
            <label className="mt-3 flex items-center gap-2 rounded-xl bg-card px-3 py-2 ring-1 ring-line focus-within:ring-ink/40">
              <SearchIcon size={16} className="text-muted" />
              <input
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Search areas, e.g. Maadi"
                className="w-full bg-transparent text-sm outline-none placeholder:text-faint"
              />
            </label>
          </div>
          <div className="overflow-y-auto p-2">
            {!query && (
              <AreaOption label="All of Cairo" hint="Everything any branch has" active={!chosen} onClick={() => choose(null)} />
            )}
            {groups.map(g => (
              <div key={g.zone} className="mt-2">
                <p className="px-3 pb-1 pt-2 text-[11px] font-bold uppercase tracking-wider text-faint">{g.label}</p>
                {g.items.map(n => (
                  <AreaOption key={n.slug} label={n.name} hint={n.name_ar ?? undefined} active={n.slug === current} onClick={() => choose(n.slug)} />
                ))}
              </div>
            ))}
            {!groups.length && <p className="p-4 text-sm text-muted">No area matches “{query}”. We cover Greater Cairo for now.</p>}
          </div>
        </div>
      </dialog>
    </>
  )
}

function AreaOption({ label, hint, active, onClick }: { label: string; hint?: string; active: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2.5 text-left text-sm hover:bg-card ${active ? 'bg-card font-bold' : ''}`}
    >
      <span>
        {label}
        {hint && <span className="ml-2 text-xs text-faint" dir="auto">{hint}</span>}
      </span>
      {active && <CheckIcon size={16} className="text-save" />}
    </button>
  )
}
