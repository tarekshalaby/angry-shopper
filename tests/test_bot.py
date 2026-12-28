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

SIGNED = {"Signature-Agent": '"https://theangryshopper.com"', "Signature-Input": "sig1=()",
          "Signature": "sig1=:abc:"}
SHELF = {"pageProps": {"initialState": {"categories": [], "itemsData": {"items": []}}}}


class Names(unittest.TestCase):
    def test_every_store_sees_our_real_name(self) -> None:
        self.assertTrue(bot.USER_AGENT.startswith("AngryShopper/"))
        self.assertEqual(magento.USER_AGENT, bot.USER_AGENT)
        for scraper in (branches, breadfast, metro, oscar, talabat):
            self.assertEqual(scraper.HEADERS["User-Agent"], bot.USER_AGENT, scraper.__name__)


@patch.dict(os.environ, {"SITE_SYNC_TOKEN": "secret"})
@patch.object(talabat, "REQUEST_DELAY", 0)
class SignedRequests(unittest.TestCase):
    def fetch(self, sign: httpx.Response, shelf: httpx.Response) -> tuple[list[httpx.Request], object]:
        seen: list[httpx.Request] = []

        def answer(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return sign if str(request.url) == bot.SIGN_URL else shelf

        async def run() -> object:
            async with httpx.AsyncClient(transport=httpx.MockTransport(answer), headers=talabat.HEADERS) as client:
                try:
                    return await talabat.fetch_page(client, "bakery", "bread", 1)
                except RuntimeError as e:
                    return e

        async def no_wait(_: float) -> None:
            return None

        with patch.object(talabat.asyncio, "sleep", no_wait):
            return seen, asyncio.run(run())

    def test_talabat_gets_a_fresh_signature_and_never_our_token(self) -> None:
        seen, state = self.fetch(httpx.Response(200, json={"headers": SIGNED}), httpx.Response(200, json=SHELF))
        ours, talabats = seen
        self.assertEqual(ours.headers["Authorization"], "Bearer secret")
        self.assertIn(b"www.talabat.com", ours.content)
        self.assertEqual(talabats.url.host, "www.talabat.com")
        self.assertEqual({k: talabats.headers[k] for k in SIGNED}, SIGNED)
        self.assertNotIn("Authorization", talabats.headers)
        self.assertEqual(state, SHELF["pageProps"]["initialState"])

    def test_talabat_is_not_asked_without_a_signature(self) -> None:
        seen, error = self.fetch(httpx.Response(500), httpx.Response(200, json=SHELF))
        self.assertEqual({str(r.url) for r in seen}, {bot.SIGN_URL})
        self.assertIn("our website didn't sign the request (HTTP 500)", str(error))

    def test_a_refusal_is_reported_and_not_retried(self) -> None:
        seen, error = self.fetch(httpx.Response(200, json={"headers": SIGNED}),
                                 httpx.Response(403, headers={"cf-mitigated": "challenge"}))
        self.assertEqual(len(seen), 2)
        self.assertEqual(str(error), "talabat.com asked for a browser check (403)")


if __name__ == "__main__":
    unittest.main()
