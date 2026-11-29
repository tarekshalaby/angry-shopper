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
    // The img is absolutely positioned so a tall photo can't stretch its square (aspect-ratio) box:
    // in normal flow its intrinsic height counts towards the box's minimum height.
    <span className={`relative block h-full w-full ${className}`}>
      {/* Store CDNs serve sized images (Talabat's on request); a plain img avoids proxying 35k remote images. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={sized(src)}
        alt={alt}
        loading={eager ? 'eager' : 'lazy'}
        fetchPriority={eager ? 'high' : undefined}
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="absolute inset-0 h-full w-full object-contain"
      />
    </span>
  )
}
