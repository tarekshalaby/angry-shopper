import type { MetadataRoute } from 'next'
import { SITE_URL } from '@/lib/site'
import { getOverview, listItems } from '@/lib/catalog'
import { itemPath } from '@/lib/item'
import { STORES } from '@/lib/stores'

export const dynamic = 'force-dynamic'

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const [{ taxonomy }, { items }] = await Promise.all([
    getOverview(),
    listItems({ compare: true, sort: 'recommended', limit: 1000 }),
  ])
  const urls = [
    '/', '/deals', '/deals?type=sale', '/aisles', '/stores', '/about',
    ...STORES.map(s => `/stores/${s.slug}`),
    ...taxonomy.flatMap(a => [`/aisles/${a.slug}`, ...a.shelves.map(s => `/aisles/${a.slug}/${s.slug}`)]),
    ...items.map(itemPath),
  ]
  return urls.map(u => ({ url: `${SITE_URL}${u}`, changeFrequency: 'daily' }))
}
