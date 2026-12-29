import type { Metadata } from 'next'
import { Container } from '@/components/Layout'
import { BOT_CONTACT, BOT_USER_AGENT, KEY_DIRECTORY } from '@/lib/bot'

export const metadata: Metadata = {
  title: 'Our bot',
  description: 'AngryShopper is the bot that reads supermarket prices for The Angry Shopper. What it reads, how often, and how to recognise it.',
}

/** For the people who run the shops we read. Everything here must match what scraper/ really does. */
export default function BotPage() {
  return (
    <Container className="max-w-3xl pt-8 sm:pt-12">
      <h1 className="font-display text-4xl font-extrabold tracking-tight sm:text-5xl">Our bot</h1>
      <p className="mt-4 text-lg text-ink-2">
        The Angry Shopper compares grocery prices in Cairo. A bot called AngryShopper reads those prices from
        supermarkets’ online shops. This page is for the people who run those shops.
      </p>

      <h2 className="mt-10 font-display text-2xl font-extrabold">Who runs it</h2>
      <p className="mt-2 text-ink-2">
        The Angry Shopper, a free price-comparison service for shoppers in Cairo, Egypt. It uses the bot only for
        theangryshopper.com.
      </p>

      <h2 className="mt-10 font-display text-2xl font-extrabold">How to contact us</h2>
      <p className="mt-2 text-ink-2">
        Write to <a href={`mailto:${BOT_CONTACT}`} className="underline">{BOT_CONTACT}</a>.
      </p>

      <h2 className="mt-10 font-display text-2xl font-extrabold">What it reads</h2>
      <p className="mt-2 text-ink-2">
        Product names, brands, photos, barcodes, prices and offers, and which branches have each product in stock. It
        doesn’t sign in, put anything in a basket or order anything, and it doesn’t collect anything about shoppers.
      </p>
      <p className="mt-2 text-ink-2">
        It reads Gourmet, Hyper One, Seoudi, Spinneys, Metro, Breadfast, Oscar and Talabat Mart. We use the prices to
        show shoppers on this site where a product costs least.
      </p>

      <h2 className="mt-10 font-display text-2xl font-extrabold">How often it visits</h2>
      <p className="mt-2 text-ink-2">
        It reads each shop’s prices twice a day. If it couldn’t read a shop, it tries again a few hours later. It sends a
        shop one request at a time and waits at least 1.5 seconds before each one. Once a week it also checks which
        branches deliver to which neighbourhoods.
      </p>

      <h2 className="mt-10 font-display text-2xl font-extrabold">How to keep it out</h2>
      <p className="mt-2 text-ink-2">
        Before it reads a shop, it checks the shop’s robots.txt and follows it, unless the shop has told us we may read
        more. These two lines in your robots.txt always keep it away:
      </p>
      <pre className="mt-2 overflow-x-auto rounded-2xl bg-card p-4 text-sm ring-1 ring-line"><code>{'User-agent: AngryShopper\nDisallow: /'}</code></pre>

      <h2 className="mt-10 font-display text-2xl font-extrabold">How to recognise it</h2>
      <p className="mt-2 text-ink-2">Every request carries this user agent:</p>
      <pre className="mt-2 overflow-x-auto rounded-2xl bg-card p-4 text-sm ring-1 ring-line"><code>{BOT_USER_AGENT}</code></pre>
      <p className="mt-3 text-ink-2">
        Anyone can copy a name, so the bot can also sign its requests (Web Bot Auth). It does that for shops whose
        protection service, such as Cloudflare or Akamai, has registered{' '}
        <a href={KEY_DIRECTORY} className="underline">our public key</a>.
      </p>
    </Container>
  )
}
