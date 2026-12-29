import 'server-only'
import { env } from '@/lib/db'
import { SITE_URL } from '@/lib/site'

/**
 * Who our bot is, in the form Cloudflare can check ("Web Bot Auth"):
 * https://developers.cloudflare.com/bots/reference/bot-verification/web-bot-auth/
 *
 * The private key exists only as this Worker's BOT_KEY secret (a private Ed25519 JWK). The scrapers
 * never hold it: /api/bot-signature gives them headers that work for one site, for two minutes.
 */
export const BOT_USER_AGENT = 'AngryShopper/1.0 (+https://theangryshopper.com/bot)'
export const BOT_CONTACT = 'bot@theangryshopper.com'
export const KEY_DIRECTORY = '/.well-known/http-message-signatures-directory'

/** The sites we sign requests to: Talabat (Cloudflare), Carrefour (Akamai) and Cloudflare's own signature checker. */
const SIGNED_SITES = ['www.talabat.com', 'www.carrefouregypt.com', 'crawltest.com']
const VALID_FOR_S = 120

type Signer = { publicKey: { crv: string; kty: string; x: string }; keyId: string; key: CryptoKey }

const utf8 = (text: string) => new TextEncoder().encode(text)
const base64 = (bytes: ArrayBuffer | Uint8Array) => btoa(String.fromCharCode(...new Uint8Array(bytes)))
const base64url = (bytes: ArrayBuffer) => base64(bytes).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

async function signer(): Promise<Signer | null> {
  const secret = env().BOT_KEY
  if (!secret) return null
  const { crv, kty, x, d } = JSON.parse(secret)
  const publicKey = { crv, kty, x }   // the key's ID is the hash of exactly these, in this order (RFC 7638)
  return {
    publicKey,
    keyId: base64url(await crypto.subtle.digest('SHA-256', utf8(JSON.stringify(publicKey)))),
    key: await crypto.subtle.importKey('jwk', { ...publicKey, d }, { name: 'Ed25519' }, false, ['sign']),
  }
}

/** Signs the given parts of a message (RFC 9421) and returns the two headers that carry the signature. */
async function sign({ key, keyId }: Signer, parts: Record<string, string>, tag: string): Promise<Record<string, string>> {
  const now = Math.floor(Date.now() / 1000)
  const nonce = base64(crypto.getRandomValues(new Uint8Array(64)))
  const params = `(${Object.keys(parts).join(' ')});created=${now};expires=${now + VALID_FOR_S};`
    + `keyid="${keyId}";alg="ed25519";nonce="${nonce}";tag="${tag}"`
  const lines = [...Object.entries(parts), ['"@signature-params"', params]].map(([name, value]) => `${name}: ${value}`)
  const signature = await crypto.subtle.sign({ name: 'Ed25519' }, key, utf8(lines.join('\n')))
  return { 'Signature-Input': `sig1=${params}`, Signature: `sig1=:${base64(signature)}:` }
}

/** Our public key. The answer is signed too, so nobody can copy it and register our bot as theirs. */
export async function keyDirectory(): Promise<Response | null> {
  const us = await signer()
  if (!us) return null
  return new Response(JSON.stringify({ keys: [us.publicKey] }), {
    headers: {
      'Content-Type': 'application/http-message-signatures-directory+json',
      'Cache-Control': 'no-store',   // a cached answer would carry an expired signature
      ...await sign(us, { '"@authority";req': new URL(SITE_URL).host }, 'http-message-signatures-directory'),
    },
  })
}

/** The headers that prove a request to this site is ours, or null for a site we don't sign for. */
export async function signedHeaders(host: string): Promise<Record<string, string> | null> {
  const us = SIGNED_SITES.includes(host) ? await signer() : null
  if (!us) return null
  const agent = `"${SITE_URL}"`
  return {
    'Signature-Agent': agent,
    ...await sign(us, { '"@authority"': host, '"signature-agent"': agent }, 'web-bot-auth'),
  }
}
