import asyncio
import os
import sys
import unittest
from collections.abc import Awaitable, Callable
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
import robots
import talabat

CLOSED = "User-agent: *\nDisallow: /\n"
KEEP_OUT = "User-agent: AngryShopper\nDisallow: /\n"      # what web/app/bot/page.tsx tells shops to add
SHOP = "https://shop.example"


async def no_wait(_: float) -> None:
    return None


class Rules(unittest.TestCase):
    def may(self, text: str, path: str) -> bool:
        return robots.allowed(robots.rules(text)[0], path)

    def test_rules_for_all_bots_apply_to_ours(self) -> None:
        self.assertFalse(self.may(CLOSED, "/graphql"))
        self.assertTrue(self.may("User-agent: *\nDisallow:\n", "/graphql"))
        self.assertTrue(self.may("", "/graphql"))
        self.assertTrue(self.may("<html><body>Not found</body></html>", "/graphql"))

    def test_rules_for_other_bots_do_not(self) -> None:
        # Seoudi's website and Gourmet, shortened
        self.assertTrue(self.may("User-agent: *\nContent-Signal: search=yes\nAllow: /\n\nUser-agent: GPTBot\n"
                                 "Disallow: /\n\nUser-agent: *\nSitemap: https://shop.example/sitemap.xml\n", "/en/milk"))
        text = "User-agent: *\nDisallow:\n\n#To limit it\nUser-agent: GeedoProductSearch\nCrawl-delay: 10\n"
        self.assertEqual(robots.rules(text), ([], 0))

    def test_rules_naming_our_bot_replace_the_general_ones(self) -> None:
        self.assertFalse(self.may("User-agent: *\nDisallow:\n\nUser-Agent: angryshopper\nDisallow: /\n", "/graphql"))
        self.assertTrue(self.may(CLOSED + "\nUser-agent: AngryShopper/1.0\nAllow: /\n", "/graphql"))

    def test_bots_named_together_share_their_rules(self) -> None:
        text = "User-agent: OtherBot\nUser-agent: AngryShopper # price comparison\nDisallow: /private\nCrawl-delay: 5\n"
        self.assertEqual(robots.rules(text), ([("/private", False)], 5))

    def test_the_longest_pattern_decides_and_allowing_wins_a_tie(self) -> None:
        self.assertTrue(self.may("User-agent: *\nDisallow: /shop\nAllow: /shop/products\n", "/shop/products/1"))
        self.assertFalse(self.may("User-agent: *\nDisallow: /shop/products\nAllow: /shop\n", "/shop/products/1"))
        self.assertTrue(self.may("User-agent: *\nDisallow: /shop\nAllow: /shop\n", "/shop"))

    def test_wildcards(self) -> None:
        spinneys = "User-agent: *\nDisallow: /*?\nDisallow: /*.php$\nDisallow: /catalog/\n"
        self.assertTrue(self.may(spinneys, "/graphql"))
        self.assertFalse(self.may(spinneys, "/graphql?query=1"))
        self.assertFalse(self.may(spinneys, "/index.php"))
        self.assertTrue(self.may(spinneys, "/index.php5"))
        self.assertFalse(self.may("User-agent: *\nDisallow: *&page=*\n", "/milk?sort=1&page=2"))


class Check(unittest.TestCase):
    def check(self, *answers: httpx.Response | Exception, url: str = f"{SHOP}/graphql",
              proof: Callable[[], Awaitable[dict[str, str]]] | None = None) -> tuple[int, str | None]:
        asked: list[httpx.Request] = []

        def answer(request: httpx.Request) -> httpx.Response:
            asked.append(request)
            self.assertEqual(request.url.path, "/robots.txt")
            reply = answers[min(len(asked), len(answers)) - 1]
            if isinstance(reply, Exception):
                raise reply
            return reply

        async def run() -> str | None:
            async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
                try:
                    await robots.check(client, url, pace=1.5, proof=proof)
                except RuntimeError as e:
                    return str(e)
            return None

        with patch.object(robots.asyncio, "sleep", no_wait):
            return asyncio.run(run()), len(asked)

    def test_a_site_without_the_file_is_open(self) -> None:
        for status in (403, 404):
            self.assertEqual(self.check(httpx.Response(status, text=CLOSED)), (None, 1))

    def test_a_closed_site_stops_us(self) -> None:
        self.assertEqual(self.check(httpx.Response(200, text=CLOSED)),
                         ("shop.example's robots.txt keeps our bot out of /graphql", 1))

    def test_a_slower_pace_than_ours_stops_us(self) -> None:
        self.assertEqual(self.check(httpx.Response(200, text="User-agent: *\nCrawl-delay: 1\n")), (None, 1))
        self.assertEqual(self.check(httpx.Response(200, text="User-agent: *\nCrawl-delay: 10\n")),
                         ("shop.example's robots.txt asks for 10 s between requests; we wait 1.5 s", 1))

    def test_a_site_that_is_down_is_asked_again_then_left_alone(self) -> None:
        self.assertEqual(self.check(httpx.Response(503), httpx.Response(404)), (None, 2))
        self.assertEqual(self.check(httpx.Response(503)), ("shop.example's robots.txt can't be read (HTTP 503)", 3))
        why, asked = self.check(httpx.ReadTimeout("slow"))
        self.assertIn("can't be read", why)
        self.assertEqual(asked, 3)

    def test_a_failed_signature_is_tried_again(self) -> None:
        tries: list[int] = []

        async def proof() -> dict[str, str]:
            tries.append(1)
            if len(tries) == 1:
                raise RuntimeError("our website didn't sign the request (HTTP 500)")
            return {"Signature": "sig1=:abc:"}

        self.assertEqual(self.check(httpx.Response(404), proof=proof), (None, 1))
        self.assertEqual(len(tries), 2)

    def test_a_site_open_to_us_can_still_send_our_bot_away_by_name(self) -> None:
        seoudi = magento.STORES["seoudi"].graphql_url
        self.assertEqual(self.check(httpx.Response(200, text=CLOSED), url=seoudi), (None, 1))
        self.assertEqual(self.check(httpx.Response(200, text=KEEP_OUT), url=seoudi),
                         ("mcprod.seoudisupermarket.com's robots.txt keeps our bot out of /graphql", 1))


@patch.dict(os.environ, {"SITE_SYNC_TOKEN": "secret"})
class EveryScraperAsksFirst(unittest.TestCase):
    """Each scraper meets a site that sends our bot away: it must read robots.txt and nothing else there."""

    def test_nothing_else_is_requested(self) -> None:
        shops = {s: lambda s=s: magento.fetch_store(magento.STORES[s], []) for s in magento.STORES}
        scrapers = {**shops, "metro": metro.fetch_all, "breadfast": breadfast.fetch_all, "oscar": oscar.fetch_all,
                    "talabat": talabat.fetch_all, "talabat, approved": talabat.fetch_all,
                    **{f"weekly {s}": lambda s=s: branches.check_rules(s) for s in branches.LOOKUPS}}
        for name, scrape in scrapers.items():
            asked: list[str] = []

            def answer(request: httpx.Request) -> httpx.Response:
                if str(request.url) == bot.SIGN_URL:
                    return httpx.Response(200, json={"headers": {"Signature": "sig1=:abc:"}})
                if str(request.url) == bot.CHECKER:
                    return httpx.Response(200 if "approved" in name else 401)
                asked.append(request.url.path)
                return httpx.Response(200, text=KEEP_OUT)

            class Client(httpx.AsyncClient):
                def __init__(self, **kw: object) -> None:
                    super().__init__(**kw, transport=httpx.MockTransport(answer))

            with self.subTest(name), patch.object(httpx, "AsyncClient", Client), patch.object(asyncio, "sleep", no_wait):
                with self.assertRaisesRegex(RuntimeError, "robots.txt keeps our bot out of /"):
                    asyncio.run(scrape())
                self.assertEqual(asked, ["/robots.txt"])

    def test_the_weekly_job_skips_a_closed_store_and_keeps_what_it_knew(self) -> None:
        async def closed(store: str) -> None:
            raise RuntimeError("closed")

        with patch.object(branches, "check_rules", closed), self.assertLogs(branches.log, "ERROR"):
            self.assertEqual(branches.resolve(["metro"], [{"slug": "x", "lat": 30.0, "lon": 31.0}]), {})


if __name__ == "__main__":
    unittest.main()
