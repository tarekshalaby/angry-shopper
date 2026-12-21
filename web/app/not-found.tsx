import Link from 'next/link'
import { Container } from '@/components/Layout'
import { LogoMark } from '@/components/Logo'

export default function NotFound() {
  return (
    <Container className="flex flex-col items-center py-20 text-center">
      <LogoMark size={72} />
      <h1 className="mt-5 font-display text-4xl font-extrabold tracking-tight">This shelf is empty</h1>
      <p className="mt-2 max-w-sm text-muted">The page you&apos;re after doesn&apos;t exist, or the product isn&apos;t at any store we have current prices for.</p>
      <div className="mt-6 flex gap-2">
        <Link href="/" className="rounded-full bg-ink px-5 py-2.5 text-sm font-bold text-white">Today&apos;s deals</Link>
        <Link href="/search" className="rounded-full border border-line bg-card px-5 py-2.5 text-sm font-bold">Search</Link>
      </div>
    </Container>
  )
}
