'use client'

import Image from 'next/image'
import { useState } from 'react'

/** Wraps next/image with an onError fallback so broken URLs show an emoji instead. */
export function SafeImage({
  src,
  alt,
  width,
  height,
  className,
  fallback = '🛒',
}: {
  src: string
  alt: string
  width: number
  height: number
  className?: string
  fallback?: string
}) {
  const [failed, setFailed] = useState(false)

  if (failed) {
    return (
      <span className="text-3xl select-none" aria-hidden>
        {fallback}
      </span>
    )
  }

  return (
    <Image
      src={src}
      alt={alt}
      width={width}
      height={height}
      className={className}
      unoptimized
      onError={() => setFailed(true)}
    />
  )
}
