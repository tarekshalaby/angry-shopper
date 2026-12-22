import asyncio
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import talabat
import talabat_apify


BRANCH = talabat.STOREFRONTS["talabat"]
PRODUCT = {
    "type": "product",
    "sku": "927878",
    "barcode": "03337875597210",
    "name": "Cerave Moisturizing Lotion, 236ml",
    "price": 512,
    "originalPrice": 640,
    "inStock": True,
    "category": "Beauty",
    "subCategory": "Derma Skin Care",
    "productUrl": "https://www.talabat.com/egypt/grocery/613174/dokki-el-galaa-square/product/cerave/s/927878?aid=8208",
    "image": "https://talabat.dhmedia.io/image/cerave.jpg",
}


class ActorInputTests(unittest.TestCase):
    def test_targets_one_store_without_unneeded_add_ons(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("APIFY_PROXY_COUNTRY", None)
            payload = talabat_apify.actor_input(BRANCH, 50)
        self.assertEqual(payload["country"], "egypt")
        self.assertEqual(payload["branchIds"], ["613174"])
        self.assertNotIn("startUrls", payload)
        self.assertEqual(payload["maxRestaurants"], 1)
        self.assertEqual(payload["maxProductsPerStore"], 50)
        self.assertTrue(payload["includeGroceryProducts"])
        for field in ("includeMenu", "includeArabicNames", "includeReviews", "includeMerchantLeads", "monitorMode"):
            self.assertFalse(payload[field], field)

    def test_full_run_does_not_use_actor_default_product_cap(self):
        payload = talabat_apify.actor_input(BRANCH, None)
        self.assertEqual(payload["maxProductsPerStore"], 100_000)

    def test_residential_proxy_is_explicit_opt_in(self):
        with patch.dict(os.environ, {"APIFY_PROXY_COUNTRY": "eg"}):
            payload = talabat_apify.actor_input(BRANCH, 50)
        self.assertEqual(payload["proxy"]["apifyProxyGroups"], ["RESIDENTIAL"])
        self.assertEqual(payload["proxy"]["apifyProxyCountry"], "EG")


class ParseTests(unittest.TestCase):
    def test_maps_complete_product_and_normalizes_gtin14(self):
        item = talabat_apify.parse_item(PRODUCT)
        self.assertIsNotNone(item)
        self.assertEqual(item["sku"], "927878")
        self.assertEqual(item["barcode"], "3337875597210")
        self.assertEqual(item["price"], 512.0)
        self.assertEqual(item["original_price"], 640.0)
        self.assertEqual(item["image_url"], PRODUCT["image"])
        self.assertNotIn("branch_mask", item)

    def test_original_price_falls_back_to_current_price(self):
        row = {**PRODUCT, "originalPrice": None, "barcode": "2123456789012"}
        item = talabat_apify.parse_item(row)
        self.assertEqual(item["original_price"], item["price"])
        self.assertIsNone(item["barcode"])

    def test_stock_strings_are_not_treated_as_python_truthiness(self):
        self.assertFalse(talabat_apify.parse_item({**PRODUCT, "inStock": "false"})["in_stock"])
        self.assertTrue(talabat_apify.parse_item({**PRODUCT, "inStock": "true"})["in_stock"])

    def test_rejects_missing_or_invalid_identity_and_price(self):
        for row in (
            {**PRODUCT, "sku": ""},
            {**PRODUCT, "name": ""},
            {**PRODUCT, "price": 0},
            {**PRODUCT, "price": "not-a-number"},
        ):
            self.assertIsNone(talabat_apify.parse_item(row))


class FetchTests(unittest.TestCase):
    def test_fetches_matching_store_and_products_with_bearer_auth(self):
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if request.method == "POST" and request.url.path == "/v2/acts/scrapesage~talabat-scraper/runs":
                self.assertEqual(request.url.params["maxTotalChargeUsd"], "1")
                payload = json.loads(request.content)
                self.assertEqual(payload["maxProductsPerStore"], 50)
                return httpx.Response(
                    201,
                    json={"data": {"id": "run-1", "defaultDatasetId": "dataset-1", "status": "RUNNING"}},
                )
            if request.url.path == "/v2/actor-runs/run-1":
                return httpx.Response(200, json={"data": {"id": "run-1", "status": "SUCCEEDED"}})
            if request.url.path == "/v2/datasets/dataset-1/items":
                self.assertEqual(request.url.params["limit"], "100000")
                return httpx.Response(200, json=[
                    {"type": "restaurant", "branchId": 613174},
                    PRODUCT,
                    {"type": "review", "name": "not a product"},
                ])
            return httpx.Response(404)

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}), patch.object(talabat_apify, "POLL_INTERVAL", 0):
                return await talabat_apify.fetch_all(
                    BRANCH, max_products=50, max_cost=1,
                    transport=httpx.MockTransport(handler),
                )

        items = asyncio.run(run_test())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["sku"], "927878")
        self.assertTrue(all(request.headers["Authorization"] == "Bearer test-token" for request in requests))
        self.assertTrue(all("token" not in request.url.params for request in requests))

    def test_rejects_results_for_the_wrong_branch(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(201, json={"data": {
                    "id": "run-1", "defaultDatasetId": "dataset-1", "status": "SUCCEEDED",
                }})
            return httpx.Response(200, json=[{"type": "restaurant", "branchId": 999999}, PRODUCT])

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}):
                return await talabat_apify.fetch_all(BRANCH, transport=httpx.MockTransport(handler))

        with self.assertRaisesRegex(RuntimeError, "no matching store row"):
            asyncio.run(run_test())

    def test_failed_actor_run_never_returns_a_successful_empty_catalogue(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(201, json={"data": {
                "id": "run-1", "defaultDatasetId": "dataset-1", "status": "FAILED",
                "statusMessage": "charge limit reached",
            }})

        async def run_test():
            with patch.dict(os.environ, {"APIFY_TOKEN": "test-token"}):
                return await talabat_apify.fetch_all(BRANCH, transport=httpx.MockTransport(handler))

        with self.assertRaisesRegex(RuntimeError, "charge limit reached"):
            asyncio.run(run_test())

    def test_missing_token_fails_before_making_a_request(self):
        async def run_test():
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("APIFY_TOKEN", None)
                return await talabat_apify.fetch_all(BRANCH, transport=httpx.MockTransport(lambda request: httpx.Response(500)))

        with self.assertRaisesRegex(RuntimeError, "APIFY_TOKEN"):
            asyncio.run(run_test())


class CatalogueGuardTests(unittest.TestCase):
    def test_empty_result_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "no products"):
            talabat.validate_items("talabat", "apify", [], 50)

    def test_small_validation_run_is_allowed(self):
        talabat.validate_items("talabat", "apify", [{"sku": "one"}], 50)

    def test_unexpectedly_small_full_run_is_an_error(self):
        with self.assertRaisesRegex(RuntimeError, "incomplete talabat catalogue"):
            talabat.validate_items("talabat", "apify", [{"sku": str(n)} for n in range(5_999)], None)
        with self.assertRaisesRegex(RuntimeError, "incomplete carrefour catalogue"):
            talabat.validate_items("carrefour", "apify", [{"sku": str(n)} for n in range(6_999)], None)


if __name__ == "__main__":
    unittest.main()
