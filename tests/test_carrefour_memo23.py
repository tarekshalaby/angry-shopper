import asyncio
import json
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import carrefour_apify
import carrefour_memo23 as memo23

SITE = "https://www.carrefouregypt.com/mafegy/en"
PHOTO = "https://cdn.mafrservices.com/1_main.jpg"
SAVED = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


def known(number, **extra):
    return {
        "sku": f"{number}_622{number}", "barcode": f"622{number}", "title": f"Product {number}", "brand": "Brand",
        "category": "Dairy", "subcategory": "Milk", "url": f"{SITE}/x/p/{number}", "image_url": f"{PHOTO}?im=Resize=300",
        "price": 10.0, "original_price": 10.0, "in_stock": True, "delisted_at": None, **extra,
    }


def row(number, price=12.0, **extra):
    return {
        "productId": str(number), "name": f"Product {number}", "brand": "Brand", "price": price, "originalPrice": None,
        "inStock": True, "productUrl": f"{SITE}/x/p/{number}", "imageUrl": PHOTO, **extra,
    }


def shelves(offered, categories=len(carrefour_apify.ROOT_CATEGORY_IDS)):
    return {"watchlist": memo23.MEMORY, "lookups": [{"available": offered}] + [{"available": 0}] * (categories - 1)}


def remembered(**readings):
    """memo23's memory: p1=(price, last seen) for product 1, and so on."""
    return {number[1:]: {"p": price, "s": 1, "t": seen} for number, (price, seen) in readings.items()}


NOW, BEFORE, LONG_AGO = "2026-12-28T10:05:00.000Z", "2026-12-27T20:05:00.000Z", "2026-12-27T09:05:00.000Z"
PREVIOUS = ("previous", "2026-12-27T20:00:00.000Z", [], "")   # the reading before this one


def log_text(before, after, watchlist=memo23.WATCHLIST):
    return (f"[WATCH] {before} EG products remembered (carrefour-price-watch-{watchlist})\n"
            f"[WATCH] EG memory now holds {after} products\n")


class FakeApify:
    """`past` runs are newest first: (id, startedAt, rows, log, summary)."""

    def __init__(self, rows, log, *, summary=None, past=(), memory=None):
        self.data = {"now": (rows, log), **{p[0]: (p[2], p[3]) for p in past}}
        self.past = past
        self.memory = memory
        self.summaries = {"now": summary, **{p[0]: p[4] for p in past if len(p) > 4}}
        self.started = []

    def run(self, run_id, started="2026-12-28T10:00:00.000Z"):
        return {"id": run_id, "status": "SUCCEEDED", "startedAt": started, "defaultDatasetId": run_id,
                "defaultKeyValueStoreId": run_id, "usageTotalUsd": 0.1}

    def __call__(self, request):
        path = request.url.path.removeprefix("/v2")
        if request.method == "POST":
            self.started.append((path, json.loads(request.content), float(request.url.params["maxTotalChargeUsd"])))
            return httpx.Response(201, json={"data": self.run("now")})
        if path == f"/acts/{memo23.CHANGES_ACTOR}/runs":
            return httpx.Response(200, json={"data": {"items": [self.run(p[0], p[1]) for p in self.past]}})
        if path.startswith("/datasets/"):
            return httpx.Response(200, json=self.data[path.split("/")[2]][0])
        if path.endswith("/log"):
            return httpx.Response(200, text=self.data[path.split("/")[2]][1])
        if path.endswith("/records/SUMMARY"):
            empty = {"lookups": [], "failed": [], "notFound": [], "stoppedAtLimit": False}
            return httpx.Response(200, json={**empty, **(self.summaries.get(path.split("/")[2]) or {})})
        if path == "/key-value-stores":
            stores = [] if self.memory is None else [{"id": "m", "name": memo23.MEMORY, "modifiedAt": NOW}]
            return httpx.Response(200, json={"data": {"items": [{"id": "x", "name": None}, *stores]}})
        if path == "/key-value-stores/m/records/prices-EG":
            return httpx.Response(200, json=self.memory)
        return httpx.Response(404)


def fetch(api, products, **options):
    options = {"last_success": SAVED, **options}
    with patch.dict(os.environ, {"APIFY_TOKEN": "t"}), patch.object(carrefour_apify, "POLL_INTERVAL", 0):
        items = asyncio.run(memo23.fetch_all(products, transport=httpx.MockTransport(api), **options))
    return {item["sku"]: item for item in items}


class ChangesTests(unittest.TestCase):
    def test_updates_changed_products_and_keeps_the_rest(self):
        api = FakeApify([row(1, originalPrice=15.0), row(9)], log_text(3, 4))
        items = fetch(api, [known(1), known(2), known(3, delisted_at="2026-12-01")])
        self.assertEqual(set(items), {"1_6221", "2_6222", "9_"})
        self.assertEqual((items["1_6221"]["price"], items["1_6221"]["original_price"]), (12.0, 15.0))
        self.assertEqual({k: items["1_6221"][k] for k in ("barcode", "category", "image_url")},
                         {k: known(1)[k] for k in ("barcode", "category", "image_url")})
        self.assertEqual(items["2_6222"]["price"], 10.0)
        path, body, cap = api.started[0]
        self.assertIn("memo23", path)
        self.assertEqual(cap, memo23.CHANGES_MAX_COST)
        self.assertTrue(body["changesOnly"])
        self.assertEqual(len(body["startUrls"]), len(carrefour_apify.ROOT_CATEGORY_IDS))

    def test_delists_what_two_complete_readings_in_a_row_missed(self):
        memory = remembered(p1=(12.0, NOW), p2=(10.0, BEFORE), p3=(10.0, LONG_AGO))
        api = FakeApify([row(1)], log_text(3, 3), summary=shelves(3), past=[(*PREVIOUS, shelves(3))], memory=memory)
        # 3 was missed twice; 4 was never seen by memo23 at all.
        self.assertEqual(set(fetch(api, [known(n) for n in (1, 2, 3, 4)])), {"1_6221", "2_6222"})

    def test_an_incomplete_reading_is_no_proof_that_products_have_gone(self):
        memory = remembered(p1=(12.0, NOW), p2=(10.0, LONG_AGO))
        for bad in ({**shelves(2), "failed": [{"input": "c", "error": "403"}]}, {**shelves(2), "stoppedAtLimit": True},
                    shelves(2, categories=3), shelves(1), {**shelves(2), "watchlist": "another"}):
            for now, before in ((bad, shelves(2)), (shelves(2), bad)):
                api = FakeApify([row(1)], log_text(2, 2), summary=now, past=[(*PREVIOUS, before)], memory=memory)
                self.assertEqual(set(fetch(api, [known(1), known(2)])), {"1_6221", "2_6222"})

    def test_a_product_that_returns_at_its_old_price_is_listed_again(self):
        memory = remembered(p1=(12.0, NOW), p2=(9.5, NOW), p3=(10.0, LONG_AGO))
        api = FakeApify([row(1)], log_text(3, 3), summary=shelves(3), past=[(*PREVIOUS, shelves(3))], memory=memory)
        gone = {"delisted_at": "2026-12-20", "in_stock": False}
        items = fetch(api, [known(1), known(2, **gone), known(3, **gone)])
        self.assertEqual(set(items), {"1_6221", "2_6222"})
        self.assertEqual((items["2_6222"]["price"], items["2_6222"]["in_stock"], items["2_6222"]["barcode"]),
                         (9.5, True, "6222"))

    def test_the_memory_corrects_prices_we_missed(self):
        memory = remembered(p1=(12.0, NOW), p2=(9.0, NOW), p3=(10.0, NOW))
        api = FakeApify([], log_text(3, 3), summary=shelves(3), past=[(*PREVIOUS, shelves(3))], memory=memory)
        items = fetch(api, [known(1), known(2, price=8.0, original_price=11.0), known(3)])
        self.assertEqual({sku: (item["price"], item["original_price"]) for sku, item in items.items()},
                         {"1_6221": (12.0, 12.0), "2_6222": (9.0, 11.0), "3_6223": (10.0, 10.0)})

    def test_an_unexpected_memory_changes_nothing(self):
        for memory in ([], {"1": 5}, {"1": {"price": 5}}, {"1": {"p": None, "s": 1, "t": NOW}}, None):
            api = FakeApify([row(1)], log_text(1, 1), summary=shelves(1), past=[(*PREVIOUS, shelves(1))], memory=memory)
            self.assertEqual(set(fetch(api, [known(1), known(2)])), {"1_6221", "2_6222"})

    def test_saves_rows_of_paid_runs_that_never_reached_the_database(self):
        past = [("lost", "2026-12-27T20:00:00.000Z", [row(1, 11.0), row(2, 11.0)], log_text(2, 2)),
                ("saved", "2026-12-27T09:00:00.000Z", [row(3, 99.0)], log_text(2, 2))]
        items = fetch(FakeApify([row(2, 13.0)], log_text(4, 4), past=past), [known(1), known(2), known(3)])
        self.assertEqual({sku: item["price"] for sku, item in items.items()},
                         {"1_6221": 11.0, "2_6222": 13.0, "3_6223": 10.0})

    def test_paid_only_saves_earlier_rows_without_buying(self):
        past = [("delta", "2026-12-27T21:00:00.000Z", [row(1, 13.0)], log_text(2, 2), shelves(2)),
                ("first", "2026-12-27T20:00:00.000Z", [row(1, 11.0), row(2, 11.0)], log_text(1, 2), shelves(2))]
        memory = remembered(p1=(13.0, "2026-12-27T21:01:00.000Z"), p2=(11.0, "2026-12-27T21:01:00.000Z"))
        api = FakeApify([], "", past=past, memory=memory)
        items = fetch(api, [known(1), known(2), known(3)], paid_only=True)
        self.assertEqual({sku: item["price"] for sku, item in items.items()}, {"1_6221": 13.0, "2_6222": 11.0})
        # Everything saved already: the memory alone still delists, relists and corrects.
        saved = datetime(2026, 12, 28, tzinfo=timezone.utc)
        items = fetch(api, [known(1), known(2), known(3)], paid_only=True, last_success=saved)
        self.assertEqual({sku: item["price"] for sku, item in items.items()}, {"1_6221": 13.0, "2_6222": 11.0})
        api.memory = None
        with self.assertRaisesRegex(RuntimeError, "no unsaved rows"):
            fetch(api, [known(1)], paid_only=True, last_success=saved)
        self.assertEqual(api.started, [])

    def test_stops_paying_when_the_watchlist_is_forgotten(self):
        past = [("b", "2026-12-27T20:00:00.000Z", [], log_text(0, 2800)),
                ("other", "2026-12-27T15:00:00.000Z", [], log_text(1, 1, "angryshopper-test-1")),
                ("a", "2026-12-27T09:00:00.000Z", [], log_text(11000, 11000))]
        api = FakeApify([], log_text(0, 0), past=past)
        with self.assertRaisesRegex(RuntimeError, "forgot its watchlist"):
            fetch(api, [known(1)])
        self.assertEqual(api.started, [])
        fetch(api, [known(1)], max_cost=20)
        self.assertEqual(api.started[0][2], 20)

    def test_setting_up_the_watchlist_is_not_mistaken_for_forgetting(self):
        past = [("full", "2026-12-28T01:00:00.000Z", [], log_text(1, 11000)),
                ("seed", "2026-12-28T00:50:00.000Z", [], log_text(0, 1))]
        self.assertEqual(len(FakeApifyRun(past).started), 1)

    def test_new_id_takes_over_only_a_namesake_that_has_gone(self):
        moved = row(9, name="Product 1")
        self.assertEqual(set(fetch(FakeApify([moved], log_text(5, 5)), [known(1)])), {"1_6221", "9_"})
        gone = known(1, delisted_at="2026-12-01")
        self.assertEqual(set(fetch(FakeApify([moved], log_text(5, 5)), [gone, known(2)])), {"1_6221", "2_6222"})
        memory = remembered(p1=(10.0, LONG_AGO), p2=(10.0, NOW), p9=(12.0, NOW))
        api = FakeApify([moved], log_text(3, 3), summary=shelves(3), past=[(*PREVIOUS, shelves(3))], memory=memory)
        items = fetch(api, [known(1), known(2)])
        self.assertEqual((set(items), items["1_6221"]["price"]), ({"1_6221", "2_6222"}, 12.0))


def FakeApifyRun(past):
    api = FakeApify([], log_text(11000, 11000), past=past)
    fetch(api, [known(1)])
    return api


class RetryTests(unittest.TestCase):
    def flaky(self, api, method, failures):
        def handler(request):
            if request.method == method and failures:
                problem = failures.pop()
                if isinstance(problem, Exception):
                    raise problem
                return httpx.Response(problem)
            return api(request)
        return handler

    def test_brief_errors_do_not_lose_a_paid_run(self):
        api = FakeApify([row(1)], log_text(5, 5))
        failures = [502, httpx.ReadTimeout("slow"), 503]
        with patch.object(memo23, "RETRY_WAITS", (0, 0, 0)):
            items = fetch(self.flaky(api, "GET", failures), [known(1), known(2)])
        self.assertEqual((items["1_6221"]["price"], len(items), len(api.started)), (12.0, 2, 1))

    def test_lasting_errors_still_fail(self):
        with patch.object(memo23, "RETRY_WAITS", (0, 0)), self.assertRaises(httpx.HTTPStatusError):
            fetch(self.flaky(FakeApify([], ""), "GET", [502] * 9), [known(1)])

    def test_starting_a_run_is_never_repeated(self):
        for problem in (502, httpx.ReadTimeout("slow")):
            failures = [problem, problem]
            with patch.object(memo23, "RETRY_WAITS", (0, 0)), self.assertRaises(httpx.HTTPError):
                fetch(self.flaky(FakeApify([], ""), "POST", failures), [known(1)])
            self.assertEqual(len(failures), 1)


class FullReadTests(unittest.TestCase):
    def item(self, number, **extra):
        return {"id": str(number), "name": f"Product {number}", "brand": "brand", "price": 12, "originalPrice": "15.00",
                "inStock": True, "stockLevel": "inStock", "stockQty": None, "categoryId": "FEGY1000000",
                "url": f"{SITE}/x/p/{number}?offer=o", "image": f"{PHOTO}?im=Resize=(300,300)", **extra}

    def test_lists_exactly_what_was_read_and_keeps_low_stock_available(self):
        api = FakeApify([self.item(1), self.item(2, inStock=False, stockLevel="lowStock", stockQty=4),
                         self.item(4, inStock=False, stockLevel="outOfStock")], '{"requestsFailed":0}')
        items = fetch(api, [known(1), known(2), known(3), known(4)], full=True)
        self.assertEqual({sku: item["in_stock"] for sku, item in items.items()},
                         {"1_6221": True, "2_6222": True, "4_6224": False})
        self.assertEqual({k: items["1_6221"][k] for k in ("brand", "url", "image_url", "price", "original_price")},
                         {**{k: known(1)[k] for k in ("brand", "url", "image_url")}, "price": 12.0, "original_price": 15.0})
        self.assertEqual(api.started[0][2], memo23.FULL_MAX_COST)

    def test_missed_pages_are_an_error(self):
        for text in ('{"requestsFailed":2}', "killed"):
            with self.assertRaisesRegex(RuntimeError, "missed pages"):
                fetch(FakeApify([self.item(1)], text), [known(1), known(2)], full=True)


if __name__ == "__main__":
    unittest.main()
