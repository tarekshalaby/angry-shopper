'use client'

import { Container } from '@/components/Layout'
import { LogoMark } from '@/components/Logo'

export default function Error({ reset }: { error: Error; reset: () => void }) {
  return (
    <Container className="flex flex-col items-center py-20 text-center">
      <LogoMark size={72} />
      <h1 className="mt-5 font-display text-4xl font-extrabold tracking-tight">Now we&apos;re angry too</h1>
      <p className="mt-2 max-w-sm text-muted">Something went wrong loading prices. It&apos;s usually temporary.</p>
      <button type="button" onClick={reset} className="mt-6 rounded-full bg-ink px-5 py-2.5 text-sm font-bold text-white">
        Try again
      </button>
    </Container>
  )
}
