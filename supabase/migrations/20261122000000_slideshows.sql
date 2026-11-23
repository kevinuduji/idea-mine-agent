-- Slideshows: a watchlist entry can ask for photo posts only, and niche hashtags feed them in.
alter table public.watchlist add column if not exists format text not null default 'any';
do $$ begin
  alter table public.watchlist add constraint watchlist_format_check check (format in ('any', 'slideshow'));
exception when duplicate_object then null; end $$;

update public.watchlist set format = 'slideshow', max_per_run = 5
 where kind = 'creator' and value in ('rockyjune00', 'thewerklife');

insert into public.watchlist (kind, value, active, max_per_run, notes, format)
values ('hashtag', 'productivitytips', true, 4, 'slideshows for testing', 'slideshow'),
       ('hashtag', 'studytips', true, 4, 'slideshows for testing', 'slideshow'),
       ('hashtag', 'selfimprovement', true, 4, 'slideshows for testing', 'slideshow'),
       ('hashtag', 'timemanagement', true, 4, 'slideshows for testing', 'slideshow'),
       ('hashtag', 'productivityhacks', true, 4, 'slideshows for testing', 'slideshow')
on conflict do nothing;
