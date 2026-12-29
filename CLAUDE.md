# AngryShopper — CLAUDE.md

Grocery price comparison for Cairo, Egypt. Scrapes supermarket websites twice a day, matches the
same product across stores (by barcode), and shows where it's cheapest plus price history.

---

## Tech stack

| Layer | Choice |
|---|---|
| Scrapers | Python 3.12, `httpx` (async), `supabase-py` |
| Database | Supabase free tier (PostgreSQL), project ref `ccqcgcdcsnyzklfyoxec` |
| Schedule | GitHub Actions, 03:00 and 15:00 UTC (`.github/workflows/scrape.yml`); repo is public, so minutes are free |
| Frontend | Next.js 16 App Router in `web/`, deployed to Cloudflare Workers via OpenNext; reads only its own Cloudflare D1 database (`angry-shopper`), never Supabase |
| Monitoring | `.github/workflows/health.yml` (11:00 and 23:00 UTC): opens a `site-health` issue while prices or a store are stale, or the last weekly branch lookup failed; also starts a second reading for the stores that the last scheduled one missed |

---

## Stores

| Vendor | Source | Barcodes |
|---|---|---|
| Gourmet | Magento GraphQL `gourmetegypt.com/graphql` | SKU is EAN |
| Hyper One | Magento GraphQL `mcprod.hyperone.com.eg/graphql` | SKU is EAN |
| Seoudi | Magento GraphQL `mcprod.seoudisupermarket.com/graphql` | SKU is EAN |
| Spinneys | Magento GraphQL `mcprod.spinneys-egypt.com/graphql` | `alternative_skus` attribute |
| Metro | HTML pages on `metro-markets.com` | none — title matching |
| Talabat Mart | Default: `talabat.com/_next/data/manifests/grocery-items.json`, one branch (Dokki El Galaa, 613174 / aid 8208), one request per shelf page. Experimental: Apify `scrapesage/talabat-scraper` (currently blocked) | Web JSON: GTIN in item `attributes`; Apify: normalized `barcode` |
| Carrefour | In use since 28 Dec 2026 (repo variable `CARREFOUR_SOURCE=memo23`): `scraper/carrefour_memo23.py`, Carrefour Egypt's category listings through Apify, paying only for changes. Previous: `apify-maf`. Without the variable: Talabat's Carrefour Obour storefront (743106 / aid 8035), blocked | Existing SKU/barcode retained by numeric product ID; compact listings omit barcodes |
| Breadfast | JSON the app reads: `breadfast.com/warehouses-service/warehouses/subcategories[/{shelf}]`, one dark store (`WAREHOUSE_ID`), no login | none — title matching |
| Oscar | JSON its (Flutter) app reads over plain HTTP: `92.205.179.211:777/api/service/new/…` (`LoadConfig` → categories, `CatalogSubs`, `GetProductsPaginationNew`), app key in the URL, no login; prices are chain-wide | photo file name is the barcode |

- Magento: list everything with `products(search: "")`, 500 per page. A search shows 10,000 products at most, and
  **its total then reads just under that** (Spinneys: 9,995 of 28,900), so a shop above 9,000 is read in price ranges
  that each fit in one search (`searches()` in magento.py). Until 29 Dec 2026 we walked Seoudi's top-level categories,
  which leave out ~3,300 of its 27,800 products.
- **A branch's total says nothing about how much it has**: Spinneys cuts the search off at 10,000 products first, and
  only then leaves out what the branch doesn't have. Mall of Arabia "has" 6,266 products, but 17,904 in price ranges
  (Dokki 2,125 and 7,377). So branches are always asked in the catalogue's price ranges, and only for `sku`: at Spinneys
  a page of 500 takes 1 s that way, 8–11 s with `stock_status`, and 30 s with the attributes that hold the barcode.
- Always ask Magento for an order (`sort: { name: ASC }`): without one Seoudi shuffles products between pages (27,787
  rows held only 22,123 different products). A search that shows fewer different products than its total gets a second
  look (Spinneys updates its search while we read), and counts as a gap if they still fall short.
  Products we list but didn't come across are asked for by number (`by_number()`): some slip between two pages, and two
  of Seoudi's never show up in its search. Only those the shop doesn't have by number either are gone.
- talabat.com blocks scripts from the developer's home network. It answered honestly-identified requests from
  GitHub Actions until 14 Dec 2026; since then all its grocery pages and JSON return a Cloudflare browser
  challenge (403) there too (the home page and sitemap don't). On 28 Dec only the grocery pages were blocked:
  restaurant pages and their sitemaps answered our bot normally, but none of the pages listed there has Talabat
  Mart's products. Talabat Mart therefore remains stale and hidden;
  Carrefour has been restored through its separate direct source below.
  The way back in is Cloudflare's verified-bot programme: see "Our bot" below. Never disguise requests (browser
  headers, borrowed cookies, driving a real browser) to get past a block. The Android app's `api.talabat.com/grocery/` routes also returned 403 in Dec 2026, and the existing
  Webshare datacenter proxies did not make either the web or app source usable.
- **Apify integrations are opt-in and do not change the default web source.** Both send `APIFY_TOKEN` as a Bearer
  header, cap each run with `--max-cost` (default $30), reject empty/wrong-store results, and reject full results
  below 6,000 (Talabat Mart) or 7,000 (Carrefour) products. Small `--max-products` runs bypass only the count guard;
  they are always used with `--dry-run` during validation.
  - `scraper/talabat_apify.py` uses `scrapesage/talabat-scraper` with one exact `branchIds` entry and no unrelated
    paid add-ons. Four live tests on 22 Dec 2026 (shop URL and direct branch routes, default and Egypt residential
    proxies, both Talabat Mart and Carrefour-on-Talabat) returned zero products because Talabat still answered 403.
    The runs charged $0. Separate tests of `hebaabdalaziz/talabat-mart-grocery-price-index` (`52aWT3C6BPlp2iA3q`
    and `0txPuupxW4pTArafl`, the latter with Egypt residential proxy) both returned `status: blocked` with zero
    categories/products for Dokki, so that full-catalogue option is also unusable. **This route is not fixed and must
    not be enabled as though it were.** `APIFY_PROXY_COUNTRY=EG` selects the residential proxy and adds cost. Do not
    enable `monitorMode`: the database needs the whole catalogue.
  - **No Actor in Apify's store reads Talabat Mart in Egypt** (all 28 Talabat ones checked on 28 Dec 2026). Three more
    were tried on Dokki that day and refused with 403, for $0.008 in all: `redomic/talabat-scraper` (would charge $0.001
    for a whole branch), `memo23/talabat-scraper` and `lentic_clockss/talabat-scraper`. `autofacts/talabat-mart-grocery-scraper`
    works, with barcodes, but only for Dubai and only as full readings. If one ever adds Egypt it must bill for changes
    only: Talabat Mart had about 530 price changes per reading in December, so ~$43 a month at autofacts' $0.00135 a
    product, against ~$650 for full readings twice a day.
  - The remaining candidate is Cairo-based ComCrush (`hello@comcrush.com`). Its site lists Talabat Mart, Rabbit,
    Breadfast, Noon Minutes, Amazon Now, VOO, Seoudi, Gourmet and Carrefour, with CSV exports today and an API in early
    access, but no prices and no refresh rate beyond "daily". It doesn't list Hyper One, Spinneys, Metro or Oscar. Any
    feed must prove branch `613174`, area `8208`, existing SKUs/barcodes and roughly 8,000 genuine products before it can
    replace the web source.
  - `scraper/carrefour_apify.py` uses `blackfalcondata/carrefour-maf-scraper` (`market=mafegy`) with small
    `categoryUrls` covering groceries, baby/pet products, beauty/personal care and household goods. Large categories
    must be split because the provider silently truncates them at roughly 500 rows. Direct category URLs also work
    where its `rayonIds` route returns `CAR-2010` (for example Cheese & Labneh). It does not request detail pages.
    The numeric prefix of existing Carrefour SKUs is Carrefour Egypt's `productId`, so it updates those rows directly
    and preserves their SKUs, barcodes and any stable fields missing from compact listings. A unique exact normalized
    title match handles the rare changed storefront ID. Other new source products use their stable numeric ID with an
    empty barcode suffix; the Actor's `gtin` is only that ID, so no barcode is invented. Provider `CAR-2010` category
    errors are detected from the run log and retried in non-incremental batches of 20; unresolved errors fail the
    run rather than silently delisting a category. New full runs use the Actor's incremental mode in independent
    batches of 40 categories (40 + 40 + 11), each with its own `STATE_KEY-batch-N` state and one aggregate cost cap.
    The Actor's baseline log message determines whether each batch is new. The first complete set of baselines is a
    full snapshot; later runs emit changed and expired rows only, and unchanged listed products are carried forward
    from Supabase. Mixed new/existing batch states also carry missing known products conservatively. Set
    `APIFY_RUN_ID` to reuse a successful dry run's datasets for the production write instead of starting and paying
    for another crawl; a comma-separated list merges batches or a full run with its recovery runs. Actor log markers
    distinguish incremental delta replays (which carry unchanged products) from legacy non-incremental full snapshots.
  - Live Carrefour category run `zwZ3D8ZUaiyhQNIIX` on 22 Dec 2026 returned 50 rows in eight seconds and matched
    49 existing products (45 with preserved barcodes), current prices and stock. It cost $0.111 including platform
    usage and made no database writes. The first nine-root run `z2TAXJBa9GOS5PrrH` returned only 3,697 rows and
    2,594 existing products, so the count guard correctly rejected it; it cost $7.44. A 51-ID Fresh Food `rayonIds`
    diagnostic hit repeated `CAR-2010` errors and was aborted. Direct subcategory URL run `jxyenGMze8acwuLMJ`
    succeeded with 50 Cheese & Labneh rows for $0.011, establishing the current route.
  - Full baseline `PdpNPoZrtBEBOnZ3h` succeeded in 46 categories before the provider began returning `CAR-2010` for
    the other 45; its 5,263 rows matched only 2,982 old products and were rejected without writes. Recovery runs
    `Ofnyn6maRdRqpm10H`, `DAfqn6Fbiv9qzLZOn` and `MGXHTACJws6vEXuib` retried those categories in batches of 20,
    20 and 5 with no unresolved errors. The merged 10,115-row snapshot cost **$20.4314 including platform usage**.
    Production reused those datasets without another crawl: 5,825 old identities were retained (including one exact
    title match), 4,290 stable new source identities were added, 5,207 products had real preserved barcodes, and
    3,995 absent old listings were delisted. The write recorded 5,832 price changes including the 4,290 new products.
  - Incremental validation used `svPos1znEXQB3qmcN` (50 `NEW` rows, $0.010858) followed by `YnFokddx93Z41RMJK`
    (zero changed rows, $0.010203). This confirms that unchanged rows need not be repurchased. Without incremental
    mode, the full snapshot's measured cost would be about **$1,226/month** at twice daily for 30 days; routine cost
    must instead be recorded from real delta runs. Small incremental tests are not a substitute for the full baseline.
    GitHub Actions validation run `51151575366` established the incremental baseline with `AlaHeHMS4d0ZugQsP`
    and recovery runs `MvENvmp3EOubs7jC1`, `oz1A3vKbD7RwXmafv` and `yBZe1cKI5IhHonOlJ`. The merged result
    passed all category and count guards: 10,306 products and 160 price changes were written successfully. The
    baseline and recoveries cost **$20.7943 including platform usage**.
  - The original single incremental state was incomplete because non-incremental recovery runs cannot advance it.
    Its replacement completed three independent baselines: `0XvSLSF5fOdSvsl8z` (4,729 active products),
    `3Cz3WYY1U28bONg9E` (4,378) and `C0V5IKeVvF0bJZWbm` (1,087). All 91 categories passed without recovery. The
    merged 10,194-product baseline cost **$20.5035 including platform usage** and wrote 52 products, 23 price changes
    and 160 delistings. The first genuine full-state delta used `EMaw7rigY8RFOjnQB`, `X8KDTBv7aFHnTPfl5` and
    `djEhkRO13Pjuhbtea`: 59 merged changed rows, 10,179 carried products and **$0.1853 including platform usage**.
    At twice daily for 30 days, that measured delta is equivalent to **about $11.12/month** (actual cost varies with
    changes). Replaying those exact three datasets into production wrote 59 products and seven new-price rows without
    another crawl or losing the dry run's state-advancing changes. Deployed GitHub Actions validation `51169633691`
    (`c46892b`) then completed batches `fLrQaLpeLgKbF1rGd`, `kyTQRpuEj25zUYaCl` and `WuGa7XK67g9raBqx9` for
    **$0.1004**; database run `29e42be8-eba3-4ea1-8a7a-99634b8dcb99` finished `done` with 10,244 products and no
    errors. The overall Actions job also runs unrelated stores and can still fail on Talabat's blocked web source.
  - **The ~$11/month estimate above was wrong.** The ten scheduled deltas of 23–27 Dec 2026 really cost $14.05 (the
    scraper's own "total spend" line reads low: Apify's usage figure lags a finished run). Each returned row costs
    $0.002, expired rows included, and most changes are lasting ones, so frequency hardly matters: replaying those runs
    gives about $66/month at twice daily, $54 daily, $49 every two days. Fewer categories is the only big lever.
    With this source scheduled runs read Carrefour once a day: `--min-hours 18` (`CARREFOUR_ARGS` in scrape.yml) skips the
    crawl if the last good one is newer, so a failed morning crawl is retried in the evening. Manual runs always crawl.
  - `EXPIRED` rows carry no `productId`, only `listingId` = sha256("carrefour-maf:" + productId). Until 28 Dec the
    scraper dropped them, so nothing was delisted for five days. The three batches' products don't overlap.
  - The first 40 categories (batch 1) never got `EXPIRED` rows, so ~600 products there were gone but still listed until
    memo23's first full reading delisted them. If `apify-maf` is ever used again, it needs new state keys.
- **Carrefour now: `scraper/carrefour_memo23.py` (since 28 Dec 2026), twice a day.**
  - `memo23/carrefour-uae-scraper` reads all 91 categories (~27 min) and returns only products that are new, repriced or
    restocked, at $0.0014 each + $0.005 per run. It keeps its own memory, named by `WATCHLIST`: **don't rename it**, a new
    one buys the whole catalogue again (~$15). Its first two runs with a new name use different stores ("insufficient
    permissions … using …-own"), so set one up with two one-product runs (`max_cost=0.05`, `max_products=1`) first.
  - First full reading (`87PajnyYoAgQ2cLSY`): 10,930 products, $15.31; the next reading: 47 rows, $0.07. Against our data
    99.3% of prices were identical. Expected from our price history: $27–33 a month, up to $46. The first two regular
    readings (28 Dec) cost $1.08 together, about $32 a month at that pace: 562 rows at 01:07 UTC ($0.79), all price
    changes (Carrefour reprices around 3 am Cairo time; there were 47 at 00:33), and 202 rows at 11:06 ($0.29).
    Of those 202, 195 were products its memory had never seen: 33 new to us too, 162 that we had as gone. Each is
    bought once, so that part should shrink. No row was out of stock, so `availableOnly` would save nothing.
    The first five regular readings cost $1.51, about $18 a month at that pace.
  - Paid rows are never bought twice, so every run first collects the rows of all runs since the last successful scrape.
    Routine runs are capped at $4, and a run is refused if the memory was
    forgotten (an explicit `--max-cost` overrides that).
  - Low stock counts as available: `apify-maf` and boring call it out of stock (memo23 gives the number left).
  - No barcodes: Carrefour refuses the Actor's product-page requests (403). New products get an empty barcode suffix.
  - **It never reports products that have gone**, but its memory shows them for free. That is the key-value store
    `carrefour-price-watch-<WATCHLIST>` in our own Apify account (record `prices-EG`: `p` price, `s` in stock, `t` last
    seen), updated for every product it sees, changed or not. A product missing from two complete readings in a row is
    delisted (one reading misses ~20 by accident); one that comes back at its old price is listed again; prices and stock
    that differ from ours are corrected. The format isn't documented: if it changes, the log says "can't use memo23's
    memory" and nothing is delisted. First check: all 10,859 remembered prices equalled ours.
  - `carrefour.yml` (by hand): `paid-only` repairs from the memory at no cost, `changes` is an extra reading, `full-read`
    an independent check through `boring_internet_explorer/carrefour-scraper` ($0.0005 a row, ~$5.60).
  - The free route is Carrefour's own permission or feed (Majid Al Futtaim).
  - `TALABAT_SOURCE` and `APIFY_PROXY_COUNTRY` should remain unset until a Talabat source actually validates.
- carrefouregypt.com drops this project's automated requests (Akamai) from home and from Actions, so it is
  read through Apify. Its own server writes the products into its pages, and its robots.txt allows the shelf pages but
  not `?currentPage=`, `search=` or `keyword=`. The outside search service its code mentions (Constructor,
  `cnstrc.com`) only works for the UAE site. The honest way in is Akamai's own bot registration: see "Our bot" below.
  Rabbit (app-only) is not covered. Breadfast's endpoints were found by
  capturing the app's traffic; don't call its origin `api.breadfast.com` directly.
- oscarstores.com's certificate expired (Sep 2026); don't scrape it with certificate checks off. Oscar photos are
  plain HTTP, so the site shows them through `/api/oscar-img/[file]` (`web/lib/images.ts`), which fetches
  `http://www.oscarstores.com/Content/Products/…` (Workers can't fetch a bare IP).
- HTTP 500 `E0002` from Oscar's category and product calls means the app's built-in key changed (it did in app
  1.5.0, Dec 2026; the zone lookup `GetRegions` still accepted the old key):
  update `APP_KEY` in `oscar.py` (`branches.py` imports it). To read the new key, no phone needed: install Oscar
  from the Mac App Store, allow its notifications (it hangs on the splash screen otherwise), run
  `sudo tcpdump -i en0 -s 0 -w oscar.pcap host 92.205.179.211 and tcp port 777`, open the app and read the
  `LoadConfig/{key}/…` URL. The app ignores proxy settings (Flutter), so mitmproxy only works in WireGuard mode.

---

## Our bot

- One name everywhere: `USER_AGENT` in `scraper/bot.py` (`BOT_USER_AGENT` in `web/lib/bot.ts`), linking to the public
  page `/bot`. **That page must stay true**: change it when a scraper's pace, schedule or list of stores changes.
  Every store it reads except Talabat answered this name normally from Actions on 28 Dec 2026.
- The page also says who runs the bot and gives a contact, because Cloudflare asked for both: `bot@theangryshopper.com`
  (`BOT_CONTACT` in `web/lib/bot.ts`). Cloudflare forwards its mail (dashboard → Compute → Email Service → Email
  Routing); wrangler's login can't change that.
- `scraper/robots.py`: every scraper calls `robots.check()` before it reads a site, and stops if the site's robots.txt
  keeps our bot out, asks for a slower pace than ours or can't be read (a 4xx answer means "no rules"). A new scraper
  must call it too; `tests/test_robots.py` proves each one asks first. `OPEN_TO_US` lists sites where the general rules
  don't concern us; rules naming AngryShopper always count. All stores passed from Actions on 28 Dec 2026.
- Cloudflare can check who we are ("Web Bot Auth", Ed25519 signatures). The private key exists only as the Worker
  secret `BOT_KEY` (a JWK; it can't be read back, but a new one can simply replace it).
  `/.well-known/http-message-signatures-directory` publishes the public half; `POST /api/bot-signature { host }`
  (same bearer token as `/api/sync`) returns headers for one site (`SIGNED_SITES`), good for two minutes.
- **Applied to Cloudflare on 28 Dec 2026, waiting for review** (dashboard → BotBase → Submission history; operator "The
  Angry Shopper", category Data Collection). They answered within a day with "Changes requested" (the page didn't name
  who runs the bot, or a contact) and got it back on 29 Dec. If it says so again, use "Edit submission": saving returns
  it for review, even with nothing changed in the form. A second submission is declined as a duplicate. `talabat.py`
  asks Cloudflare's checker
  (`crawltest.com/cdn-cgi/web-bot-auth`: 200 = approved, 401 = unknown key) at the start of every run and signs its
  requests from the first run after approval. Until then it doesn't: from Actions on 28 Dec an unsigned grocery request
  got the usual browser challenge, but one signed with our unregistered key got a hard "you have been blocked" page.
- Akamai, which guards Carrefour, checks the same signatures for bots registered through its form
  (`akamai.com/lp/bot-agent-registration`, sent on 28 Dec 2026); each shop's own settings still decide whether a known
  bot gets in. That day Carrefour's server left our requests unanswered (time-outs), signed or not, from home and from
  Actions. Once registered, try again with `signature(client, "www.carrefouregypt.com")`; if it answers, build our own
  reader for the shelf pages and drop Apify.

---

## Pipeline

```
scraper/magento.py        → Gourmet, Hyper One, Seoudi, Spinneys (concurrently)
scraper/metro.py          → Metro
scraper/talabat.py        → Talabat Mart (one branch), then Carrefour (`--store carrefour`, via carrefour_memo23.py)
scraper/breadfast.py      → Breadfast (one dark store)
scraper/oscar.py          → Oscar (chain-wide prices)
scraper/branches.py       → (weekly) which branch serves each neighbourhood → `branches`, `coverage`
scraper/build_catalog.py  → classify, link stores, deals, stats → pushed to the site's D1 (site_sync.py)
scraper/health.py         → is the site's data fresh? (health.yml)
```
- `store_db.py`: shared upsert / change-only price history.
- `gaps.py`: the pages a scraper couldn't read. Every scraper reports each page to its `Gaps` and hands them to
  `save_products()`, which marks nothing as gone while there are any (on 29 Dec 2026 one failed page cost Metro 122
  products). Three failures in a row mean the site is down: the scraper stops, and the store keeps its last prices.
- **GitHub runs the job in Microsoft's or, since Oct 2026, Amazon's cloud** (`Region:` at the top of the log; Amazon's look
  like `us-west-2`), lately about one time in four. Some shops turn away some of Amazon's addresses, whatever the bot: from there
  Breadfast answered 403 in 4 of 9 readings and all four Magento shops 503 in 3 of 9 (29 Nov – 29 Dec 2026), and never from
  Microsoft's. We don't pick machines to get around that. The health check, 3–7 hours after each reading, has the missed
  stores read once more (`health.py --missed-since` → `scrape.yml` with `stores`); that also covers a site that was down.
  By hand: `gh workflow run scrape.yml -f stores="metro breadfast"`, not while a reading is waiting to start.
- Time limits: the "Scrape stores" step gets 160 of the job's 180 minutes, so the website is updated even if a store
  hangs. Metro stops itself after 140.
- `parse.py`: pack size, pack count, unit price, name tokens from titles.
- `taxonomy.py`: 14 aisles / shelves. Rules first (store category → candidate aisles,
  keyword rules → shelf), then a naive Bayes model trained on rule results fills in
  promo/missing categories and excludes non-grocery (electronics, homeware, toys).
  Spinneys' homeware is its "Households" department. Party shelves are sorted by name wherever they are: paper cups and
  plastic forks are in, balloons and candles aren't. A cleaning product that no rule places is also compared with what we
  leave out, and goes if it looks more like that (this keeps pans, batteries and charcoal off "Cleaning & Household").
- Linking: barcode edges first, then strict title edges (same first word, same pack
  size & numbers, Jaccard ≥ 0.75 with only "noise" words differing). Greedy merge; a
  group never has two products from one store or prices more than ~2× apart.
- Deals: `gap_score` (cheaper elsewhere), `sale_score` (store promo, weighed items with
  40%+ "discounts" ignored), `drop_score` (our own 7-day history). Non-food weighted 0.6.
- Stale stores: a store with no successful scrape for 3 days (`HIDE_AFTER`) is left out of offers, stats
  and counts until one succeeds; its products still take part in linking, so item numbers and URLs
  don't change. `overview.hidden` tells the site (use `getShownStores()`, not `STORES`, for anything that
  lists or counts stores). If every store is stale, none is hidden.

**Write only what changed** — the Supabase free tier (Nano) has a small disk-I/O budget, and
rewriting all 57k products + 35k catalog rows a few times exhausted it (queries then time out
for hours). So:
- `products` rows are only written when new or changed (scrapers compare the generated
  `row_hash` column with `store_db.row_hash`, so they don't download whole rows; keep the
  SQL and Python formulas in sync); products a store stops listing get
  `delisted_at` (skipped if a page couldn't be read, or a scrape saw < 90% of the listed products).
- `price_history` gets a row only for new products or price changes.
- Writes use `returning=minimal` (echoed rows count as egress); new product ids are looked up by sku.
- The catalog lives only in the site's D1 (Supabase's `catalog` / `site_stats` tables are no longer
  written). Rows carry `content_hash`; site_sync.py diffs against what D1 holds and sends only changes.
- build_catalog writes product aisle/size/group only for products where they changed.
- All reads use keyset pagination (`fetch_all` in store_db.py); writes split in half and
  retry on statement timeouts. Avoid ad-hoc full rebuilds in a loop.
- Traffic: 5 GB a month (from the 18th), counted compressed. A full reading takes ~43 MB, 34 of them for the site build
  (Dec 2026, 125k products), so ~2.6 GB a month; the price history adds to it slowly.

## Branches and neighbourhoods

Seoudi, Spinneys, Hyper One, Gourmet and Metro list nearly everything as in stock unless asked about one
branch; prices are the same at every branch. So:
- `scraper/branches.py` (weekly, `.github/workflows/coverage.yml`) asks each store's own "who serves
  this point?" lookup for 5 points in each of the 53 neighbourhoods in `scraper/data/neighbourhoods.json`
  (Magento `findStore(lat,lng)`, Metro `POST /select-my-branch2`, Oscar's zone polygons, Gourmet's zone
  polygons from `/ge_location/location/boundarycollection/` then `…/switch/` once per zone) → tables
  `neighbourhoods` (fixed small `id`), `branches` (fixed `bit` 0–52 per store), `coverage` (mask).
  The maps behind the Magento shops' `findStore` have holes (Spinneys' knows no branch for Downtown, Nozha, Faisal and
  ten more, Seoudi's none for 6th of October), and five points miss branches in a large town. So the places in `LISTED`
  are also looked up in the shop's own list of cities and districts (`country(id: "EG")`, one request), always by name:
  asked for a city number they don't know, these shops return every district in the country. A branch counts for a city
  if it serves a tenth of its districts. Hyper One's "Great Cairo (Electronics only)" is not for groceries.
  A store whose lookup fails, or names no branch at all or for a place in `LISTED`, keeps what was saved, and the run fails. (Between 6 and 13 Dec
  2026 Spinneys changed `findStore` to the shape the others have. We took the empty answers for "delivers nowhere", and
  until 29 Dec the site showed all the Spinneys products it had as available everywhere.) One store by hand:
  `gh workflow run coverage.yml -f stores=spinneys`, not while a price reading is waiting to start (same queue).
- Scrapers ask every delivering branch what it stocks and write `products.branch_mask`; `in_stock`
  = some delivering branch has it. Magento: `sourcecode` header (Gourmet ignores it and reads the
  `context_ge_msi_source_code` cookie instead), always POST (the CDNs cache GET by URL and ignore the
  header — a GET with the header once poisoned Hyper One's cache). Metro: one
  session per branch via `POST /choose-my-branch2`, ~9 min each, so all 21 take over 3 h (past the
  job limit): each run crawls the next 10 in rotation, as far as its 140 minutes go, and keeps the stored
  bits of the rest; a failed branch keeps its old bits. Prices come from the full catalogue every run.
- `build_catalog.py` computes `catalog.nb_any` / `nb_multi` (neighbourhood ids where 1 / 2+ stores can
  deliver); offers carry `branches` (the mask). The site's header picker sets an `area` cookie;
  `web/lib/area.ts` filters (`json_each` on nb_*) and re-prices offers with BigInt masks.
- Not mapped yet: Talabat Mart, Carrefour, Breadfast (Dokki branch, shown everywhere). Oscar uses its zones only (its stock barely varies by zone). Store rankings on
  /stores are still for all of Cairo.

## Database

Migrations in `supabase/migrations/` (run in the Supabase SQL editor). `supabase/legacy_v1/`
holds the old Talabat-era schema for reference only.

- `vendors`, `products` (unique `vendor_id, sku`; `num` public id, `barcode`, `group_id`,
  aisle/shelf, parsed size, current price, `last_seen_at`)
- `price_history` (change-only), `scrape_runs`
- `store_index` (daily store premium per aisle)
- `catalog`, `site_stats`: legacy since Dec 2026 (frozen; the site's copy is in D1)
- RPC: `set_product_attrs(rows jsonb)` — used by build_catalog.py
- `product_links` and the `latest_prices` view are legacy (unused)
- RLS is on for every table; only the service-role key (scrapers) reads/writes.

**The site's database (Cloudflare D1 `angry-shopper`, binding `DB`)** — schema in `web/migrations/`
(`npx wrangler d1 migrations apply angry-shopper --remote`): `catalog` (JSON text in vendors/offers/
nb_*), `product_groups` (every listed product's num → catalog key), `price_history` (synced by id),
`site_stats` (overview, stores, freshness), `neighbourhoods`, `coverage` (slugs, mask as text).
Filled only by build_catalog.py → `scraper/site_sync.py` → `POST /api/sync` (bearer `SYNC_TOKEN` Worker
secret = `SITE_SYNC_TOKEN` repo secret). Why: in Dec 2026 crawlers walking ~35k product pages read
18.6 GB from Supabase in one cycle (free plan: 5 GB egress) and Supabase cut the project off for
8 days — the edge cache couldn't help because each product page is a different query.

---

## Conventions

- Python type hints; `httpx.AsyncClient` for HTTP; 1.5 s between requests per host
- Log format: `[VENDOR → CATEGORY] page N/M — X items`
- Errors: log and continue — one store failing never stops the others
- Secrets via env vars (`SUPABASE_URL`, `SUPABASE_KEY`, `SITE_SYNC_TOKEN`), loaded with
  `python-dotenv` locally and repo secrets in Actions

---

## Website (web/)

Mobile-first, bottom tab bar on phones. Pages: `/` (deals-led home), `/deals?type=gap|sale|drop`,
`/aisles`, `/aisles/[aisle]`, `/aisles/[aisle]/[shelf]`, `/p/[num]/[slug]`, `/stores`,
`/stores/[store]`, `/search`, `/list` (localStorage shopping list + `/api/items`), `/about`, `/bot`.
All pages render per request (`force-dynamic`): there's no ISR cache on Workers. All data comes from
D1 (`web/lib/db.ts`; queries in `lib/catalog.ts`, `lib/area.ts`). `lib/memo.ts` adds a per-instance
cache; it must only share settled values (Workers drop a promise when the request that created it
ends) and never caches null. `web/worker.ts` is the Worker entry: while D1 has no `overview` (before
the first sync) or can't be read, pages answer 503 + Retry-After (search engines keep the pages);
`/api/*` and `/.well-known/*` always reach the app. `/api/health` reports freshness; `/api/sync` takes the pushes.
Local: `npm --prefix web run preview` (built Worker + local D1; `.dev.vars` holds a SYNC_TOKEN).
Deploy: `npm --prefix web run deploy` (needs `wrangler` login; `SYNC_TOKEN` is a Worker secret,
`NEXT_PUBLIC_SITE_URL` is a build-time value).
