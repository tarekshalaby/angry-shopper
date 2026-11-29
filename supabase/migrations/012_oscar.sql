-- Oscar Grand Stores, scraped by scraper/oscar.py from the JSON API its app uses.
insert into vendors (name, slug, platform, base_url)
values ('Oscar', 'oscar', 'oscar-app', 'https://www.oscarstores.com')
on conflict (slug) do nothing;
