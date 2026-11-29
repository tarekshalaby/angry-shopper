-- Talabat Mart (one branch: Dokki El Galaa Square), scraped by scraper/talabat.py.
insert into vendors (name, slug, platform, base_url)
values ('Talabat Mart', 'talabat', 'talabat', 'https://www.talabat.com')
on conflict (slug) do nothing;
