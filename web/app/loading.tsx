import { Container } from '@/components/Layout'

export default function Loading() {
  return (
    <Container className="pt-8" aria-busy="true" aria-label="Loading">
      <div className="h-9 w-64 animate-pulse rounded-xl bg-line-2" />
      <div className="mt-3 h-4 w-96 max-w-full animate-pulse rounded bg-line-2" />
      <div className="mt-8 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
        {Array.from({ length: 10 }).map((_, i) => (
          <div key={i} className="overflow-hidden rounded-card border border-line bg-card">
            <div className="aspect-square animate-pulse bg-line-2/60" />
            <div className="space-y-2 p-3">
              <div className="h-3 animate-pulse rounded bg-line-2" />
              <div className="h-3 w-2/3 animate-pulse rounded bg-line-2" />
              <div className="h-6 w-1/2 animate-pulse rounded bg-line-2" />
            </div>
          </div>
        ))}
      </div>
    </Container>
  )
}
