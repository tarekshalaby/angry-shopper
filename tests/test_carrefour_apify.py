import asyncio
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import carrefour_apify
import talabat


OLD = {
    "sku": "512348_6223001878001",
    "barcode": "6223001878001",
    "title": "Old title",
    "brand": "Old brand",
    "category": "Old category",
    "subcategory": "Old subcategory",
    "url": "https://example.test/old",
    "image_url": "https://example.test/old.jpg",
    "price": 49.99,
    "original_price": 59.99,
    "in_stock": False,
    "delisted_at": None,
}
ROW = {
    "productId": "512348",
    "name": "Almarai Full Cream Milk - 1 Liter",
    "brand": "Almarai",
    "price": 55.99,
    "regularPrice": 55.99,
    "available": True,
    "barcode": None,
    "url": "https://www.carrefouregypt.com/mafegy/en/full-cream-milk/almarai-full-cream-milk-1l-pet/p/512348",
    "imageUrl": "https://cdn.mafrservices.com/512348_main.jpg",
}
# What the provider really sends for a product that left the store: no product ID.
EXPIRED_ROW = {
    "listingId": carrefour_apify.listing_id("512350"), "changeType": "EXPIRED",
    "expiredAt": "2026-12-27T19:35:23.811Z", "stateKey": "angryshopper-carrefour-mafegy-v1-batch-3",
}


class ActorInputTests(unittest.TestCase):
    def test_targets_egypt_grocery_categories_without_detail_pages(self):
        payload = carrefour_apify.actor_input(50)
        self.assertEqual(
            payload["categoryUrls"],
            [carrefour_apify.CATEGORY_URL_BASE + category_id for category_id in carrefour_apify.ROOT_CATEGORY_IDS],
        )
        self.assertTrue(any(url.endswith("NFEGY2010000") for url in payload["categoryUrls"]))
        self.assertFalse(any(url.endswith("NFEGY2000000") for url in payload["categoryUrls"]))
        self.assertFalse(any(url.endswith("FEGY1710000") for url in payload["categoryUrls"]))
        self.assertFalse(any(url.endswith("FEGY1620100") for url in payload["categoryUrls"]))
        self.assertFalse(any(url.endswith("FEGY1630201") for url in payload["categoryUrls"]))
        self.assertFalse(any(url.endswith("NFEGY2030000") for url in payload["categoryUrls"]))
        self.assertFalse(any(url.endswith("NFEGY3020000") for url in payload["categoryUrls"]))
        for required_id in ("FEGY1760300", "NFEGY2030500", "NFEGY2100000", "NFEGY3021315", "NFEGY3100000"):
            self.assertTrue(any(url.endswith(required_id) for url in payload["categoryUrls"]), required_id)
        self.assertEqual(len(payload["categoryUrls"]), len(set(payload["categoryUrls"])))
        self.assertNotIn("productIds", payload)
        self.assertNotIn("rayonIds", payload)
        self.assertEqual(payload["market"], "mafegy")
        self.assertEqual(payload["maxResults"], 50)
        self.assertFalse(payload["includeDetails"])
        self.assertTrue(payload["compact"])

    def test_full_run_does_not_use_actor_default_product_cap(self):
        payload = carrefour_apify.actor_input()
        self.assertEqual(payload["maxResults"], 50_000)
        self.assertTrue(payload["incrementalMode"])
        self.assertEqual(payload["stateKey"], carrefour_apify.STATE_KEY)
        self.assertFalse(payload["emitUnchanged"])
        self.assertTrue(payload["emitExpired"])

    def test_recovery_run_does_not_advance_incremental_state(self):
        payload = carrefour_apify.actor_input(category_ids=["FEGY1000000"], incremental=False)
        self.assertEqual(payload["categoryUrls"], [carrefour_apify.CATEGORY_URL_BASE + "FEGY1000000"])
        self.assertNotIn("incrementalMode", payload)
        self.assertNotIn("stateKey", payload)

    def test_maps_provider_errors_to_their_category(self):
        log = '\n'.join([
            'INFO Searching ""…', 'INFO 10 products match',
            'INFO Searching ""…', 'ERROR [CAR-2010] temporary problem',
            'INFO Searching ""…', 'ERROR [CAR-2010] temporary problem',
        ])
        self.assertEqual(
            carrefour_apify.failed_categories(log, ["one", "two", "three"]), ["two", "three"],
        )


class ParseTests(unittest.TestCase):
    def test_preserves_existing_identity_and_stable_fields(self):
        item = carrefour_apify.parse_item(ROW, OLD)
        self.assertEqual(item["sku"], OLD["sku"])
        self.assertEqual(item["barcode"], OLD["barcode"])
        self.assertEqual(item["category"], OLD["category"])
        self.assertEqual(item["subcategory"], OLD["subcategory"])
        self.assertEqual(item["title"], ROW["name"])
        self.assertEqual(item["price"], 55.99)
        self.assertTrue(item["in_stock"])

    def test_rejects_invalid_price(self):
        self.assertIsNone(carrefour_apify.parse_item({**ROW, "price": 0}, OLD))


class FetchTests(unittest.TestCase):
    def test_fetches_and_maps_known_products_with_bearer_auth(self):
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.method == "POST":
                self.assertEqual(request.url.params["maxTotalChargeUsd"], "1")
                payload = json.loads(request.content)
                self.assertEqual(len(payload["categoryUrls"]), len(carrefour_apify.ROOT_CATEGORY_IDS))
                self.assertNotIn("rayonIds", payload)
                self.assertEqual(payload["maxResults"], 50)
                self.assertNotIn("productIds", payload)
                return httpx.Response(201, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1", "status": "RUNNING",
                }})
            if request.url.path == "/v2/actor-runs/run-1":
                return httpx.Response(200, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[ROW, {"productId": "999999", "price": 1}])
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text='INFO Searching ""…')
            return httpx.Response(404)

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}), patch.object(carrefour_apify, "POLL_INTERVAL", 0):
                return await carrefour_apify.fetch_all(
                    [OLD], max_products=50, max_cost=1, transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["sku"], OLD["sku"])
        self.assertTrue(all(request.headers["Authorization"] == "Bearer test-token" for request in requests))
        self.assertTrue(all("token" not in request.url.params for request in requests))

    def test_can_resume_existing_run_without_charging_for_another_crawl(self):
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path == "/v2/actor-runs/existing-run":
                return httpx.Response(200, json={"data": {
                    "id": "existing-run", "defaultDatasetId": "dataset-1", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[ROW])
            if request.url.path == "/v2/actor-runs/existing-run/log":
                return httpx.Response(200, text='INFO Searching ""…')
            return httpx.Response(500)

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token", "APIFY_RUN_ID": "existing-run"}):
                return await carrefour_apify.fetch_all(
                    [OLD], transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual(items[0]["sku"], OLD["sku"])
        self.assertTrue(all(request.method == "GET" for request in requests))

    def test_merges_explicit_recovery_runs_without_starting_another_crawl(self):
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path in {
                "/v2/actor-runs/existing-run", "/v2/actor-runs/recovery-run",
            }:
                run_id = request.url.path.rsplit("/", 1)[-1]
                return httpx.Response(200, json={"data": {
                    "id": run_id, "defaultDatasetId": f"dataset-{run_id}", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/datasets/dataset-existing-run/items":
                return httpx.Response(200, json=[ROW])
            if request.url.path == "/v2/datasets/dataset-recovery-run/items":
                return httpx.Response(200, json=[{**ROW, "productId": "999999", "name": "Recovered product"}])
            if request.url.path.endswith("/log"):
                return httpx.Response(200, text='Searching ""…')
            return httpx.Response(500)

        async def run_test():
            with patch.dict(os.environ, {
                "APIFY_TOKEN": "test-token", "APIFY_RUN_ID": "existing-run,recovery-run",
            }):
                return await carrefour_apify.fetch_all([OLD], transport=httpx.MockTransport(handler))

        items = asyncio.run(run_test())
        self.assertEqual({item["sku"] for item in items}, {OLD["sku"], "999999_"})
        self.assertTrue(all(request.method == "GET" for request in requests))

    def test_replays_incremental_delta_with_carry_forward_and_no_new_crawl(self):
        unchanged = {**OLD, "sku": "512349_0000000000001"}
        expired = {**OLD, "sku": "512350_0000000000002"}
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.url.path == "/v2/actor-runs/delta-run":
                return httpx.Response(200, json={"data": {
                    "id": "delta-run", "defaultDatasetId": "dataset-delta", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/datasets/dataset-delta/items":
                return httpx.Response(200, json=[
                    {**ROW, "changeType": "UPDATED"},
                    EXPIRED_ROW,
                ])
            if request.url.path == "/v2/actor-runs/delta-run/log":
                return httpx.Response(200, text=(
                    'Loaded prior state: 2 active products\nIncremental complete {"emitted":2}'
                ))
            return httpx.Response(500)

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token", "APIFY_RUN_ID": "delta-run"}):
                return await carrefour_apify.fetch_all(
                    [OLD, unchanged, expired], transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        by_sku = {item["sku"]: item for item in items}
        self.assertEqual(set(by_sku), {OLD["sku"], unchanged["sku"]})
        self.assertEqual(by_sku[OLD["sku"]]["price"], 55.99)
        self.assertTrue(all(request.method == "GET" for request in requests))

    def test_validation_cap_does_not_truncate_existing_product_mapping(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                self.assertEqual(json.loads(request.content)["maxResults"], 1)
                return httpx.Response(201, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text='INFO Searching ""…')
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[ROW])
            return httpx.Response(500)

        async def run_test():
            unrelated = {**OLD, "sku": "1_0000000000000"}
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}):
                return await carrefour_apify.fetch_all(
                    [unrelated, OLD], max_products=1, transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual([item["sku"] for item in items], [OLD["sku"]])

    def test_rejects_empty_or_wholly_unmatched_results(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(201, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text='INFO Searching ""…')
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[{"productId": "999999", "price": 1}])
            return httpx.Response(500)

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}):
                return await carrefour_apify.fetch_all(
                    [OLD], max_products=50, transport=httpx.MockTransport(handler),
                )

        with self.assertRaisesRegex(RuntimeError, "no usable Carrefour products"):
            asyncio.run(run_test())

    def test_retries_only_failed_categories_and_merges_their_rows(self):
        posts = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                posts.append(json.loads(request.content))
                number = len(posts)
                return httpx.Response(201, json={"data": {
                    "id": f"run-{number}", "defaultDatasetId": f"dataset-{number}",
                    "status": "SUCCEEDED", "usageTotalUsd": 0.1,
                }})
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text='Searching ""…\nERROR [CAR-2010]\nSearching ""…\n2 products match')
            if request.url.path == "/v2/actor-runs/run-2/log":
                return httpx.Response(200, text='Searching ""…\n1 products match')
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[])
            if request.url.path == "/v2/datasets/dataset-2/items":
                return httpx.Response(200, json=[ROW])
            return httpx.Response(500)

        async def run_test():
            with (
                patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}),
                patch.object(carrefour_apify, "ROOT_CATEGORY_IDS", ["one", "two"]),
                patch.object(carrefour_apify.asyncio, "sleep", return_value=None),
            ):
                return await carrefour_apify.fetch_all([OLD], transport=httpx.MockTransport(handler))

        items = asyncio.run(run_test())
        self.assertEqual(len(items), 1)
        self.assertEqual(len(posts), 2)
        self.assertEqual(
            posts[1]["categoryUrls"], [carrefour_apify.CATEGORY_URL_BASE + "one"],
        )
        self.assertNotIn("incrementalMode", posts[1])

    def test_incremental_delta_carries_unchanged_and_honours_expiry(self):
        unchanged = {**OLD, "sku": "512349_0000000000001"}
        expired = {**OLD, "sku": "512350_0000000000002"}
        delisted = {**OLD, "sku": "512351_0000000000003", "delisted_at": "2026-12-01"}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                self.assertTrue(json.loads(request.content)["incrementalMode"])
                return httpx.Response(201, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1",
                    "status": "SUCCEEDED", "usageTotalUsd": 0.1,
                }})
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text='Searching ""…')
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[
                    {**ROW, "changeType": "UPDATED"},
                    EXPIRED_ROW,
                ])
            return httpx.Response(500)

        async def run_test():
            with (
                patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}),
                patch.object(carrefour_apify, "ROOT_CATEGORY_IDS", ["one"]),
            ):
                return await carrefour_apify.fetch_all(
                    [OLD, unchanged, expired, delisted], transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        by_sku = {item["sku"]: item for item in items}
        self.assertEqual(set(by_sku), {OLD["sku"], unchanged["sku"]})
        self.assertEqual(by_sku[OLD["sku"]]["price"], 55.99)
        self.assertEqual(by_sku[unchanged["sku"]]["price"], unchanged["price"])

    def test_batches_have_bounded_sizes_distinct_states_and_shared_cap(self):
        posts = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                posts.append({
                    "payload": json.loads(request.content),
                    "cap": float(request.url.params["maxTotalChargeUsd"]),
                })
                number = len(posts)
                return httpx.Response(201, json={"data": {
                    "id": f"run-{number}", "defaultDatasetId": f"dataset-{number}",
                    "status": "SUCCEEDED", "usageTotalUsd": 0.2,
                }})
            if request.url.path.endswith("/log"):
                return httpx.Response(200, text=carrefour_apify.BASELINE_LOG_MESSAGE)
            if request.url.path.startswith("/v2/datasets/"):
                return httpx.Response(200, json=[ROW])
            return httpx.Response(500)

        async def run_test():
            with (
                patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}),
                patch.object(carrefour_apify, "ROOT_CATEGORY_IDS", ["a", "b", "c", "d", "e"]),
                patch.object(carrefour_apify, "INCREMENTAL_BATCH_SIZE", 2),
            ):
                return await carrefour_apify.fetch_all(
                    [OLD], max_cost=1, transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual(len(items), 1)
        self.assertEqual([len(post["payload"]["categoryUrls"]) for post in posts], [2, 2, 1])
        self.assertEqual(
            [post["payload"]["stateKey"] for post in posts],
            [f"{carrefour_apify.STATE_KEY}-batch-{number}" for number in (1, 2, 3)],
        )
        for post, expected_cap in zip(posts, (1, 0.8, 0.6)):
            self.assertAlmostEqual(post["cap"], expected_cap)

    def test_aggregate_cost_cap_stops_before_starting_another_batch(self):
        posts = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                posts.append(json.loads(request.content))
                number = len(posts)
                return httpx.Response(201, json={"data": {
                    "id": f"run-{number}", "defaultDatasetId": f"dataset-{number}",
                    "status": "SUCCEEDED", "usageTotalUsd": 0.6,
                }})
            if request.url.path.endswith("/log"):
                return httpx.Response(200, text=carrefour_apify.BASELINE_LOG_MESSAGE)
            if request.url.path.startswith("/v2/datasets/"):
                return httpx.Response(200, json=[])
            return httpx.Response(500)

        async def run_test():
            with (
                patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}),
                patch.object(carrefour_apify, "ROOT_CATEGORY_IDS", ["one", "two", "three"]),
                patch.object(carrefour_apify, "INCREMENTAL_BATCH_SIZE", 1),
            ):
                return await carrefour_apify.fetch_all(
                    [OLD], max_cost=1, transport=httpx.MockTransport(handler),
                )

        with self.assertRaisesRegex(RuntimeError, "cost cap"):
            asyncio.run(run_test())
        self.assertEqual(len(posts), 2)

    def test_complete_first_baselines_do_not_carry_missing_products(self):
        unchanged = {**OLD, "sku": "512349_0000000000001"}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                number = 1 if not hasattr(handler, "calls") else handler.calls + 1
                handler.calls = number
                return httpx.Response(201, json={"data": {
                    "id": f"run-{number}", "defaultDatasetId": f"dataset-{number}",
                    "status": "SUCCEEDED",
                }})
            if request.url.path.endswith("/log"):
                return httpx.Response(200, text=carrefour_apify.BASELINE_LOG_MESSAGE)
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[{**ROW, "changeType": "NEW"}])
            if request.url.path == "/v2/datasets/dataset-2/items":
                return httpx.Response(200, json=[])
            return httpx.Response(500)

        async def run_test():
            with (
                patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}),
                patch.object(carrefour_apify, "ROOT_CATEGORY_IDS", ["one", "two"]),
                patch.object(carrefour_apify, "INCREMENTAL_BATCH_SIZE", 1),
            ):
                return await carrefour_apify.fetch_all(
                    [OLD, unchanged], transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual([item["sku"] for item in items], [OLD["sku"]])

    def test_mixed_batch_baselines_conservatively_carry_missing_products(self):
        unchanged = {**OLD, "sku": "512349_0000000000001"}
        posts = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                posts.append(json.loads(request.content))
                number = len(posts)
                return httpx.Response(201, json={"data": {
                    "id": f"run-{number}", "defaultDatasetId": f"dataset-{number}",
                    "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text=carrefour_apify.BASELINE_LOG_MESSAGE)
            if request.url.path == "/v2/actor-runs/run-2/log":
                return httpx.Response(200, text='Searching ""…')
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[{**ROW, "changeType": "NEW"}])
            if request.url.path == "/v2/datasets/dataset-2/items":
                return httpx.Response(200, json=[])
            return httpx.Response(500)

        async def run_test():
            with (
                patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}),
                patch.object(carrefour_apify, "ROOT_CATEGORY_IDS", ["one", "two"]),
                patch.object(carrefour_apify, "INCREMENTAL_BATCH_SIZE", 1),
            ):
                return await carrefour_apify.fetch_all(
                    [OLD, unchanged], transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual({item["sku"] for item in items}, {OLD["sku"], unchanged["sku"]})

    def test_reuses_exact_title_and_adds_stable_new_source_identities(self):
        renamed = {**OLD, "sku": "1_0000000000001", "title": "Renamed old product"}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(201, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1", "status": "SUCCEEDED",
                }})
            if request.url.path == "/v2/actor-runs/run-1/log":
                return httpx.Response(200, text='Searching ""…')
            if request.url.path == "/v2/datasets/dataset-1/items":
                return httpx.Response(200, json=[
                    ROW,
                    {**ROW, "productId": "999999", "name": "Renamed old product"},
                    {**ROW, "productId": "888888", "name": "New direct product", "barcode": None},
                ])
            return httpx.Response(500)

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}):
                return await carrefour_apify.fetch_all(
                    [OLD, renamed], max_products=50, transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        by_sku = {item["sku"]: item for item in items}
        self.assertEqual(set(by_sku), {OLD["sku"], renamed["sku"], "888888_"})
        self.assertIsNone(by_sku["888888_"]["barcode"])
        self.assertEqual(by_sku["888888_"]["title"], "New direct product")

    def test_missing_token_fails_before_making_a_request(self):
        async def run_test():
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("APIFY_TOKEN", None)
                return await carrefour_apify.fetch_all([OLD], transport=httpx.MockTransport(lambda request: httpx.Response(500)))

        with self.assertRaisesRegex(RuntimeError, "APIFY_TOKEN"):
            asyncio.run(run_test())


    def test_logs_change_types_and_provider_summary(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/log"):
                return httpx.Response(200, text='Loaded prior state: 9 active products\nother line')
            return httpx.Response(200, json=[{"changeType": "UPDATED"}, {"changeType": "EXPIRED"}, {}])

        async def run_test():
            async with httpx.AsyncClient(
                base_url=carrefour_apify.API_BASE, transport=httpx.MockTransport(handler),
            ) as client:
                await carrefour_apify.run_output(
                    client, {"id": "r", "defaultDatasetId": "d", "status": "SUCCEEDED"}, [],
                )

        with self.assertLogs("carrefour.apify", "INFO") as logs:
            asyncio.run(run_test())
        output = "\n".join(logs.output)
        self.assertIn("EXPIRED 1, NONE 1, UPDATED 1", output)
        self.assertIn("provider: Loaded prior state: 9 active products", output)
        self.assertNotIn("other line", output)
        self.assertIn("1 incremental rows have no changeType", output)


class ExpiredTests(unittest.TestCase):
    def test_listing_id_matches_the_provider(self):
        # Product 616014, as returned by run hri1c5gEPJhKHRVDh.
        self.assertEqual(carrefour_apify.listing_id("616014"),
                         "39397ef77beba0a23712ba0b14bc3a9073b770bd75d8632f73d88179d52f6759")

    def test_listed_row_beats_expired_within_a_crawl_but_not_across_replayed_ones(self):
        live = {"productId": "512350", "changeType": "NEW"}
        for order in ([live, EXPIRED_ROW], [EXPIRED_ROW, live]):
            merged = {}
            carrefour_apify.merge_rows(merged, order)
            self.assertEqual(list(merged.values()), [live])
        merged = {}
        carrefour_apify.merge_rows(merged, [live, EXPIRED_ROW], chronological=True)
        self.assertEqual(list(merged.values()), [EXPIRED_ROW])

    def delta(self, known, rows):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/log"):
                return httpx.Response(200, text="Loaded prior state: 2 active products")
            if request.url.path.endswith("/items"):
                return httpx.Response(200, json=rows)
            return httpx.Response(200, json={"data": {
                "id": "delta", "defaultDatasetId": "d", "status": "SUCCEEDED"}})

        with patch.dict(os.environ, {"APIFY_TOKEN": "t", "APIFY_RUN_ID": "delta"}):
            items = asyncio.run(carrefour_apify.fetch_all(known, transport=httpx.MockTransport(handler)))
        return {item["sku"]: item for item in items}

    def test_expiry_of_a_replaced_storefront_id_keeps_the_product(self):
        moved = {**OLD, "sku": "512350_1", "url": "https://www.carrefouregypt.com/mafegy/en/x/p/777"}
        self.assertEqual(set(self.delta([OLD, moved], [EXPIRED_ROW])), {OLD["sku"], "512350_1"})
        gone = {"listingId": carrefour_apify.listing_id("777"), "changeType": "EXPIRED"}
        self.assertEqual(set(self.delta([OLD, moved], [gone])), {OLD["sku"]})

    def test_title_match_needs_the_old_product_to_be_gone(self):
        old = {**OLD, "title": ROW["name"]}
        new = {**ROW, "productId": "777", "changeType": "NEW"}
        both = self.delta([old], [new])
        self.assertEqual({sku: item["price"] for sku, item in both.items()}, {old["sku"]: 49.99, "777_": 55.99})
        expired = {"listingId": carrefour_apify.listing_id("512348"), "changeType": "EXPIRED"}
        for renamed in (self.delta([old], [new, expired]), self.delta([{**old, "delisted_at": "2026-12-26"}], [new])):
            self.assertEqual({sku: item["price"] for sku, item in renamed.items()}, {old["sku"]: 55.99})


class OncePerDayTests(unittest.TestCase):
    def run_main(self, hours, *extra):
        db = MagicMock()
        args = ["talabat.py", "--store", "carrefour", "--source", "apify-maf", *extra]
        with (
            patch.dict(os.environ, {"SUPABASE_URL": "x", "SUPABASE_KEY": "x"}),
            patch.object(sys, "argv", args),
            patch.object(talabat, "create_client", return_value=db),
            patch.object(talabat, "last_success", return_value=(
                hours and datetime.now(timezone.utc) - timedelta(hours=hours))),
            patch.object(talabat, "fetch_product_rows", return_value=[OLD]),
            patch.object(talabat, "fetch_source", new=AsyncMock(return_value=([OLD], []))) as fetch,
            patch.object(talabat, "validate_items"),
            patch.object(talabat, "start_run", return_value="run"),
            patch.object(talabat, "save_products", return_value=0),
            patch.object(talabat, "finish_run"),
        ):
            self.assertEqual(talabat.main(), 0)
        return fetch.await_count

    def test_recent_success_skips_the_paid_crawl(self):
        self.assertEqual(self.run_main(9.5, "--min-hours", "18"), 0)

    def test_crawls_when_old_missing_or_not_limited(self):
        self.assertEqual(self.run_main(23.4, "--min-hours", "18"), 1)
        self.assertEqual(self.run_main(None, "--min-hours", "18"), 1)
        self.assertEqual(self.run_main(1.0), 1)


if __name__ == "__main__":
    unittest.main()
