'use client'

import { useState } from 'react'

/** Talabat's image CDN serves 1400px originals; ask it for a card-sized copy instead. */
function sized(src: string): string {
  return src.startsWith('https://talabat.dhmedia.io/') && !src.includes('?') ? `${src}?width=400` : src
}

export function ProductImage({ src, alt, fallback = '🛒', className = '', eager = false }: {
  src: string | null
  alt: string
  fallback?: string
  className?: string
  eager?: boolean
}) {
  const [failed, setFailed] = useState(false)
  if (!src || failed) {
    return (
      <span className={`flex h-full w-full items-center justify-center text-4xl opacity-70 ${className}`} aria-hidden>
        {fallback}
      </span>
    )
  }
  return (
    // Store CDNs serve sized images (Talabat's on request); a plain img avoids proxying 35k remote images.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={sized(src)}
      alt={alt}
      loading={eager ? 'eager' : 'lazy'}
      fetchPriority={eager ? 'high' : undefined}
      decoding="async"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      className={`h-full w-full object-contain ${className}`}
    />
  )
}
