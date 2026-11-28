import type { Metadata } from 'next'
import { Suspense } from 'react'
import { Container } from '@/components/Layout'
import { ListView } from '@/components/ListView'

export const metadata: Metadata = {
  title: 'My shopping list',
  description: 'Find the cheapest store for your whole grocery list in Cairo.',
  robots: { index: false },
}

export default function ListPage() {
  return (
    <Container className="pt-6 sm:pt-10">
      <h1 className="font-display text-3xl font-extrabold tracking-tight sm:text-4xl">My list</h1>
      <p className="mb-6 mt-1 text-sm text-muted sm:text-base">Add the things you usually buy. We&apos;ll tell you where the whole shop is cheapest.</p>
      <Suspense>
        <ListView />
      </Suspense>
    </Container>
  )
}
