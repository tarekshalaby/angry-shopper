import type { Metadata, Viewport } from 'next'
import { SITE_URL } from '@/lib/site'
import { Bricolage_Grotesque, Inter } from 'next/font/google'
import { Footer, Header } from '@/components/Chrome'
import { TabBar } from '@/components/Nav'
import './globals.css'

const inter = Inter({ subsets: ['latin'], variable: '--font-inter', display: 'swap' })
const bricolage = Bricolage_Grotesque({
  subsets: ['latin'],
  variable: '--font-bricolage',
  weight: ['600', '700', '800'],
  display: 'swap',
})


export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: 'The Angry Shopper — Cairo grocery prices, compared twice a day',
    template: '%s · The Angry Shopper',
  },
  description:
    'Compare grocery prices at Hyper One, Seoudi, Spinneys, Metro, Gourmet, Talabat Mart, Breadfast, Carrefour and Oscar. Find today’s deals, price drops and the cheapest store for your shopping list.',
  openGraph: { siteName: 'The Angry Shopper', type: 'website', locale: 'en_EG' },
  twitter: { card: 'summary_large_image' },
}

export const viewport: Viewport = {
  themeColor: '#f8f5ef',
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${bricolage.variable}`}>
      <body className="min-h-dvh">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-full focus:bg-ink focus:px-4 focus:py-2 focus:text-white">
          Skip to content
        </a>
        <Header />
        <main id="main">{children}</main>
        <Footer />
        <TabBar />
      </body>
    </html>
  )
}
