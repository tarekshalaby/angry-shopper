export type StoreSlug = 'gourmet' | 'hyperone' | 'seoudi' | 'spinneys' | 'metro'

export type Store = {
  slug: StoreSlug
  name: string
  short: string
  color: string     // brand-ish colour, used for text and dots
  tint: string      // light background
  site: string
  blurb: string
}

export const STORES: Store[] = [
  {
    slug: 'hyperone', name: 'Hyper One', short: 'H1', color: '#0e7490', tint: '#ecfeff',
    site: 'hyperone.com.eg',
    blurb: 'Big-box hypermarket in Sheikh Zayed with its own Top Value range.',
  },
  {
    slug: 'seoudi', name: 'Seoudi', short: 'SE', color: '#c2410c', tint: '#fff7ed',
    site: 'seoudisupermarket.com',
    blurb: 'Cairo supermarket chain with the biggest online catalogue of the five.',
  },
  {
    slug: 'spinneys', name: 'Spinneys', short: 'SP', color: '#be123c', tint: '#fff1f2',
    site: 'spinneys-egypt.com',
    blurb: 'Supermarket chain with a wide mix of local and imported brands.',
  },
  {
    slug: 'metro', name: 'Metro', short: 'ME', color: '#1d4ed8', tint: '#eff6ff',
    site: 'metro-markets.com',
    blurb: 'Neighbourhood supermarket chain across Cairo and Giza.',
  },
  {
    slug: 'gourmet', name: 'Gourmet', short: 'GO', color: '#15803d', tint: '#f0fdf4',
    site: 'gourmetegypt.com',
    blurb: 'Premium grocer with in-house bakery, deli and imported specialities.',
  },
]

export const STORE_BY_SLUG = Object.fromEntries(STORES.map(s => [s.slug, s])) as Record<StoreSlug, Store>

export function store(slug: string): Store {
  return STORE_BY_SLUG[slug as StoreSlug] ?? {
    slug: slug as StoreSlug, name: slug, short: slug.slice(0, 2).toUpperCase(),
    color: '#525252', tint: '#f5f5f5', site: '', blurb: '',
  }
}

export function isStore(slug: string | undefined | null): slug is StoreSlug {
  return !!slug && slug in STORE_BY_SLUG
}
