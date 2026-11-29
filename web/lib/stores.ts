export type StoreSlug = 'gourmet' | 'hyperone' | 'seoudi' | 'spinneys' | 'metro' | 'talabat' | 'breadfast' | 'carrefour' | 'oscar'

export type Store = {
  slug: StoreSlug
  name: string
  short: string
  color: string     // brand colour: chart lines, bars and other places a colour stands in for the store
  tint: string      // light background
  logo: string      // square logo mark in /public/stores
  site: string
  blurb: string
  /** Where the prices really come from, when it isn't the store's own site (shown as a quiet "(via …)"). */
  via?: { name: string; mark: string }
  /** App store links, for a store whose website shouldn't be linked to (Oscar's certificate has expired). */
  apps?: { ios: string; android: string }
  /** Plain-text name for titles, tooltips and aria labels: "Carrefour (via Talabat)". */
  label: string
}

type StoreInput = Omit<Store, 'label'>

const withLabel = (s: StoreInput): Store => ({ ...s, label: s.via ? `${s.name} (via ${s.via.name})` : s.name })

const STORE_LIST: StoreInput[] = [
  {
    slug: 'hyperone', name: 'Hyper One', short: 'H1', color: '#e1251b', tint: '#fef2f2',
    logo: '/stores/hyperone.png',
    site: 'hyperone.com.eg',
    blurb: 'Big-box hypermarket in Sheikh Zayed with its own Top Value range.',
  },
  {
    slug: 'seoudi', name: 'Seoudi', short: 'SE', color: '#00572d', tint: '#ecfdf3',
    logo: '/stores/seoudi.png',
    site: 'seoudisupermarket.com',
    blurb: 'Cairo supermarket chain with one of the biggest online catalogues.',
  },
  {
    slug: 'spinneys', name: 'Spinneys', short: 'SP', color: '#c08a00', tint: '#fefce8',
    logo: '/stores/spinneys.png',
    site: 'spinneys-egypt.com',
    blurb: 'Supermarket chain with a wide mix of local and imported brands.',
  },
  {
    slug: 'metro', name: 'Metro', short: 'ME', color: '#0b2f86', tint: '#eef2ff',
    logo: '/stores/metro.png',
    site: 'metro-markets.com',
    blurb: 'Neighbourhood supermarket chain across Cairo and Giza.',
  },
  {
    slug: 'gourmet', name: 'Gourmet', short: 'GO', color: '#1c1917', tint: '#f5f5f4',
    logo: '/stores/gourmet.png',
    site: 'gourmetegypt.com',
    blurb: 'Premium grocer with in-house bakery, deli and imported specialities.',
  },
  {
    slug: 'talabat', name: 'Talabat Mart', short: 'TM', color: '#f55905', tint: '#fff4ed',
    logo: '/stores/talabat.png',
    site: 'talabat.com',
    blurb: 'Talabat’s own delivery-only grocery. Prices from its Dokki (El Galaa Square) branch.',
  },
  {
    slug: 'breadfast', name: 'Breadfast', short: 'BF', color: '#a90281', tint: '#fdf2fa',
    logo: '/stores/breadfast.png',
    site: 'breadfast.com',
    blurb: 'App-only grocery delivery with its own bakery and brands. Prices from the store that delivers to Dokki.',
  },
  {
    slug: 'carrefour', name: 'Carrefour', short: 'CF', color: '#1e4a9c', tint: '#eff4ff',
    logo: '/stores/carrefour.png',
    site: 'talabat.com',
    via: { name: 'Talabat', mark: '/stores/talabat-wordmark.png' },
    blurb: 'Carrefour’s Obour Hypermarket as listed on Talabat. Carrefour’s own site doesn’t allow price checks, so its promotions there can differ.',
  },
  {
    slug: 'oscar', name: 'Oscar', short: 'OS', color: '#323f62', tint: '#eef1f8',
    logo: '/stores/oscar.png',
    site: 'oscarstores.com',
    apps: {
      ios: 'https://apps.apple.com/app/id6747345648',
      android: 'https://play.google.com/store/apps/details?id=com.zazome.oscarstore',
    },
    blurb: 'Cairo supermarket chain with its own dairy, bakery and ready meals. Prices from its app, the same at every branch.',
  },
]

export const STORES: Store[] = STORE_LIST.map(withLabel)

export const STORE_BY_SLUG = Object.fromEntries(STORES.map(s => [s.slug, s])) as Record<StoreSlug, Store>

export function store(slug: string): Store {
  return STORE_BY_SLUG[slug as StoreSlug] ?? withLabel({
    slug: slug as StoreSlug, name: slug, short: slug.slice(0, 2).toUpperCase(),
    color: '#525252', tint: '#f5f5f5', logo: '', site: '', blurb: '',
  })
}

export function isStore(slug: string | undefined | null): slug is StoreSlug {
  return !!slug && slug in STORE_BY_SLUG
}
