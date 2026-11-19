-- Scholar fixes after the first real run:
--  * skip_text: a regex checked against an item's text before Claude reads it. Adrian Per's Creator Spotlight
--    issues (tagged #creatorspotlight) are community showcases with no claims.
--  * "Kallaway on the Rise" is a radio show by a different Kallaway, so it's excluded from his guest search.
alter table public.scholar_sources add column if not exists skip_text text;

update public.scholar_sources
   set skip_text = '#creatorspotlight',
       notes = 'Creator Spotlight issues (tagged #creatorspotlight) are community showcases, so they are skipped'
 where url = 'https://omgadrian.beehiiv.com/sitemap.xml';

update public.scholar_sources
   set title_filter = '^(?!kallaway on the rise\b)',
       notes = 'Guest episodes whose titles name him; "Kallaway on the Rise" is a radio show by someone else. '
               'His own YouTube is blocked on GitHub runners'
 where kind = 'podcast_search' and url = 'Kallaway';
