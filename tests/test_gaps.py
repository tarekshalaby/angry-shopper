import asyncio
import json
import random
import re
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

import branches
import breadfast
import magento
import metro
import oscar
import store_db
import talabat
from gaps import Gaps

DOWN = httpx.ReadTimeout("")


async def no_wait(_: float) -> None:
    return None


def read(scrape: Callable, answer: Callable[[httpx.Request], httpx.Response]) -> object:
    """Runs a scraper against a pretend shop. An answer of None means the shop doesn't respond."""
    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        response = answer(request)
        if response is None:
            raise DOWN
        return response

    class Client(httpx.AsyncClient):
        def __init__(self, **kw: object) -> None:
            super().__init__(**kw, transport=httpx.MockTransport(reply))

    with patch.object(httpx, "AsyncClient", Client), patch.object(asyncio, "sleep", no_wait):
        return asyncio.run(scrape())


class Saving(unittest.TestCase):
    def gone(self, seen: int, gaps: list[str]) -> int:
        """How many of a store's 20 products are marked as gone after a reading that saw the first few."""
        item = {"title": "Milk", "price": 10.0, "original_price": 10.0}
        held = {str(n): {"id": n, "sku": str(n), "delisted_at": None, "row_hash": store_db.row_hash(item), **item}
                for n in range(20)}
        db = MagicMock()
        with patch.object(store_db, "load_existing", return_value=held):
            store_db.save_products(db, "SHOP", "v", [{"sku": str(n), **item} for n in range(seen)], gaps)
        return sum(len(call.args[1]) for call in db.table().update().in_.call_args_list)

    def test_products_a_store_stopped_listing_are_gone(self) -> None:
        self.assertEqual(self.gone(20, []), 0)
        self.assertEqual(self.gone(19, []), 1)

    def test_nothing_is_gone_when_a_page_failed(self) -> None:
        self.assertEqual(self.gone(19, ["Health & Beauty, page 26"]), 0)

    def test_nothing_is_gone_when_much_is_missing(self) -> None:
        self.assertEqual(self.gone(17, []), 0)


class BigShop:
    """
    A Magento shop. Like the real ones, a search shows 10,000 products at most and then says it has a few less.
    Like Seoudi, it shows them in a new order every time it's asked, unless it's told which order to use.
    Like Spinneys, a branch may leave out what it doesn't have (`leaves_out`), but only after the search was cut off.
    """

    def __init__(self, products: int, broken: str | None = None, stocked: Callable[[int, str], bool] = lambda n, branch: True,
                 shuffles: bool = False, unsearchable: tuple[int, ...] = (), slips: tuple[int, ...] = (),
                 leaves_out: bool = False, stumbles: tuple[int, ...] = ()) -> None:
        prices = random.Random(1)
        self.prices = [round(prices.lognormvariate(4.6, 1), 2) for _ in range(products)]
        self.broken, self.stocked, self.shuffles, self.unsearchable = broken, stocked, shuffles, unsearchable
        self.leaves_out, self.slips = leaves_out, slips         # slips: only the branches' searches show these
        self.stumbles = stumbles                                # the requests it answers in another order
        self.asked: list[tuple[str, str | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        query, branch = json.loads(request.content)["query"], request.headers.get("sourcecode")
        self.asked.append((query, branch))
        asked = re.search(r'from: "([\d.]+)", to: "([\d.]+)"', query)
        low, high = map(float, asked.groups()) if asked else (0, 1e9)
        hidden = self.unsearchable if branch else self.unsearchable + self.slips
        found = [n for n, price in enumerate(self.prices) if low <= price <= high and n not in hidden]
        if numbers := re.search(r"sku: { in: (\[.*?\])", query):
            found = [n for n in map(int, json.loads(numbers[1])) if n < len(self.prices)]
        if self.shuffles or len(self.asked) in self.stumbles or "sort: { name: ASC }" not in query:
            random.shuffle(found)
        found = found[:10_000]
        if branch and self.leaves_out:
            found = [n for n in found if self.stocked(n, branch)]
        size, page = int(re.search(r"pageSize: (\d+)", query)[1]), int((re.search(r"currentPage: (\d+)", query) or "11")[1])
        shown = found[(page - 1) * size:page * size]
        if self.broken in map(str, shown) and "items" in query:
            return httpx.Response(200, json={"errors": [{"message": "Internal server error"}]})
        items = [{"sku": str(n), "name": f"- Product {n}  - ", "url_key": str(n),
                  "price_range": {"minimum_price": {"regular_price": {"value": self.prices[n]},
                                                    "final_price": {"value": self.prices[n]}}}} for n in shown]
        if "stock_status" in query:
            for item in items:
                item["stock_status"] = "IN_STOCK" if not branch or self.stocked(int(item["sku"]), branch) else "OUT_OF_STOCK"
        return httpx.Response(200, json={"data": {"products": {
            "total_count": min(len(found), 9_995), "items": items,
            "page_info": {"total_pages": -(-min(len(found), 9_995) // size)}}}})


class Magento(unittest.TestCase):
    def test_a_shop_bigger_than_a_search_is_read_whole(self) -> None:
        shop = BigShop(28_900)
        items, gaps = read(lambda: magento.fetch_store(magento.STORES["seoudi"], []), shop)
        self.assertEqual({i["sku"] for i in items}, {str(n) for n in range(28_900)})
        self.assertEqual(gaps, [])
        self.assertLess(len(shop.asked), 90)        # 58 full pages, one more per price range, and finding the ranges

    def test_a_smaller_shop_takes_one_search(self) -> None:
        shop = BigShop(8_900)
        items, _ = read(lambda: magento.fetch_store(magento.STORES["gourmet"], []), shop)
        self.assertEqual({i["title"] for i in items}, {f"Product {n}" for n in range(8_900)})
        self.assertEqual(len(shop.asked), 1 + 18)
        self.assertFalse(any("price: {" in query for query, _ in shop.asked))

    def test_branches_are_asked_about_every_product_too(self) -> None:
        shop = BigShop(12_000, stocked=lambda n, _: n % 2 == 0)
        items, _ = read(lambda: magento.fetch_store(magento.STORES["seoudi"], [{"code": "b1", "name": "Dokki", "bit": 3}]), shop)
        self.assertEqual({i["sku"] for i in items}, {str(n) for n in range(12_000)})
        self.assertFalse([i["sku"] for i in items if i["branch_mask"] != (0 if int(i["sku"]) % 2 else 8)])

    def test_a_product_we_list_is_only_gone_when_the_shop_does_not_have_its_number(self) -> None:
        shop = BigShop(1_200, unsearchable=(7, 900))        # and it stopped selling number 1200
        items, gaps = read(lambda: magento.fetch_store(
            magento.STORES["seoudi"], [{"code": "b1", "name": "Dokki", "bit": 3}], [str(n) for n in range(1_201)]), shop)
        self.assertEqual({i["sku"]: i["branch_mask"] for i in items}, {str(n): 8 for n in range(1_200)})
        self.assertEqual(gaps, [])
        self.assertEqual(len(shop.asked), 1 + 2 * (3 + 1))  # the total; then for all and for the branch: 3 pages, and by number

    def test_a_branch_that_lists_only_what_it_has_is_read_whole_too(self) -> None:
        shop = BigShop(28_900, stocked=lambda n, b: n % 3 > 0 if b == "b1" else n >= 15_000, leaves_out=True)
        places = [{"code": "b1", "name": "Dokki", "bit": 3}, {"code": "b2", "name": "Maadi", "bit": 0}]
        items, gaps = read(lambda: magento.fetch_store(magento.STORES["spinneys"], places), shop)
        self.assertEqual({i["sku"] for i in items}, {str(n) for n in range(28_900)})
        wrong = [i["sku"] for i in items if i["branch_mask"] != 8 * (int(i["sku"]) % 3 > 0) + (int(i["sku"]) >= 15_000)]
        self.assertEqual((wrong, gaps), ([], []))
        self.assertEqual({i["sku"] for i in items if not i["in_stock"]}, {str(n) for n in range(0, 15_000, 3)})
        self.assertFalse([q for q, branch in shop.asked if branch and "stock_status" in q])     # it makes Spinneys slow

    def test_a_product_only_a_branch_shows_is_asked_for_by_number(self) -> None:
        for store in ("seoudi", "hyperone"):
            shop = BigShop(1_200, slips=(7, 900), leaves_out=store == "hyperone")
            items, _ = read(lambda: magento.fetch_store(magento.STORES[store], [{"code": "b1", "name": "Dokki", "bit": 3}]), shop)
            self.assertEqual({(i["sku"], i["branch_mask"], i["price"]) for i in items if i["sku"] in ("7", "900")},
                             {("7", 8, shop.prices[7]), ("900", 8, shop.prices[900])})

    def test_one_bad_product_costs_only_its_neighbours(self) -> None:
        items, gaps = read(lambda: magento.fetch_store(magento.STORES["gourmet"], []), BigShop(1_200, broken="620"))
        self.assertEqual({str(n) for n in range(1_200)} - {i["sku"] for i in items}, {str(n) for n in range(600, 650)})
        self.assertEqual(len(gaps), 1)

    def test_a_shop_that_does_not_show_all_it_has_leaves_gaps(self) -> None:
        items, gaps = read(lambda: magento.fetch_store(magento.STORES["seoudi"], []), BigShop(28_900, shuffles=True))
        self.assertLess(len(items), 28_900)
        self.assertRegex(gaps[0], r"SEOUDI → ALL 1/\d+, second look, \d+ different products of \d+")
        self.assertGreater(len(gaps), 3)            # each price range is counted by itself

    def test_a_shop_that_changes_its_order_in_between_gets_a_second_look(self) -> None:
        shop = BigShop(1_200, stumbles=(3, 5))      # its answers: the total, pages 1 to 3, and pages 1 to 3 again
        items, gaps = read(lambda: magento.fetch_store(magento.STORES["seoudi"], []), shop)
        self.assertEqual((len(items), gaps, len(shop.asked)), (1_200, [], 1 + 2 * 3))

    def test_a_shop_that_goes_down_is_left_alone(self) -> None:
        shop = BigShop(8_900)
        requests: list[int] = []

        def answer(request: httpx.Request) -> httpx.Response | None:
            requests.append(1)
            return shop(request) if len(requests) <= 5 else None

        with self.assertRaisesRegex(RuntimeError, "3 pages in a row failed"):
            read(lambda: magento.fetch_store(magento.STORES["gourmet"], []), answer)
        self.assertEqual(len(requests), 5 + 4 * magento.MAX_RETRIES)     # the page, then three of its chunks


def metro_page(products: list[int], pages: int) -> httpx.Response:
    cards = "".join(
        f'<div class="product-card card" data-id="{n}"><a href="https://www.metro-markets.com/product/{n}"><h5>P{n}</h5></a>'
        f'<span class="after">{n}.50</span></div>' for n in products)
    return httpx.Response(200, text=f'<main>{cards}<a href="?page={pages}">last</a></main>')


@patch.object(metro, "CATEGORIES", {1: "Fruit", 2: "Milk", 3: "Soap", 4: "Tea"})
class Metro(unittest.TestCase):
    """Four shelves of three pages, two products a page: shelf 2, page 3 holds products 231 and 232."""

    BRANCHES = [{"code": str(n), "name": f"Branch {n}", "bit": n} for n in range(6)]

    def setUp(self) -> None:
        self.asked: list[str] = []

    def shop(self, fails: Callable[[str, int], bool], branch_fails: Callable[[str], bool] = lambda code: False) -> Callable:
        def answer(request: httpx.Request) -> httpx.Response | None:
            shelf, page = request.url.path.rpartition("/")[2], int(request.url.params.get("page", 1))
            if shelf == "select-my-branch":
                return httpx.Response(200, text='<input name="_token" value="t">')
            if shelf == "choose-my-branch2":
                code = dict(p.split("=") for p in request.content.decode().split("&"))["branchId"]
                self.asked.append(f"branch {code}")
                return None if branch_fails(code) else httpx.Response(200, headers={"set-cookie": f"branch={code}"})
            in_branch = "branch=" in request.headers.get("cookie", "")
            if not in_branch:
                self.asked.append(f"{shelf}/{page}")
                if fails(shelf, page):
                    return None
            products = [int(shelf) * 100 + page * 10 + n for n in (1, 2)]
            return metro_page(products[:1] if in_branch else products, 3)     # a branch has every other product
        return answer

    def test_a_failed_page_costs_only_itself_and_is_reported(self) -> None:
        items, gaps = read(metro.fetch_all, self.shop(lambda shelf, page: (shelf, page) == ("2", 2)))
        self.assertEqual(len(items), 4 * 3 * 2 - 2)
        self.assertIn("231", {i["sku"] for i in items})
        self.assertEqual(gaps, ["METRO → Milk (2), page 2"])
        self.assertEqual(self.asked.count("2/2"), metro.MAX_RETRIES)

    def test_a_site_that_is_down_is_left_alone(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "3 pages in a row failed"):
            read(metro.fetch_all, self.shop(lambda shelf, page: shelf > "1"))
        self.assertEqual(self.asked, ["1/1", "1/2", "1/3"] + [f"{n}/1" for n in (2, 3, 4) for _ in range(metro.MAX_RETRIES)])

    def test_branches_that_do_not_answer_keep_their_stock(self) -> None:
        old = {str(shelf * 100 + page * 10 + n): 0b111111 for shelf in (1, 2, 3, 4) for page in (1, 2, 3) for n in (1, 2)}
        with patch.object(metro, "rotation", lambda branches: branches):
            items, _ = read(lambda: metro.fetch_all(self.BRANCHES, old),
                            self.shop(lambda *_: False, lambda code: code in "0245"))
        masks = {i["sku"]: i["branch_mask"] for i in items}
        # 0 fails, 1 answers, 2 fails, 3 answers, 4 and 5 fail
        self.assertEqual((masks["111"], masks["112"]), (0b111111, 0b110101))

        self.asked.clear()
        with patch.object(metro, "rotation", lambda branches: branches):
            read(lambda: metro.fetch_all(self.BRANCHES, old), self.shop(lambda *_: False, lambda code: True))
        self.assertEqual({a for a in self.asked if "branch" in a}, {"branch 0", "branch 1", "branch 2"})

    def test_it_stops_in_time_for_the_other_stores(self) -> None:
        with patch.object(metro, "MINUTES", -1), self.assertRaisesRegex(RuntimeError, "out of time"):
            read(metro.fetch_all, self.shop(lambda *_: False))
        with patch.object(metro, "MINUTES", metro.MINUTES_PER_BRANCH - 1):
            read(lambda: metro.fetch_all(self.BRANCHES, {"111": 1}), self.shop(lambda *_: False))
        self.assertFalse([a for a in self.asked if "branch" in a])


class OtherStores(unittest.TestCase):
    """The second of three shelves fails: the other two are read, and it's reported."""

    def test_breadfast(self) -> None:
        def answer(request: httpx.Request) -> httpx.Response | None:
            shelf = request.url.path.rpartition("/")[2]
            if shelf == "subcategories":
                return httpx.Response(200, json={"data": {"categories": [
                    {"name": "Food", "subcategories": [{"id": n, "name": f"Shelf {n}"} for n in (1, 2, 3)]}]}})
            return None if shelf == "2" else httpx.Response(200, json=[
                {"id": f"p{shelf}", "name": {"en": "Milk"}, "price": 10, "stock": 1}])

        items, gaps = read(breadfast.fetch_all, answer)
        self.assertEqual([i["sku"] for i in items], ["p1", "p3"])
        self.assertEqual(gaps, ["BREADFAST → Food → Shelf 2"])

    def test_breadfast_turning_us_away_ends_the_reading_and_says_how(self) -> None:
        for headers, how in (({}, "refused the request"), ({"cf-mitigated": "challenge"}, "asked for a browser check")):
            asked: list[str] = []

            def answer(request: httpx.Request) -> httpx.Response:
                asked.append(request.url.path.rpartition("/")[2])
                return httpx.Response(200, json={"data": {"categories": [
                    {"name": "Food", "subcategories": [{"id": n, "name": f"Shelf {n}"} for n in (1, 2, 3)]}]}}
                ) if asked == ["subcategories"] else httpx.Response(403, headers=headers)

            with self.assertRaisesRegex(breadfast.Refused, how):
                read(breadfast.fetch_all, answer)
            self.assertEqual(asked, ["subcategories", "1"])

    def test_oscar(self) -> None:
        def answer(request: httpx.Request) -> httpx.Response | None:
            body = json.loads(request.content)
            if "LoadConfig" in request.url.path:
                return httpx.Response(200, json={"EC_Menu": [{"EnglishName": "Food", "Code": 9}]})
            if "CatalogSubs" in request.url.path:
                return httpx.Response(200, json={"Subs": [{"EnglishName": f"Shelf {n}", "Code": n} for n in (1, 2, 3)]})
            return None if body["menucode"] == "2" else httpx.Response(200, json={
                "Pagination_Data": {"TotalPages": 1}, "Products": [{"n": body["menucode"]}]})

        with patch.object(oscar, "parse_item", lambda item, *_: {"sku": item["n"]}):
            items, gaps = read(oscar.fetch_all, answer)
        self.assertEqual([i["sku"] for i in items], ["1", "3"])
        self.assertEqual(gaps, ["OSCAR → Food → Shelf 2, page 1"])

    def test_talabat(self) -> None:
        def answer(request: httpx.Request) -> httpx.Response | None:
            if request.url.host != "www.talabat.com":
                return httpx.Response(500)
            shelf = request.url.params["subCategorySlug"]
            return None if shelf == "s2" else httpx.Response(200, json={"pageProps": {"initialState": {
                "categories": [{"name": "Food", "slug": "food", "subCategories": [
                    {"name": f"Shelf {n}", "slug": f"s{n}", "count": 1} for n in (1, 2, 3)]}],
                "itemsData": {"pageCount": 1, "items": [{"id": shelf, "sku": shelf, "title": "Milk", "price": 10}]}}}})

        items, gaps = read(talabat.fetch_all, answer)
        self.assertEqual([i["sku"] for i in items], ["s1", "s3"])
        self.assertEqual(gaps, ["TALABAT → Food → Shelf 2, page 1"])


def served_by(code: str | None, name: str = "", *, on: bool = True, open: bool = True) -> dict:
    """A district as the shops describe it."""
    store = {"name": f"{code} branch ", "is_active": open, "storeSource": {"source_code": code}} if code else None
    return {"name": f"{name} ", "is_active": on, "available_store": store}


class Coverage(unittest.TestCase):
    """The weekly question which branch delivers where, for 53 places at five points each."""

    PLACES = json.loads(branches.NEIGHBOURHOODS.read_text())
    DOKKI, NOBODY = served_by("DOKI"), served_by(None)

    def ask(self, on_the_map: Callable[[int], object], stores: tuple[str, ...] = ("spinneys",),
            listed: dict[str, str] | None = None, cities: dict[str, list[dict]] | None = None) -> tuple[dict, int]:
        """`listed` are the places to look up in the store's own list, `cities` is that list."""
        asked: list[str] = []

        def post(_: object, url: str, **kw: dict) -> httpx.Response:
            asked.append(url)
            query = kw["json"]["query"]
            self.assertEqual(query.count("{"), query.count("}"), query)
            if "country" in query:
                found = [{"name": f"{name} ", "available_districts": districts} for name, districts in cities.items()]
                return httpx.Response(200, json={"data": {"country": {"available_regions": [
                    {"available_cities": found[:1]}, {"available_cities": None}, {"available_cities": found[1:]}]}}})
            found = on_the_map(len(asked))
            if found is None:
                raise DOWN
            if found == "error":
                return httpx.Response(200, json={"errors": [{"message": "Internal server error"}], "data": {"findStore": None}})
            return httpx.Response(200, json={"data": {"findStore": {"district": found}}})

        async def open_to_us(store: str) -> None:
            return None

        with (patch.object(branches.Client, "post", post), patch.object(branches, "check_rules", open_to_us),
              patch.object(branches, "LISTED", {"spinneys": listed or {}})):
            return branches.resolve(list(stores), self.PLACES), len(asked)

    def test_the_branches_a_store_names(self) -> None:
        found, _ = self.ask(lambda n: self.DOKKI if n in (3, 6, 7) else self.NOBODY)
        self.assertEqual(found["spinneys"]["branches"], {"DOKI": "DOKI branch"})
        self.assertEqual({place: codes for place, codes in found["spinneys"]["coverage"].items() if codes},
                         {p["slug"]: ["DOKI"] for p in self.PLACES[:2]})

    def test_a_store_that_names_none_keeps_what_we_saved(self) -> None:
        found, asked = self.ask(lambda n: self.NOBODY if n <= 265 else self.DOKKI, ("spinneys", "seoudi"))
        self.assertEqual((list(found), asked), (["seoudi"], 2 * 265))

    def test_a_failed_question_keeps_what_we_saved(self) -> None:
        for answer in (None, "error"):
            self.assertEqual(self.ask(lambda n: answer if n == 100 else self.DOKKI), ({}, 100))

    def test_a_store_that_is_down_does_not_hold_up_the_others(self) -> None:
        found, asked = self.ask(lambda n: None if n == 1 else self.DOKKI, ("spinneys", "seoudi"))
        self.assertEqual((list(found), asked), (["seoudi"], 1 + 265))

    CITIES = {"Zayed": [*[served_by("MAZ", f"{n}th District") for n in range(12)], *[served_by("ESTD")] * 2,
                        served_by("MOA"), *[served_by("OFF", on=False), served_by("SHUT", open=False), served_by(None)] * 3],
              "Downtown": [served_by("DOKI", "Tahrir Square"), served_by("MOK", "Abdin")]}

    def test_places_the_map_gets_wrong_are_looked_up_in_the_stores_own_list(self) -> None:
        # Two of 15 districts are enough to count for a town, one is not; closed ones never count
        places = {"sheikh-zayed": "Zayed", "downtown": "Downtown", "abdeen": "Abdin"}
        found, asked = self.ask(lambda n: served_by("SWLK") if n <= 5 else self.NOBODY, listed=places, cities=self.CITIES)
        self.assertEqual({place: codes for place, codes in found["spinneys"]["coverage"].items() if codes},
                         {self.PLACES[0]["slug"]: ["SWLK"], "sheikh-zayed": ["ESTD", "MAZ"], "downtown": ["DOKI", "MOK"],
                          "abdeen": ["MOK"]})
        self.assertEqual(asked, 265 + 1)

    def test_a_list_adds_to_the_map(self) -> None:
        found, _ = self.ask(lambda n: self.DOKKI, listed={"sheikh-zayed": "Zayed"}, cities=self.CITIES)
        self.assertEqual(found["spinneys"]["coverage"]["sheikh-zayed"], ["DOKI", "ESTD", "MAZ"])

    def test_a_place_that_left_the_list_keeps_what_we_saved(self) -> None:
        found, _ = self.ask(lambda n: self.DOKKI, listed={"downtown": "Down Town"}, cities=self.CITIES)
        self.assertEqual(found, {})

    def test_every_listed_place_is_one_of_ours(self) -> None:
        ours = {p["slug"] for p in self.PLACES}
        for store, places in branches.LISTED.items():
            self.assertLessEqual(set(places), ours, store)


class Counting(unittest.TestCase):
    def test_only_failures_in_a_row_mean_the_site_is_down(self) -> None:
        gaps = Gaps()
        for page in "abcd":
            gaps.missed(page, DOWN)
            gaps.read()
        gaps.missed("e", DOWN)
        gaps.missed("f", DOWN)
        with self.assertRaisesRegex(RuntimeError, r"3 pages in a row failed, so the site must be down: ReadTimeout\(''\)"):
            gaps.missed("g", DOWN)
        self.assertEqual(gaps, list("abcdefg"))


if __name__ == "__main__":
    unittest.main()
