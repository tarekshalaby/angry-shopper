import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import bot
import branches
import breadfast
import magento
import metro
import oscar
import talabat

SIGNED = {"Signature-Agent": '"https://theangryshopper.com"', "Signature-Input": "sig1=()", "Signature": "sig1=:abc:"}
SIGNS = httpx.Response(200, json={"headers": SIGNED})
SHELF = httpx.Response(200, json={"pageProps": {"initialState": {
    "categories": [{"name": "Bakery", "slug": "bakery", "subCategories": [{"name": "Bread", "slug": "bread", "count": 1}]}],
    "itemsData": {"pageCount": 1, "items": [{"id": 1, "sku": "7", "title": "Baladi bread", "price": 10, "inStock": True}]},
}}})


class Names(unittest.TestCase):
    def test_every_store_sees_our_real_name(self) -> None:
        self.assertTrue(bot.USER_AGENT.startswith("AngryShopper/"))
        self.assertEqual(magento.USER_AGENT, bot.USER_AGENT)
        for scraper in (branches, breadfast, metro, oscar, talabat):
            self.assertEqual(scraper.HEADERS["User-Agent"], bot.USER_AGENT, scraper.__name__)


@patch.dict(os.environ, {"SITE_SYNC_TOKEN": "secret"})
class Talabat(unittest.TestCase):
    """Runs the real scraper against three stand-ins: our website, Cloudflare's checker and talabat.com."""

    def read(self, site: httpx.Response, checker: int, shelf: httpx.Response = SHELF) -> tuple[list[httpx.Request], object]:
        talabats: list[httpx.Request] = []

        def answer(request: httpx.Request) -> httpx.Response:
            if str(request.url) == bot.SIGN_URL:
                self.assertEqual(request.headers["Authorization"], "Bearer secret")
                return site
            self.assertNotIn("Authorization", request.headers)      # our token goes to our website only
            if str(request.url) == bot.CHECKER:
                self.assertEqual(request.headers["Signature"], SIGNED["Signature"])
                return httpx.Response(checker)
            self.assertEqual(request.url.host, "www.talabat.com")
            if request.url.path == "/robots.txt":
                self.assertEqual("Signature" in request.headers, checker == 200 and site is SIGNS)
                return httpx.Response(404)
            talabats.append(request)
            return shelf

        class Client(httpx.AsyncClient):
            def __init__(self, **kw: object) -> None:
                super().__init__(**kw, transport=httpx.MockTransport(answer))

        async def no_wait(_: float) -> None:
            return None

        with patch.object(talabat.httpx, "AsyncClient", Client), patch.object(talabat.asyncio, "sleep", no_wait):
            try:
                return talabats, asyncio.run(talabat.fetch_all())[0]
            except RuntimeError as e:
                return talabats, str(e)

    def test_once_approved_every_request_is_signed(self) -> None:
        requests, items = self.read(SIGNS, 200)
        self.assertEqual([p["title"] for p in items], ["Baladi bread"])
        self.assertEqual(len(requests), 2)
        for r in requests:
            self.assertEqual({k: r.headers[k] for k in SIGNED}, SIGNED)

    def test_before_approval_requests_carry_only_our_name(self) -> None:
        requests, items = self.read(SIGNS, 401)
        self.assertEqual([p["title"] for p in items], ["Baladi bread"])
        for r in requests:
            self.assertEqual(r.headers["User-Agent"], bot.USER_AGENT)
            self.assertFalse(set(SIGNED) & {k.title() for k in r.headers})

    def test_our_website_failing_does_not_stop_the_reading(self) -> None:
        requests, items = self.read(httpx.Response(500), 200)
        self.assertEqual(len(items), 1)
        self.assertNotIn("Signature", requests[0].headers)

    def test_a_refusal_is_reported_and_not_retried(self) -> None:
        for checker in (200, 401):
            requests, error = self.read(SIGNS, checker, httpx.Response(403, headers={"cf-mitigated": "challenge"}))
            self.assertEqual(len(requests), 1)
            self.assertEqual(error, "talabat.com asked for a browser check (403)")


if __name__ == "__main__":
    unittest.main()
