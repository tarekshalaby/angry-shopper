'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useEffect, useMemo, useState } from 'react'
import { aisleLook } from '@/lib/aisles'
import { egp, price } from '@/lib/format'
import { clearList, replaceList, setQty, useList, removeFromList, type ListEntry } from '@/lib/list'
import { STORES, type StoreSlug } from '@/lib/stores'
import { MinusIcon, PlusIcon, TrashIcon, WhatsAppIcon } from './icons'
import { ProductImage } from './ProductImage'
import { StoreLogo, StoreTitle } from './StoreBadge'

type ApiItem = {
  num: number
  slug: string
  title: string
  image_url: string | null
  size_label: string | null
  aisle: string
  best_vendor: StoreSlug
  offers: { vendor: StoreSlug; price: number; num: number }[]
}

type Line = { entry: ListEntry; item?: ApiItem }

function useItems(nums: number[]) {
  const key = nums.join(',')
  const [state, setState] = useState<{ key: string; items: ApiItem[] }>({ key: '', items: [] })
  useEffect(() => {
    if (!key) return
    let alive = true
    fetch(`/api/items?nums=${key}`)
      .then(r => r.json() as Promise<{ items?: ApiItem[] }>)
      .then(d => alive && setState({ key, items: d.items ?? [] }))
      .catch(() => alive && setState({ key, items: [] }))
    return () => { alive = false }
  }, [key])
  return { items: state.items, loading: !!key && state.key !== key }
}

export function ListView() {
  const list = useList()
  const params = useSearchParams()
  const shared = params.get('items')
  const { items, loading } = useItems(list.map(e => e.num))

  const lines: Line[] = list.map(entry => ({
    entry,
    item: items.find(i => i.num === entry.num || i.offers.some(o => o.num === entry.num)),
  }))

  const plan = useMemo(() => {
    const priced = lines.filter(l => l.item && l.item.offers.length)
    const perStore = STORES.map(s => {
      let total = 0
      let missing = 0
      for (const l of priced) {
        const o = l.item!.offers.find(x => x.vendor === s.slug)
        if (o) total += o.price * l.entry.qty
        else missing += 1
      }
      return { store: s, total, missing, has: priced.length - missing }
    }).filter(s => s.has > 0)
      .sort((a, b) => a.missing - b.missing || a.total - b.total)

    const split = new Map<StoreSlug, { total: number; lines: Line[] }>()
    let splitTotal = 0
    for (const l of priced) {
      const best = [...l.item!.offers].sort((a, b) => a.price - b.price)[0]
      const g = split.get(best.vendor) ?? { total: 0, lines: [] }
      g.total += best.price * l.entry.qty
      g.lines.push(l)
      split.set(best.vendor, g)
      splitTotal += best.price * l.entry.qty
    }
    const complete = perStore.filter(s => s.missing === 0)
    const worst = complete.length ? complete[complete.length - 1] : null
    return { priced: priced.length, perStore, split: [...split.entries()].sort((a, b) => b[1].total - a[1].total), splitTotal, complete, worst }
  }, [lines])

  if (shared && !list.length) return <ImportShared nums={shared} />

  if (!list.length) {
    return (
      <div className="rounded-card border border-dashed border-line bg-card px-6 py-14 text-center">
        <div className="text-5xl">🛒</div>
        <h2 className="mt-3 font-display text-2xl font-extrabold">Your list is empty</h2>
        <p className="mx-auto mt-2 max-w-sm text-sm text-muted">
          Tap the <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-ink align-middle text-white"><PlusIcon size={12} strokeWidth={3} /></span> on any product.
          We&apos;ll work out which store is cheapest for your whole shop.
        </p>
        <div className="mt-5 flex justify-center gap-2">
          <Link href="/" className="rounded-full bg-ink px-5 py-2.5 text-sm font-bold text-white">Browse deals</Link>
          <Link href="/aisles" className="rounded-full border border-line px-5 py-2.5 text-sm font-bold">Browse aisles</Link>
        </div>
      </div>
    )
  }

  const units = list.reduce((s, e) => s + e.qty, 0)
  const shareUrl = typeof window === 'undefined' ? '' : `${window.location.origin}/list?items=${list.map(e => `${e.num}x${e.qty}`).join(',')}`
  const shareText = `My shopping list on The Angry Shopper (${units} items): ${shareUrl}`

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] lg:items-start">
      <section aria-label="Items" className="min-w-0">
        <div className="mb-3 flex items-center justify-between">
          <p className="text-sm text-muted"><b className="text-ink">{list.length}</b> products · {units} items</p>
          <button
            type="button"
            onClick={() => { if (confirm('Clear your whole list?')) clearList() }}
            className="flex items-center gap-1 text-sm font-semibold text-muted hover:text-up"
          >
            <TrashIcon size={15} /> Clear
          </button>
        </div>
        <ul className="divide-y divide-line-2 overflow-hidden rounded-card border border-line bg-card">
          {lines.map(({ entry, item }) => {
            const offers = item ? [...item.offers].sort((a, b) => a.price - b.price) : []
            const best = offers[0]
            return (
              <li key={entry.num} className="flex gap-3 p-3">
                <Link href={`/p/${entry.num}/${entry.slug}`} className="h-16 w-16 shrink-0 rounded-xl bg-white p-1 ring-1 ring-line-2">
                  <ProductImage src={entry.image} alt={entry.title} fallback={aisleLook(item?.aisle).emoji} />
                </Link>
                <div className="min-w-0 flex-1">
                  <Link href={`/p/${entry.num}/${entry.slug}`} className="line-clamp-2 text-sm font-semibold leading-snug hover:underline">{entry.title}</Link>
                  {best ? (
                    <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                      <span className="flex items-center gap-1 font-bold">
                        <StoreLogo slug={best.vendor} size={16} /> <StoreTitle slug={best.vendor} /> {price(best.price)}
                      </span>
                      {offers.slice(1, 4).map(o => (
                        <span key={o.vendor} className="flex items-center gap-1 text-muted tabular">
                          <StoreLogo slug={o.vendor} size={14} /> {price(o.price)}
                        </span>
                      ))}
                    </p>
                  ) : (
                    <p className="mt-1 text-xs text-muted">{loading ? 'Checking prices…' : 'Not available right now'}</p>
                  )}
                </div>
                <div className="flex flex-col items-end justify-between gap-2">
                  <div className="flex items-center rounded-full border border-line">
                    <button type="button" aria-label="One less" onClick={() => setQty(entry.num, entry.qty - 1)} className="flex h-8 w-8 items-center justify-center text-ink-2">
                      {entry.qty === 1 ? <TrashIcon size={14} /> : <MinusIcon size={14} />}
                    </button>
                    <span className="w-5 text-center text-sm font-bold tabular">{entry.qty}</span>
                    <button type="button" aria-label="One more" onClick={() => setQty(entry.num, entry.qty + 1)} className="flex h-8 w-8 items-center justify-center text-ink-2">
                      <PlusIcon size={14} />
                    </button>
                  </div>
                  {best && <p className="font-display text-base font-extrabold tabular">{price(Math.round(best.price * entry.qty * 100) / 100)}</p>}
                </div>
              </li>
            )
          })}
        </ul>
        <button
          type="button"
          onClick={() => lines.filter(l => !l.item && !loading).forEach(l => removeFromList(l.entry.num))}
          className={`mt-2 text-xs text-muted underline ${lines.some(l => !l.item) && !loading ? '' : 'hidden'}`}
        >
          Remove unavailable items
        </button>
      </section>

      <aside className="space-y-4 lg:sticky lg:top-24">
        <section className="rounded-card border-2 border-ink bg-card p-5">
          <h2 className="font-display text-xl font-extrabold">Cheapest way to buy it</h2>
          {loading && !plan.priced ? (
            <p className="mt-3 text-sm text-muted">Checking today&apos;s prices…</p>
          ) : (
            <>
              <div className="mt-4 rounded-2xl bg-save-soft p-4">
                <p className="text-xs font-bold uppercase tracking-wide text-save">Buy each item where it&apos;s cheapest</p>
                <p className="mt-1 font-display text-4xl font-extrabold tabular">EGP {price(Math.round(plan.splitTotal * 100) / 100)}</p>
                {plan.worst && plan.worst.total - plan.splitTotal >= 1 && (
                  <p className="mt-1 text-sm font-semibold text-save">
                    {egp(plan.worst.total - plan.splitTotal)} EGP less than buying it all at <StoreTitle slug={plan.worst.store.slug} />
                  </p>
                )}
                <ul className="mt-3 space-y-1.5">
                  {plan.split.map(([vendor, g]) => (
                    <li key={vendor} className="flex items-center justify-between text-sm">
                      <span className="flex items-center gap-2 font-semibold"><StoreLogo slug={vendor} size={20} /> <span><StoreTitle slug={vendor} /></span></span>
                      <span className="text-muted tabular">{g.lines.length} {g.lines.length === 1 ? 'item' : 'items'} · EGP {price(Math.round(g.total * 100) / 100)}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <h3 className="mt-5 text-sm font-bold">Or everything from one store</h3>
              {plan.complete.length ? (
                <ul className="mt-2 space-y-2.5">
                  {plan.complete.map((s, i) => {
                    const max = Math.max(...plan.complete.map(x => x.total))
                    const extra = s.total - plan.complete[0].total
                    return (
                      <li key={s.store.slug}>
                        <div className="flex items-center justify-between gap-2 text-sm">
                          <span className="flex min-w-0 items-center gap-2 font-semibold">
                            <StoreLogo slug={s.store.slug} size={20} />
                            <span className="truncate"><StoreTitle slug={s.store.slug} /></span>
                            {i === 0 && <span className="shrink-0 rounded-full bg-ink px-2 py-0.5 text-[10px] font-extrabold uppercase text-white">Best</span>}
                          </span>
                          <span className="shrink-0 text-right tabular">
                            <b>EGP {price(Math.round(s.total * 100) / 100)}</b>
                            {extra >= 0.5 && <span className="ml-1.5 text-xs font-semibold text-up">+{egp(extra)}</span>}
                          </span>
                        </div>
                        <span className="mt-1 block h-2 overflow-hidden rounded-full bg-line-2">
                          <span className="block h-full rounded-full" style={{ width: `${(s.total / max) * 100}%`, background: s.store.color }} />
                        </span>
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <p className="mt-2 text-sm text-muted">No single store sells everything on your list. Splitting your shop is the only way.</p>
              )}
              {plan.perStore.some(s => s.missing) && (
                <ul className="mt-3 space-y-1 border-t border-dashed border-line pt-3">
                  {plan.perStore.filter(s => s.missing).map(s => (
                    <li key={s.store.slug} className="flex items-center justify-between text-xs text-muted">
                      <span className="flex items-center gap-2"><StoreLogo slug={s.store.slug} size={16} /> <span><StoreTitle slug={s.store.slug} /></span></span>
                      <span>missing {s.missing} of {plan.priced}</span>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>

        <a
          href={`https://wa.me/?text=${encodeURIComponent(shareText)}`}
          target="_blank"
          rel="noopener noreferrer"
          className="flex h-12 items-center justify-center gap-2 rounded-full bg-[#25d366] text-sm font-bold text-white hover:brightness-95"
        >
          <WhatsAppIcon size={18} /> Send this list on WhatsApp
        </a>
        <p className="text-xs text-faint">Your list is saved on this device only. Prices refresh twice a day.</p>
      </aside>
    </div>
  )
}

function ImportShared({ nums }: { nums: string }) {
  const parsed = nums.split(',').map(s => {
    const [n, q] = s.split('x').map(Number)
    return { num: n, qty: Number.isInteger(q) && q > 0 ? Math.min(q, 99) : 1 }
  }).filter(e => Number.isInteger(e.num) && e.num > 0).slice(0, 100)
  const { items, loading } = useItems(parsed.map(e => e.num))

  return (
    <div className="rounded-card border border-line bg-card p-6 text-center">
      <div className="text-5xl">📨</div>
      <h2 className="mt-3 font-display text-2xl font-extrabold">Someone shared a list with you</h2>
      <p className="mt-1 text-sm text-muted">{loading ? 'Loading…' : `${items.length} products`}</p>
      <button
        type="button"
        disabled={loading || !items.length}
        onClick={() => replaceList(parsed.flatMap(e => {
          const item = items.find(i => i.num === e.num || i.offers.some(o => o.num === e.num))
          return item ? [{ num: item.num, qty: e.qty, title: item.title, slug: item.slug, image: item.image_url }] : []
        }))}
        className="mt-5 rounded-full bg-ink px-6 py-3 text-sm font-bold text-white disabled:opacity-40"
      >
        Use this list
      </button>
    </div>
  )
}
