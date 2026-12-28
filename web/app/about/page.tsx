import type { Metadata } from 'next'
import Link from 'next/link'
import { Container } from '@/components/Layout'
import { LogoMark } from '@/components/Logo'
import { getOverview } from '@/lib/catalog'
import { checked, count, lastRead } from '@/lib/format'
import { STORES } from '@/lib/stores'
import { StoreLogo, StoreTitle } from '@/components/StoreBadge'

export const dynamic = 'force-dynamic'

export const metadata: Metadata = {
  title: 'How it works',
  description: 'Where our prices come from, how we match products across stores, and how we define a deal.',
}

const FAQ = [
  {
    q: 'Where do the prices come from?',
    a: 'From each store’s own online shop or app. Every morning and evening we read the price of every product they list there. A store we can’t read right now is marked in the list above.',
  },
  {
    q: 'How do you know it’s the same product at two stores?',
    a: 'Mostly by barcode: most packaged products carry the same barcode wherever they’re sold. Where a store doesn’t publish barcodes (Metro), we match on brand, name and pack size, and only when they agree closely. Loose produce sold by weight isn’t compared, because stores price it differently (per kilo vs per piece).',
  },
  {
    q: 'What counts as a deal?',
    a: '“Cheaper elsewhere” means the identical product costs at least 5% less at one store than at another. “On sale” is a store’s own promotion. We drop discounts that look like data errors, such as “was” prices quoted per kilo on items sold by the piece. “Price drops” are cuts we saw ourselves in the last seven days.',
  },
  {
    q: 'Why is a store missing?',
    a: 'If we can’t read a store’s prices for three days, we take it off the site instead of showing you old ones. It comes back by itself as soon as we can read its prices again.',
  },
  {
    q: 'Why is a price different in the branch?',
    a: 'Online and branch prices aren’t always the same, and stores change prices during the day. Treat our numbers as a guide and check before you pay.',
  },
  {
    q: 'Is my shopping list private?',
    a: 'Yes. It lives only in your browser on this device. There are no accounts, and we don’t see your list unless you share the link.',
  },
  {
    q: 'Are you paid by any store?',
    a: 'No. The Angry Shopper isn’t affiliated with any supermarket, and nobody pays to be listed or ranked.',
  },
]

export default async function AboutPage() {
  const overview = await getOverview()
  const hidden = overview.hidden ?? {}
  return (
    <Container className="max-w-3xl pt-8 sm:pt-12">
      <LogoMark size={56} />
      <h1 className="mt-4 font-display text-4xl font-extrabold tracking-tight sm:text-5xl">Why we&apos;re angry</h1>
      <p className="mt-4 text-lg text-ink-2">
        Grocery prices in Cairo change constantly, and the same bottle of oil can cost a lot more at one supermarket
        than at the one next door. Nobody has time to check every store’s app before every shop, so we do it for you.
      </p>
      <dl className="mt-6 grid grid-cols-3 gap-2">
        {[
          { v: count(overview.offers), l: 'prices checked' },
          { v: count(overview.compare), l: 'items compared' },
          { v: checked(overview.checked_at), l: 'last checked' },
        ].map(x => (
          <div key={x.l} className="rounded-2xl bg-card p-3 ring-1 ring-line">
            <dd className="font-display text-xl font-extrabold tabular sm:text-2xl">{x.v}</dd>
            <dt className="text-xs text-muted">{x.l}</dt>
          </div>
        ))}
      </dl>

      <h2 className="mt-10 font-display text-2xl font-extrabold">The stores</h2>
      <ul className="mt-3 space-y-2">
        {STORES.map(s => (
          <li key={s.slug} className="flex items-center gap-2 text-sm">
            <StoreLogo slug={s.slug} size={24} />
            <Link href={`/stores/${s.slug}`} className="shrink-0 font-bold hover:underline"><StoreTitle slug={s.slug} /></Link>
            <span className="text-muted">
              {s.blurb}
              {s.slug in hidden && ` Not shown right now: we last read its prices ${lastRead(hidden[s.slug])}.`}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-muted">
        Rabbit isn&apos;t included yet: its prices aren&apos;t published in a way we can read reliably.
      </p>
      <p className="mt-2 text-sm text-muted">
        Do you run one of these shops? Here is <Link href="/bot" className="underline">what our bot does</Link>.
      </p>

      <h2 className="mt-10 font-display text-2xl font-extrabold">Questions</h2>
      <div className="mt-3 divide-y divide-line rounded-card border border-line bg-card">
        {FAQ.map(f => (
          <details key={f.q} className="group p-4 [&_summary::-webkit-details-marker]:hidden">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-bold">
              {f.q}
              <span className="text-xl text-muted transition group-open:rotate-45">+</span>
            </summary>
            <p className="mt-2 text-sm leading-relaxed text-ink-2">{f.a}</p>
          </details>
        ))}
      </div>
    </Container>
  )
}
