import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))

from build_catalog import Item, classify_items
from taxonomy import classify


def product(title: str, category: str = "", subcategory: str = "", n: int = 0) -> Item:
    return Item(id=f"{title}{n}", num=n, vendor="spinneys", sku=str(n), barcode=None, title=title, brand=None,
                category=category, subcategory=subcategory, url=None, image_url=None, price=10, original_price=10,
                in_stock=True, first_seen_at="", last_seen_at="")


class Rules(unittest.TestCase):
    def shelf(self, category: str, subcategory: str, title: str) -> str:
        aisle, shelf, source = classify(category, subcategory, title)
        return f"{aisle}/{shelf}" if source == "rule" else source

    def test_homeware_departments_are_left_out(self) -> None:
        for where in (("Households", "Kitchenware"), ("Households", ""), ("Households", "Tableware"),
                      ("Household Essentials", "Kitchen & Dining"), ("Home & Garden", "Tableware")):
            self.assertEqual(self.shelf(*where, "Tefal Glass Bowl, Stainless Steel"), "excluded", where)

    def test_things_for_one_use_are_in_whatever_the_department(self) -> None:
        for where in (("Kitchen, Dining & Home", "Disposable Tableware"), ("Disposables", "Disposable Tableware"),
                      ("Home, Kitchen & Garden", "Party Supplies & Single Use"), ("Households", "Party"),
                      ("Food Cupboard", "Party Accessories")):
            for title in ("Tiba Paper Cups - 25 Pieces", "Elite Plastic Forks", "Spinneys Forks Plastic Lux", "Table Cover Roll"):
                self.assertEqual(self.shelf(*where, title), "household/wraps-bags", (where, title))
            self.assertEqual(self.shelf(*where, "Kanawaty Metallic Balloons"), "excluded", where)
            self.assertEqual(self.shelf(*where, "Paper Cups with Balloon Design"), "household/wraps-bags", where)
            self.assertEqual(self.shelf(*where, "Eden Dinner Plate"), "default", where)   # for the model to judge

    def test_party_food_is_food(self) -> None:
        self.assertEqual(self.shelf("Bakery", "Party Bread", "Mini Buns"), "bakery/bread")

    def test_look_alike_words(self) -> None:
        self.assertEqual(self.shelf("Household", "", "Ariel Stain Remover"), "household/laundry")
        self.assertEqual(self.shelf("Household", "", "Stainless Steel Tumbler"), "default")
        self.assertEqual(self.shelf("Household", "", "Flash Floor Spray"), "household/cleaners")
        self.assertEqual(self.shelf("Household", "", "Energizer Flashlight"), "default")

    def test_soap_among_the_cleaning_products(self) -> None:
        self.assertEqual(self.shelf("Cleaning Products", "Bath & Soap", "Pure Hand Soap Coconut"), "beauty/bath")
        self.assertEqual(self.shelf("", "", "El Helal Squeegee, 40 cm"), "household/cleaners")


class Model(unittest.TestCase):
    """What the rules can't place is judged by its name, compared with the products that they could."""

    SHOP = [product(t, c, s, n) for n in range(20) for t, c, s in (
        ("Chlorel Bleach White", "Household", ""), ("Chlorel Floor Cleaner", "Household", ""),
        ("Eden Salad Bowl", "Home & Garden", "Tableware"), ("Eden Dinner Plate Green", "Home & Garden", "Tableware"),
        ("Life Basmati Rice", "Rice", ""), ("Life Brown Rice", "Rice", ""))]

    def sort(self, *products: Item) -> list[str | None]:
        classify_items([*self.SHOP, *products])
        return [p.aisle for p in products]

    def test_an_unmatched_product_among_the_cleaning_products(self) -> None:
        self.assertEqual(self.sort(product("Chlorel White", "Household"), product("Eden Bowl", "Household"),
                                   product("Xyz", "Household")), ["household", None, None])

    def test_a_product_without_a_department_is_left_out_only_if_that_is_clear(self) -> None:
        sure, doubtful = product("Eden Salad Bowl Green"), product("Rice Bowl White, Green")   # 64% homeware
        self.assertEqual(self.sort(sure, doubtful), [None, "pantry"])


if __name__ == "__main__":
    unittest.main()
