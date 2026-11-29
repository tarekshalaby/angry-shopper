-- Breadfast (one dark store, the one serving Dokki), scraped by scraper/breadfast.py.
insert into vendors (name, slug, platform, base_url)
values ('Breadfast', 'breadfast', 'breadfast', 'https://www.breadfast.com')
on conflict (slug) do nothing;
