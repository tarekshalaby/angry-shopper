const OSCAR_IMG = /^http:\/\/92\.205\.179\.211(?::\d+)?\/Content\/Products\/([\w-]+\.\w+)$/

/**
 * The URL to show a product photo from.
 * - Oscar's photos are plain HTTP, which an HTTPS page can't load, so they go through our relay.
 * - Talabat's image CDN serves 1400px originals; ask it for a card-sized copy instead.
 */
export function imageSrc(src: string): string {
  const oscar = OSCAR_IMG.exec(src)
  if (oscar) return `/api/oscar-img/${oscar[1]}`
  return src.startsWith('https://talabat.dhmedia.io/') && !src.includes('?') ? `${src}?width=400` : src
}
