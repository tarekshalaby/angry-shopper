"""
One shared aisle/shelf taxonomy for all stores.

Classification happens in two passes:
  1. classify() — rules. Sub-category overrides, then the store's top-level category
     (mapped to one or more candidate aisles), then keyword rules on
     "sub-category | title" pick the shelf. Returns how confident the answer is.
  2. ShelfModel — a naive Bayes model over title words, trained on the products the
     rules classified confidently (including excluded non-grocery items). It fills in
     products whose store category was a promotion or missing, and picks the shelf when
     no keyword rule matched.
"""

import math
import re
from collections import Counter, defaultdict
from typing import Literal

Source = Literal["rule", "default", "unknown", "excluded"]

# (slug, label, [(shelf slug, shelf label), ...]) — order is display order.
AISLES: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("fruit-veg", "Fruit & Veg", [
        ("fruit", "Fruit"), ("vegetables", "Vegetables"), ("herbs-salad", "Herbs & Salad"),
    ]),
    ("meat-fish", "Meat, Poultry & Fish", [
        ("beef-lamb", "Beef & Lamb"), ("poultry", "Chicken & Poultry"),
        ("fish-seafood", "Fish & Seafood"), ("cold-cuts", "Cold Cuts"),
    ]),
    ("dairy-eggs", "Dairy & Eggs", [
        ("milk", "Milk"), ("yogurt", "Yogurt & Rayeb"), ("cheese", "Cheese"),
        ("butter-cream", "Butter, Cream & Labneh"), ("eggs", "Eggs"),
    ]),
    ("bakery", "Bakery", [
        ("bread", "Bread & Toast"), ("pastries-cakes", "Pastries & Cakes"),
    ]),
    ("breakfast", "Breakfast & Spreads", [
        ("cereal", "Cereal & Oats"), ("honey-jam", "Honey & Jam"),
        ("spreads", "Spreads, Halawa & Tahini"),
    ]),
    ("pantry", "Food Cupboard", [
        ("rice-grains", "Rice, Beans & Grains"), ("pasta-noodles", "Pasta & Noodles"),
        ("oil-ghee", "Oil & Ghee"), ("baking", "Sugar, Flour & Baking"),
        ("canned", "Canned & Jarred"), ("sauces", "Sauces & Condiments"),
        ("spices", "Spices & Salt"), ("pickles-olives", "Pickles & Olives"),
    ]),
    ("snacks", "Snacks & Sweets", [
        ("chips", "Chips & Salty Snacks"), ("chocolate", "Chocolate"),
        ("biscuits-cakes", "Biscuits & Cakes"), ("sweets-gum", "Sweets & Gum"),
        ("nuts-dried", "Nuts, Dates & Dried Fruit"), ("bars", "Protein & Cereal Bars"),
    ]),
    ("drinks", "Drinks", [
        ("water", "Water"), ("soft-drinks", "Soft Drinks"), ("juice", "Juice"),
        ("energy-sports", "Energy & Sports"), ("other-drinks", "Iced Tea, Syrups & More"),
    ]),
    ("coffee-tea", "Coffee & Tea", [
        ("coffee", "Coffee"), ("tea", "Tea"), ("cocoa-creamer", "Cocoa & Creamers"),
    ]),
    ("frozen", "Frozen", [
        ("frozen-veg", "Vegetables & Fries"), ("frozen-meat", "Meat, Chicken & Fish"),
        ("frozen-meals", "Ready Meals & Pastry"), ("ice-cream", "Ice Cream"),
    ]),
    ("household", "Cleaning & Household", [
        ("laundry", "Laundry"), ("dishwashing", "Dishwashing"), ("cleaners", "Cleaners"),
        ("paper", "Tissues & Paper"), ("wraps-bags", "Foil, Wraps & Bags"),
        ("air-pest", "Air Fresheners & Insect Spray"),
    ]),
    ("beauty", "Health & Beauty", [
        ("hair", "Hair Care"), ("skin", "Skin & Face"), ("bath", "Soap & Shower"),
        ("oral", "Oral Care"), ("deodorant", "Deodorant & Perfume"), ("shaving", "Shaving"),
        ("feminine", "Feminine Care"), ("health", "Health & Vitamins"),
    ]),
    ("baby", "Baby", [
        ("diapers", "Diapers & Wipes"), ("baby-food", "Baby Food & Formula"),
        ("baby-care", "Baby Care"),
    ]),
    ("pets", "Pets", [
        ("pet-food", "Pet Food"), ("pet-care", "Pet Care"),
    ]),
]


def _rx(*words: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(words) + r")", re.I)


# Departments we don't cover at all. ("Households" is Spinneys' homeware; its cleaning products are elsewhere.)
EXCLUDED = _rx(
    "electronic", "toy", "home & garden", "home, kitchen", "kitchen, dining", "icon\\b",
    "stationar", "grills", "weber", "car accessor", "furniture$", "beach basics", "inflatable",
    "cooking tools", "tableware$", "appliance", "mobile", "garden", "textile", "homeware",
    "home decor", "christmas decoration", "tobacco", "stationer", "games?$", "households$",
    "kitchen & dining",
)

# Party shelves, whatever their department: cups, plates and cutlery for one use are ours, decorations aren't.
PARTY = _rx("party$", "party (?:supplies|accessories)", "single use", "disposable tableware")
DECORATIONS = _rx("ball?oons?", "helium", "candles?", "decorations?", "horns?\\b", "hats?\\b", "masks\\b", "christmas")

# Store top-level category → candidate aisles, most likely first.
TOP_CATEGORY: list[tuple[re.Pattern[str], list[str]]] = [
    (_rx("frozen", "ice cream", "desserts$"), ["frozen"]),
    (_rx("baby"), ["baby"]),
    (_rx("pet"), ["pets"]),
    (_rx("fruit", "vegetable"), ["fruit-veg", "snacks"]),
    (_rx("deli", "chilled"), ["meat-fish", "dairy-eggs", "pantry", "breakfast"]),
    (_rx("eggs & cheese"), ["dairy-eggs", "pantry", "breakfast"]),
    (_rx("meat", "poultry", "butcher", "seafood", "fish", "cold cut"), ["meat-fish"]),
    (_rx("dairy", "egg", "cheese", "milk$"), ["dairy-eggs", "breakfast"]),
    (_rx("bakery", "bread"), ["bakery"]),
    (_rx("coffee", "tea\\b", "hot drink"), ["coffee-tea"]),
    (_rx("beverage", "drinks", "water", "juice"), ["drinks", "coffee-tea"]),
    (_rx("snack", "sweets\\b", "chocolate", "biscuit", "chips", "confection", "candy"),
     ["snacks", "breakfast"]),
    (_rx("breakfast", "spreads?\\b"), ["breakfast"]),
    (_rx("cupboard", "pantry", "commodit", "canned", "home bake", "spice", "grocery", "rice",
         "pasta", "oil", "herbs", "condiment", "cooking & baking"),
     ["pantry", "breakfast", "snacks", "coffee-tea"]),
    (_rx("cleaning", "household", "laundry", "disposable", "paper", "tissue", "home & fabric"),
     ["household"]),
    (_rx("health &", "health and", "health care", "beauty", "personal care", "ladies",
         "cosmetic", "fragrance", "pharma"), ["beauty"]),
    (_rx("sweeteners?"), ["pantry"]),
]

# Keyword rules per aisle: (shelf, pattern), matched against "sub-category | title".
# Within an aisle, earlier rules win.
RULES: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "frozen": [
        ("ice-cream", _rx("ice cream", "gelato", "popsicle", "mochi", "sorbet", "cones?\\b",
                          "magnum", "frozen yogh?urt", "ice cream tub", "sticks & popsicles")),
        ("frozen-meals", _rx("pizza", "pasta", "pastry", "dough", "sambousek", "spring roll",
                             "kobeba", "kibbeh", "meal", "appetizer", "starter", "finger food",
                             "oriental", "bread", "waffle", "pancake", "ice cubes", "lasagna",
                             "feteer", "goulash", "hawawshi", "bakery", "brownie", "cake",
                             "dessert", "croissant")),
        ("frozen-meat", _rx("meat", "poultry", "chicken", "beef", "fish", "seafood", "shrimp",
                            "prawn", "burger", "hot dog", "nugget", "pane", "fillet", "kofta",
                            "sausage", "wings", "liver", "calamari", "squid", "lamb", "veal",
                            "duck", "turkey", "strips", "shellfish", "fingers")),
        ("frozen-veg", _rx("veg", "fruit", "fries", "corn", "peas", "beans", "okra", "molokhia",
                           "spinach", "mixed", "chickpea", "potato", "onion rings", "berries",
                           "artichoke", "broccoli", "cauliflower", "carrot")),
    ],
    "baby": [
        ("diapers", _rx("diaper", "nappies", "wipes", "pampers", "molfix", "huggies", "pants",
                        "size \\d")),
        ("baby-food", _rx("formula", "baby (?:food|cereal|milk|snack)", "puree", "cerelac",
                          "bebelac", "aptamil", "nan\\b", "similac", "s-26", "food",
                          "cereal", "infant", "snack", "jar\\b", "biscuit")),
        ("baby-care", _rx("shampoo", "lotion", "oil", "powder", "cream", "soap", "bath",
                          "bottle", "pacifier", "care")),
    ],
    "pets": [
        ("pet-food", _rx("food", "kibble", "whiskas", "pedigree", "friskies", "royal canin",
                         "felix", "treats?", "strips", "wet", "dry")),
        ("pet-care", _rx("litter", "collar", "leash", "harness", "toy", "groom", "shampoo",
                         "bowl", "accessor", "supplies")),
    ],
    "coffee-tea": [
        ("cocoa-creamer", _rx("coffee ?mate", "creamer", "cocoa", "hot chocolate", "sahlab",
                              "nesquik", "ovaltine", "milo\\b")),
        ("coffee", _rx("coffee", "nescafe", "espresso", "capsule", "cappuccino", "latte",
                       "mocha", "nespresso", "dolce gusto", "arabica", "abu auf", "lavazza",
                       "illy\\b", "beans")),
        ("tea", _rx("tea\\b", "teas\\b", "herbal", "infusion", "chamomile", "anise", "hibiscus",
                    "karkade", "matcha", "lipton", "ahmad", "arosa", "isis\\b", "twinings",
                    "mint", "sage", "cinnamon", "karak")),
    ],
    "drinks": [
        ("energy-sports", _rx("energy", "red ?bull", "sting\\b", "monster", "power ?horse",
                              "sports? drink", "isotonic", "gatorade", "powerade", "v7")),
        ("water", _rx("water\\b", "mineral", "aquafina", "pure life", "baraka", "dasani",
                      "siwa", "hayat")),
        ("soft-drinks", _rx("soft drink", "cola", "pepsi", "sprite", "7 ?up", "fanta",
                            "mirinda", "schweppes", "soda", "sparkling", "moussy", "birell",
                            "malt", "fayrouz", "barbican", "tonic", "ginger ale", "multipack",
                            "spiro spathis")),
        ("juice", _rx("juice", "nectar", "smoothie", "lemonade", "beyti", "lamar", "fresh juice",
                      "juhayna pure", "orange drink", "fruit drink")),
        ("other-drinks", _rx("iced tea", "ice tea", "syrup", "powder", "tang\\b", "drink",
                             "shots?\\b", "kombucha", "sobia", "tamr", "qamar")),
    ],
    "dairy-eggs": [
        ("eggs", _rx("eggs?\\b")),
        ("yogurt", _rx("yogh?urt", "rayeb", "laban\\b", "zabadi", "activia", "drinkable",
                       "pudding", "greek", "kefir", "skyr")),
        ("butter-cream", _rx("labneh", "ghee", "butter", "whipping", "cooking cream",
                             "sour cream", "condensed", "qishta", "eshta", "evaporated",
                             "fresh cream")),
        ("cheese", _rx("cheese", "feta", "gouda", "cheddar", "mozzarella", "rumi", "romy",
                       "roumy", "istanbuli", "istanbolly", "halloumi", "parmesan", "brie",
                       "camembert", "edam", "emmental", "mish\\b", "triangle", "slices",
                       "domiaty", "baramily", "barameli", "ricotta", "mascarpone",
                       "dutch$", "italian$", "swiss", "mediterranean$", "balkan$",
                       "artisanal$", "packaged$", "platters$")),
        ("milk", _rx("milk", "full cream", "skimmed", "lactose", "long life", "almond drink",
                     "oat drink", "soy drink", "alpro", "plant based")),
        ("butter-cream", _rx("cream")),
    ],
    "meat-fish": [
        ("cold-cuts", _rx("cold cut", "salami", "pastrami", "luncheon", "mortadella",
                          "smoked turkey", "smoked", "bresaola", "pepperoni", "sausage",
                          "hot dog", "basterma", "bastirma", "ham\\b", "roast beef",
                          "beef & chicken$")),
        ("fish-seafood", _rx("fish", "salmon", "shrimp", "prawn", "seafood", "tilapia", "bolti",
                             "sea bass", "bass\\b", "calamari", "squid", "crab", "mackerel",
                             "sardine", "herring", "mullet", "fesikh", "caviar", "meagre",
                             "bream", "denis", "loukoz", "tuna")),
        ("poultry", _rx("chicken", "poultry", "turkey", "duck", "quail", "pigeon", "rabbit",
                        "wings", "drumstick", "thigh", "breast", "shish tawook", "liver")),
        ("beef-lamb", _rx("beef", "lamb", "veal", "meat", "mince", "kofta", "steak", "burger",
                          "escalope", "camel", "angus", "roast", "cubes", "neck", "shank",
                          "ribs", "chops", "sheep", "goat")),
    ],
    "fruit-veg": [
        ("herbs-salad", _rx("herb", "parsley", "coriander", "dill", "mint", "basil", "rocca",
                            "rocket", "arugula", "lettuce", "salad", "leaves", "leafy",
                            "spinach", "molokhia", "watercress", "thyme", "rosemary",
                            "greens", "kale", "slaw")),
        ("fruit", _rx("fruit", "apple", "banana", "orange", "mandarin", "grape", "mango",
                      "strawberr", "berries", "blueberr", "melon", "peach", "plum", "pear",
                      "kiwi", "guava", "pomegranate", "lemon", "lime", "avocado", "fig\\b",
                      "apricot", "pineapple", "cherr", "persimmon", "kaki", "dates?\\b",
                      "coconut", "passion", "dragon", "nectarine", "cantaloupe")),
        ("vegetables", _rx("vegetable", "veg\\b", "veggies", "tomato", "potato", "onion",
                           "garlic", "cucumber", "carrot", "pepper", "capsicum", "zucchini",
                           "courgette", "eggplant", "aubergine", "okra", "cabbage",
                           "cauliflower", "broccoli", "beans", "peas", "corn", "mushroom",
                           "beet", "radish", "celery", "ginger", "colocasia", "artichoke",
                           "leek", "pumpkin", "squash", "turnip", "asparagus")),
    ],
    "bakery": [
        ("pastries-cakes", _rx("croissant", "pastr", "cake", "muffin", "donut", "doughnut",
                               "pie\\b", "pies", "tart", "brioche", "pain au", "danish",
                               "cinnamon roll", "madeleine", "cupcake", "brownie",
                               "oriental dessert", "basbousa", "konafa", "kunafa", "baklava",
                               "feteer", "fatayer", "manaqish", "manakish", "cookie")),
        ("bread", _rx("bread", "toast", "baguette", "loaf", "loaves", "bun", "rolls",
                      "tortilla", "wrap", "pita", "balady", "baladi", "shami", "sourdough",
                      "bagel", "rusk", "breadstick", "fino", "ciabatta", "focaccia",
                      "crackers", "sandwich")),
    ],
    "breakfast": [
        ("cereal", _rx("cereal", "corn flakes", "cornflakes", "oat", "muesli", "granola",
                       "kellogg", "fitness", "coco pops", "crunch", "flakes", "krispies")),
        ("honey-jam", _rx("honey", "jam\\b", "jams", "marmalade", "molasses", "asal",
                          "date syrup", "preserve")),
        ("spreads", _rx("spread", "nutella", "peanut butter", "halawa", "halva", "tahini",
                        "tahina", "lotus", "biscoff", "chocolate cream", "hazelnut cream")),
    ],
    "pantry": [
        ("canned", _rx("tuna", "sardine", "salmon", "mackerel", "anchov", "in (?:sunflower |olive |vegetable )?oil",
                       "in brine", "in water")),
        ("oil-ghee", _rx("oil\\b", "oils\\b", "ghee", "samna", "vegetable fat", "shortening")),
        ("sauces", _rx("sauce", "ketchup", "mayonnaise", "mayo", "mustard", "dressing",
                       "vinegar", "pesto", "salsa", "dip\\b", "dips", "marinade", "soy",
                       "sriracha", "tabasco", "bbq", "condiment", "molasses", "relish\\b")),
        ("pickles-olives", _rx("pickle", "olive", "torshi", "mekhallel", "capers",
                               "gherkin", "jalapeno")),
        ("pasta-noodles", _rx("pasta", "spaghetti", "macaroni", "penne", "fusilli", "lasagn",
                              "noodle", "vermicelli", "indomie", "ramen", "couscous", "orzo",
                              "lisan", "barilla", "regina", "tagliatelle", "fettuccine",
                              "linguine", "rigat", "farfalle", "udon")),
        ("baking", _rx("flour", "sugar", "sweetener", "stevia", "yeast", "baking", "cake mix",
                       "vanilla", "starch", "custard", "jelly powder", "icing", "gelatin",
                       "cocoa powder", "dessert mix", "pancake mix", "cake d[eé]cor",
                       "cooking chocolate", "sprinkles", "food colou?r", "home bake")),
        ("rice-grains", _rx("rice", "lentil", "foul", "fava", "beans", "chickpea", "hummus",
                            "bulgur", "freekeh", "quinoa", "grain", "legume", "barley",
                            "semolina", "peas\\b", "oats\\b")),
        ("canned", _rx("tuna", "canned", "can\\b", "sardine", "corned beef", "luncheon",
                       "soup", "broth", "stock", "bouillon", "maggi", "knorr", "mushrooms",
                       "sweet corn", "paste", "puree", "tinned", "prepared")),
        ("spices", _rx("spice", "salt", "pepper", "cumin", "paprika", "turmeric", "cinnamon",
                       "seasoning", "herbs", "ragab el", "khateeb", "bay leaves", "oregano",
                       "chili", "curry", "cardamom", "nutmeg", "seven spices", "dukkah",
                       "sesame", "aromatics", "salep")),
    ],
    "snacks": [
        ("bars", _rx("protein bar", "energy bar", "cereal bar", "granola bar",
                     "protein & energy", "protein")),
        ("chocolate", _rx("chocolate", "cadbury", "galaxy", "snickers", "mars\\b", "twix",
                          "kitkat", "kit kat", "bounty", "lindt", "ferrero", "kinder", "milka",
                          "toblerone", "m&m", "corona", "praline", "truffle", "bars$",
                          "boxes & pouches")),
        ("biscuits-cakes", _rx("biscuit", "cookie", "wafer", "digestive", "oreo", "petit",
                               "tiger", "molto", "cake", "croissant", "swiss roll",
                               "loacker", "mcvitie", "gullon", "crackers", "fingers")),
        ("sweets-gum", _rx("candy", "candies", "gum\\b", "gums", "jelly", "gumm", "lollipop",
                           "mint", "mentos", "chupa", "haribo", "marshmallow", "toffee",
                           "caramel", "turkish delight", "lokum", "sweets", "chewy",
                           "tic tac", "skittles", "halls")),
        ("nuts-dried", _rx("nuts", "almond", "cashew", "pistachio", "peanut", "walnut",
                           "hazelnut", "seeds", "dried", "raisin", "apricot", "prune",
                           "dates?\\b", "mekasarat", "fruit")),
        ("chips", _rx("chips", "crisps", "popcorn", "pretzel", "puffs", "doritos", "lays",
                      "chipsy", "pringles", "cheetos", "salty", "snack", "nachos", "sticks",
                      "crackers", "rolz")),
    ],
    "household": [
        ("dishwashing", _rx("dish", "fairy", "pril", "finish\\b", "sponge", "scourer")),
        ("air-pest", _rx("air freshener", "freshner", "freshener", "insect", "raid\\b",
                         "pif paf", "mosquito", "cockroach", "fly\\b", "glade", "febreze",
                         "incense", "odou?r", "room mist")),
        ("laundry", _rx("laundry", "detergent", "softener", "fabric", "bleach", "clorox",
                        "persil", "ariel", "tide\\b", "oxi", "stain(?!less)", "downy", "comfort",
                        "shoe", "washing powder", "starch")),
        ("wraps-bags", _rx("foil", "cling", "wrap", "garbage", "trash", "bin bag", "zip",
                           "freezer bag", "oven bag", "disposable", "plates", "cups",
                           "straws", "consumables", "baking paper", "alumin", "food paper",
                           "containers", "plastic (?:\\w+ )?(?:spoon|fork|kni)",
                           "(?:spoon|fork|knive)s? plastic", "table ?(?:cover|roll|sheet)")),
        ("paper", _rx("tissue", "toilet paper", "toilet roll", "kitchen roll", "paper towel",
                      "napkin", "facial", "zeina", "paper rolls", "rolls?\\b")),
        ("cleaners", _rx("clean", "floor", "glass", "toilet", "disinfect", "antiseptic",
                         "dettol", "harpic", "mr muscle", "flash(?!light)", "kitchen", "furniture",
                         "polish", "mop", "broom", "gloves", "multi purpose", "bathroom",
                         "hui\\b", "cloth", "bucket", "duster", "wipes")),
    ],
    "beauty": [
        ("oral", _rx("tooth", "dental", "mouthwash", "oral", "floss", "colgate", "signal",
                     "sensodyne", "miswak")),
        ("feminine", _rx("pads?\\b", "panty ?liner", "sanitary", "always\\b", "feminine",
                         "tampon", "intimate")),
        ("deodorant", _rx("deodorant", "deo\\b", "antiperspirant", "perfume", "eau de",
                          "body spray", "body splash", "fragrance", "cologne", "roll ?-?on",
                          "edt\\b", "edp\\b")),
        ("bath", _rx("soap", "shower", "bath", "hand ?wash", "body wash", "loofah",
                     "sanitizer", "foam")),
        ("shaving", _rx("shav", "razor", "blade", "gillette", "hair remov", "cartridge",
                        "venus", "after shave", "wax strip")),
        ("hair", _rx("shampoo", "conditioner", "hair", "head & shoulders", "pantene",
                     "elvive", "styling", "hair gel", "keratin", "comb", "brush")),
        ("health", _rx("vitamins", "multivitamin", "supplement", "gumm", "capsule", "tablet",
                       "effervescent", "omega", "collagen", "plaster", "bandage", "first aid",
                       "panadol", "thermometer", "cotton", "condom", "medical", "mask\\b",
                       "health care")),
        ("skin", _rx("cream", "lotion", "moistur", "face", "skin", "serum", "sun\\b",
                     "sunscreen", "spf", "cleanser", "toner", "makeup", "make up", "lip",
                     "nivea", "vaseline", "body", "micellar", "scrub", "nail", "mascara",
                     "foundation", "eyebrow", "cosmetic", "wipes")),
    ],
}

# Sub-category names that put a product in a different aisle than its store department.
SUBCATEGORY_OVERRIDES: list[tuple[str, str, re.Pattern[str]]] = [
    ("frozen", "ice-cream", _rx("ice ?cream")),
    ("frozen", "frozen-veg", _rx("frozen veg", "frozen fruit")),
    ("coffee-tea", "cocoa-creamer", _rx("creamers?$", "cocoa$")),
    ("coffee-tea", "coffee", _rx("coffee", "capsules$", "espresso")),
    ("coffee-tea", "tea", _rx("black tea", "green tea", "herbal tea", "^tea$", "infusion")),
    ("breakfast", "cereal", _rx("breakfast cereal", "^cereals?$", "granola & oats", "oats$")),
    ("breakfast", "honey-jam", _rx("honey", "^jams?$")),
    ("breakfast", "spreads", _rx("halawa", "tahini", "^spreads$", "peanut butter")),
    ("pantry", "pickles-olives", _rx("pickles", "olives")),
    ("snacks", "bars", _rx("protein & energy bars", "protein bars", "granola & protein bars")),
    ("snacks", "nuts-dried", _rx("^nuts$", "dried fruit", "^dates$", "mixed nuts", "raw nuts")),
    ("household", "paper", _rx("tissues & paper", "facial tissues")),
    ("beauty", "bath", _rx("bath & soap")),
]

# Product names that settle the aisle whatever department a store files them under.
TITLE_OVERRIDES: list[tuple[str, str, re.Pattern[str]]] = [
    ("baby", "diapers", _rx("diapers?", "pampers", "molfix", "huggies", "baby wipes")),
    ("household", "cleaners", _rx("squeegee", "brooms?\\b", "mops?\\b")),
]

# Fallback order for products the model can't place: food first, broad non-food rules last.
FALLBACK_ORDER = [
    "frozen", "pantry", "snacks", "drinks", "coffee-tea", "dairy-eggs", "breakfast", "bakery",
    "meat-fish", "fruit-veg", "pets", "baby", "household", "beauty",
]

# Aisles where an unmatched product is more likely homeware than a real product.
STRICT_AISLES = {"household"}

SHELVES = {a: [s for s, _ in shelves] for a, _, shelves in AISLES}


def _first_rule(aisle: str, text: str) -> str | None:
    for shelf, pattern in RULES.get(aisle, []):
        if pattern.search(text):
            return shelf
    return None


def classify(category: str | None, subcategory: str | None,
             title: str) -> tuple[str | None, str | None, Source]:
    """Rule-based pass. 'default' means the aisle is known but no shelf rule matched."""
    cat = (category or "").strip()
    sub = (subcategory or "").strip()
    if PARTY.search(cat) or PARTY.search(sub):
        shelf = _first_rule("household", title)
        if not shelf and DECORATIONS.search(title):
            return None, None, "excluded"
        return "household", shelf, "rule" if shelf else "default"
    if (cat and EXCLUDED.search(cat)) or (sub and EXCLUDED.search(sub)):
        return None, None, "excluded"

    for aisle, shelf, pattern in TITLE_OVERRIDES:
        if pattern.search(title):
            return aisle, shelf, "rule"
    for aisle, shelf, pattern in SUBCATEGORY_OVERRIDES:
        if sub and pattern.search(sub):
            return aisle, shelf, "rule"

    # Catch-all store departments ("Diets", "Sahel", "Healthy & Nutrition") don't say
    # what a product is, so fall through to the sub-category.
    candidates = _candidates(cat) or _candidates(sub)
    if not candidates:
        return None, None, "unknown"
    text = f"{sub} | {title}"
    for aisle in candidates:
        shelf = _first_rule(aisle, text)
        if shelf:
            return aisle, shelf, "rule"
    return candidates[0], None, "default"


def _candidates(name: str) -> list[str] | None:
    if not name:
        return None
    for pattern, candidates in TOP_CATEGORY:
        if pattern.search(name):
            return candidates
    return None


def fallback_rules(title: str) -> tuple[str, str] | None:
    for aisle in FALLBACK_ORDER:
        shelf = _first_rule(aisle, title)
        if shelf:
            return aisle, shelf
    return None


class ShelfModel:
    """Multinomial naive Bayes over title words → (aisle, shelf) or EXCLUDED."""

    EXCLUDED = ("", "")

    def __init__(self) -> None:
        self.doc_counts: Counter = Counter()
        self.word_counts: dict[tuple[str, str], Counter] = defaultdict(Counter)
        self.totals: Counter = Counter()
        self.vocab: set[str] = set()

    def fit(self, docs: list[tuple[frozenset[str], tuple[str, str]]]) -> "ShelfModel":
        for words, label in docs:
            self.doc_counts[label] += 1
            for w in words:
                self.word_counts[label][w] += 1
                self.totals[label] += 1
                self.vocab.add(w)
        return self

    def predict(self, words: frozenset[str],
                aisle: str | None = None) -> tuple[tuple[str, str] | None, float]:
        """Most likely label and its probability. Within one aisle: one of its shelves, or in a strict aisle none of
        them (EXCLUDED)."""
        known = [w for w in words if w in self.vocab]
        if not known:
            return None, 0.0
        labels = [l for l in self.doc_counts
                  if aisle is None or l[0] == aisle or (aisle in STRICT_AISLES and l == self.EXCLUDED)]
        if not labels:
            return None, 0.0
        n_docs = sum(self.doc_counts[l] for l in labels)
        v = len(self.vocab)
        scores = {}
        for l in labels:
            s = math.log(self.doc_counts[l] / n_docs)
            denom = self.totals[l] + v
            for w in known:
                s += math.log((self.word_counts[l][w] + 1) / denom)
            scores[l] = s
        top = max(scores.values())
        probs = {l: math.exp(s - top) for l, s in scores.items()}
        z = sum(probs.values())
        best = max(probs, key=probs.get)
        return best, probs[best] / z
