import { aisleLook } from '@/lib/aisles'
import { count } from '@/lib/format'
import type { Aisle } from '@/lib/item'
import { Chip, ChipRow } from './Filters'
import { Breadcrumbs } from './Layout'

export function AisleHeader({ aisle, shelf }: { aisle: Aisle; shelf?: string }) {
  const look = aisleLook(aisle.slug)
  const current = aisle.shelves.find(s => s.slug === shelf)
  return (
    <div>
      <Breadcrumbs
        trail={[
          { label: 'Aisles', href: '/aisles' },
          current ? { label: aisle.label, href: `/aisles/${aisle.slug}` } : { label: aisle.label },
          ...(current ? [{ label: current.label }] : []),
        ]}
      />
      <div className="flex items-center gap-3">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl text-3xl" style={{ background: look.tint }}>
          {look.emoji}
        </span>
        <div>
          <h1 className="font-display text-2xl font-extrabold leading-tight tracking-tight sm:text-4xl">
            {current?.label ?? aisle.label}
          </h1>
          <p className="text-sm text-muted tabular">
            {current ? `${count(current.count)} products` : `${count(aisle.total)} products · ${count(aisle.compare)} at 2+ stores`}
          </p>
        </div>
      </div>
      <div className="mt-4">
        <ChipRow>
          <Chip href={`/aisles/${aisle.slug}`} active={!shelf}>Everything</Chip>
          {aisle.shelves.map(s => (
            <Chip key={s.slug} href={`/aisles/${aisle.slug}/${s.slug}`} active={s.slug === shelf}>{s.label}</Chip>
          ))}
        </ChipRow>
      </div>
    </div>
  )
}
