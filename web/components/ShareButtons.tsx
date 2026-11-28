'use client'

import { useState } from 'react'
import { SITE_URL } from '@/lib/site'
import { CheckIcon, ShareIcon, WhatsAppIcon } from './icons'

export function ShareButtons({ text, path }: { text: string; path: string }) {
  const [copied, setCopied] = useState(false)
  const url = `${SITE_URL}${path}`

  async function share() {
    if (navigator.share) {
      try {
        await navigator.share({ text, url })
        return
      } catch {
        // Cancelled or unsupported: fall back to copying the link.
      }
    }
    try {
      await navigator.clipboard.writeText(`${text} ${url}`)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard blocked; nothing else to do.
    }
  }

  return (
    <div className="flex gap-2">
      <a
        href={`https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex h-11 items-center gap-2 rounded-full bg-[#25d366] px-4 text-sm font-bold text-white hover:brightness-95"
      >
        <WhatsAppIcon size={18} /> Share
      </a>
      <button
        type="button"
        onClick={share}
        aria-label={copied ? 'Link copied' : 'Share or copy link'}
        className="inline-flex h-11 w-11 items-center justify-center rounded-full border border-line bg-card text-ink-2 hover:border-ink/30"
      >
        {copied ? <CheckIcon size={18} className="text-save" /> : <ShareIcon size={18} />}
      </button>
    </div>
  )
}
