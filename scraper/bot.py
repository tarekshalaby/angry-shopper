"""
Who our scrapers say they are, and how they prove it.

Every store sees the same name (USER_AGENT), which links to a page about the bot. Sites behind Cloudflare
can also check that a request with our name really is ours ("Web Bot Auth"), once Cloudflare has approved
our bot: approved() asks, and signature() returns the headers to send. The website makes them
(web/lib/bot.ts), because the private key exists only there.

Env: SITE_SYNC_TOKEN, the token the scrapers already use to update the website.
"""

import logging
import os

import httpx

log = logging.getLogger("bot")

USER_AGENT = "AngryShopper/1.0 (+https://theangryshopper.com/bot)"
SIGN_URL = "https://theangryshopper.com/api/bot-signature"
CHECKER = "https://crawltest.com/cdn-cgi/web-bot-auth"      # Cloudflare's: 200 = approved, 401 = unknown key


async def signature(client: httpx.AsyncClient, host: str) -> dict[str, str]:
    """Headers that prove one request to host is ours. They expire after two minutes, so ask per request."""
    token = os.environ.get("SITE_SYNC_TOKEN", "").strip()
    if not token:
        raise RuntimeError("can't sign requests: SITE_SYNC_TOKEN is not set")
    r = await client.post(SIGN_URL, json={"host": host}, headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise RuntimeError(f"our website didn't sign the request (HTTP {r.status_code})")
    return r.json()["headers"]


async def approved(client: httpx.AsyncClient) -> bool:
    """Whether Cloudflare has approved our bot. Until then, talabat.com refuses signed requests outright."""
    try:
        r = await client.get(CHECKER, headers=await signature(client, "crawltest.com"))
    except (httpx.HTTPError, RuntimeError) as e:
        log.warning("can't tell whether Cloudflare has approved our bot (%s)", e)
        return False
    return r.status_code == 200
