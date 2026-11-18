-- Candidate flags (M1, second half): flag definitions and one value per video per flag.
-- Rule flags come from the transcript and post details; LLM flags are judged by Claude through
-- Claude Code on Kevin's subscription. The Analyst (M3) promotes, retires and proposes flags.

create table if not exists public.flags (
  id bigint generated always as identity primary key,
  name text not null unique,
  layer text not null check (layer in ('idea', 'script', 'editing', 'delivery', 'packaging')),
  definition text not null,
  value_type text not null check (value_type in ('number', 'bool', 'category')),
  method text not null check (method in ('rule', 'llm', 'vision')),
  status text not null default 'candidate' check (status in ('candidate', 'core', 'retired')),
  importance numeric,
  proposed_by text not null default 'kevin' check (proposed_by in ('kevin', 'analyst')),
  created_at timestamptz not null default now()
);

create table if not exists public.video_flags (
  video_id text not null references public.videos (id) on delete cascade,
  flag_id bigint not null references public.flags (id) on delete cascade,
  value_num numeric,                            -- numbers, and booleans as 1 / 0
  value_text text,                              -- categories, and 'true' / 'false' for booleans
  evidence text,                                -- LLM flags: the short reason Claude gave
  method text not null,
  model text,
  computed_at timestamptz not null default now(),
  primary key (video_id, flag_id)
);
create index if not exists video_flags_flag on public.video_flags (flag_id);

-- Which flag versions a video already has, so each run only computes what is missing.
alter table public.videos add column if not exists flags_rule_v int;
alter table public.videos add column if not exists flags_llm_v int;

alter table public.flags enable row level security;
alter table public.video_flags enable row level security;

create or replace view public.video_flag_values with (security_invoker = true) as
select vf.video_id, f.name, f.layer, f.method, f.status, vf.value_num, vf.value_text, vf.evidence, vf.model
  from public.video_flags vf
  join public.flags f on f.id = vf.flag_id;

revoke all on public.flags, public.video_flags, public.video_flag_values from anon, authenticated;
grant all on public.flags, public.video_flags, public.video_flag_values to service_role;
grant all on all sequences in schema public to service_role;
