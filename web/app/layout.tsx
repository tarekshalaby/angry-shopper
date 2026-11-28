import type { Metadata } from 'next'
import { Geist } from 'next/font/google'
import './globals.css'
import Link from 'next/link'
import { Suspense } from 'react'
import { HeaderSearch } from '@/components/HeaderSearch'

const geist = Geist({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'AngryShopper — Cairo grocery price comparison',
  description: 'Compare grocery prices across Talabat Mart, Spinneys, Metro, Gourmet, and Kheir Zaman in Cairo.',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={geist.className}>
      <body className="min-h-screen flex flex-col bg-[#f7f7f7]">
        <header className="sticky top-0 z-40 bg-white border-b border-gray-100 shadow-sm">
          <div className="max-w-5xl mx-auto px-4 py-3 flex items-center gap-4">
            <Link href="/" className="flex items-center gap-2 shrink-0">
              <span className="text-xl">🍒</span>
              <span className="font-bold text-gray-900 text-sm tracking-tight hidden sm:block">
                AngryShopper
              </span>
            </Link>
            <div className="flex-1 max-w-xl">
              <Suspense>
                <HeaderSearch />
              </Suspense>
            </div>
          </div>
        </header>
        <main className="flex-1 max-w-5xl mx-auto w-full px-4 py-8">
          {children}
        </main>
        <footer className="border-t border-gray-100 bg-white mt-8">
          <div className="max-w-5xl mx-auto px-4 py-4 text-center text-xs text-gray-400">
            Prices scraped from Talabat &amp; metro-markets.com · Cairo, Egypt
          </div>
        </footer>
      </body>
    </html>
  )
}
