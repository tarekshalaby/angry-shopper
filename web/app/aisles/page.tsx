import type { Metadata } from 'next'
import Link from 'next/link'
import { Container } from '@/components/Layout'
import { aisleLook } from '@/lib/aisles'
import { getOverview, getShownStores } from '@/lib/catalog'
import { count, inWords } from '@/lib/format'

export const dynamic = 'force-dynamic'

export const metadata: Metadata = {
  title: 'All aisles',
  description: 'Browse grocery prices by aisle and shelf across Hyper One, Seoudi, Spinneys, Metro and Gourmet.',
}

export default async function AislesPage() {
  const [{ taxonomy }, shown] = await Promise.all([getOverview(), getShownStores()])

  return (
    <Container className="pt-6 sm:pt-10">
      <h1 className="font-display text-3xl font-extrabold tracking-tight sm:text-4xl">All aisles</h1>
      <p className="mt-1 text-sm text-muted sm:text-base">Every product from all {inWords(shown.length)} stores, sorted onto the same shelves.</p>

      <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {taxonomy.map(a => {
          const look = aisleLook(a.slug)
          return (
            <section key={a.slug} className="rounded-card border border-line bg-card p-4">
              <Link href={`/aisles/${a.slug}`} className="group flex items-center gap-3">
                <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl text-3xl" style={{ background: look.tint }}>
                  {look.emoji}
                </span>
                <span className="min-w-0">
                  <span className="block font-display text-lg font-extrabold leading-tight group-hover:underline">{a.label}</span>
                  <span className="text-xs text-muted tabular">{count(a.total)} products · {count(a.compare)} at 2+ stores</span>
                </span>
              </Link>
              <ul className="mt-3 flex flex-wrap gap-1.5">
                {a.shelves.map(s => (
                  <li key={s.slug}>
                    <Link
                      href={`/aisles/${a.slug}/${s.slug}`}
                      className="inline-flex items-center gap-1 rounded-full bg-line-2 px-2.5 py-1 text-xs font-semibold text-ink-2 hover:bg-ink hover:text-white"
                    >
                      {s.label}
                      <span className="text-faint tabular">{count(s.count)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )
        })}
      </div>
    </Container>
  )
}
