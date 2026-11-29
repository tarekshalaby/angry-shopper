-- Carrefour (Obour Hypermarket as listed on Talabat), scraped by scraper/talabat.py --store carrefour.
insert into vendors (name, slug, platform, base_url)
values ('Carrefour', 'carrefour', 'talabat', 'https://www.talabat.com')
on conflict (slug) do nothing;
