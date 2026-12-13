-- VLARUX Waitlist Table & Anti-Scraping RLS Migration (run cleanly in Supabase SQL Editor)
create table if not exists public.waitlist_signups (
  id uuid primary key default gen_random_uuid(),
  email text not null,
  team_or_org text not null default '',
  robot_stack text[] not null default '{}',
  locale text not null default 'en' check (locale in ('en', 'zh')),
  created_at timestamptz not null default now(),
  constraint waitlist_email_valid check (
    char_length(email) between 5 and 254
    and email ~* '^[^@\s]+@[^@\s]+\.[^@\s]+$'
  ),
  constraint waitlist_org_len check (char_length(team_or_org) <= 120)
);

create unique index if not exists waitlist_signups_email_lower_idx
  on public.waitlist_signups (lower(email));

alter table public.waitlist_signups enable row level security;

-- Lock down direct table reads/writes so anonymous visitors cannot scrape waitlist emails
revoke all on public.waitlist_signups from anon, authenticated;

create or replace function public.submit_waitlist(
  p_email text,
  p_team_or_org text default '',
  p_robot_stack text[] default '{}',
  p_locale text default 'en'
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_email text := lower(trim(coalesce(p_email, '')));
  v_org text := left(trim(coalesce(p_team_or_org, '')), 120);
  v_loc text := case when p_locale = 'zh' then 'zh' else 'en' end;
begin
  if char_length(v_email) < 5 or char_length(v_email) > 254
     or v_email !~* '^[^@\s]+@[^@\s]+\.[^@\s]+$' then
    raise exception 'Invalid email format';
  end if;

  insert into public.waitlist_signups (email, team_or_org, robot_stack, locale)
  values (v_email, v_org, coalesce(p_robot_stack, '{}'), v_loc)
  on conflict (lower(email)) do nothing;

  return jsonb_build_object('ok', true);
end;
$$;

grant execute on function public.submit_waitlist(text, text, text[], text) to anon;
