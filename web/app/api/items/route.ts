import { NextResponse, type NextRequest } from 'next/server'
import { getItemsByNums } from '@/lib/catalog'

export const dynamic = 'force-dynamic'

/** Current prices for the items on a shopping list: GET /api/items?nums=12,345,678 */
export async function GET(req: NextRequest) {
  const nums = (req.nextUrl.searchParams.get('nums') ?? '')
    .split(',')
    .map(Number)
    .filter(n => Number.isInteger(n) && n > 0)
    .slice(0, 200)
  const items = await getItemsByNums([...new Set(nums)])
  return NextResponse.json(
    {
      items: items.map(i => ({
        num: i.num,
        slug: i.slug,
        title: i.title,
        image_url: i.image_url,
        size_label: i.size_label,
        aisle: i.aisle,
        best_vendor: i.best_vendor,
        offers: i.offers.filter(o => o.in_stock).map(o => ({ vendor: o.vendor, price: o.price, num: o.num })),
      })),
    },
    { headers: { 'Cache-Control': 'public, max-age=300' } },
  )
}
