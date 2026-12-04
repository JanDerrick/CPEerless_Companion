-- =====================================================================
-- CPEerless Companion database schema (Supabase PostgreSQL)
-- Run this whole file once in: Supabase Dashboard -> SQL Editor -> New query.
-- It is idempotent: safe to run again.
-- =====================================================================

-- ---------- tables ----------------------------------------------------
create table if not exists public.profiles (
  id           uuid primary key references auth.users (id) on delete cascade,
  display_name text not null default 'Student',
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

create table if not exists public.conversations (
  id         uuid primary key default gen_random_uuid(),
  user_id    uuid not null references public.profiles (id) on delete cascade,
  title      text not null default 'New conversation',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.messages (
  id              uuid primary key default gen_random_uuid(),
  conversation_id uuid not null references public.conversations (id) on delete cascade,
  user_id         uuid not null references public.profiles (id) on delete cascade,
  role            text not null check (role in ('user', 'assistant', 'system')),
  content         text not null,
  metadata        jsonb not null default '{}'::jsonb,
  created_at      timestamptz not null default now()
);

create table if not exists public.saved_outputs (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references public.profiles (id) on delete cascade,
  output_type text not null check (output_type in (
                'Code Explanation', 'Code Debugging', 'Code Improvement', 'Study Reviewer', 'Quiz',
                'Concept Explanation', 'Electronics Assistance', 'Other Learning Materials')),
  title       text not null,
  content     text not null,            -- Markdown, or a JSON string for quizzes
  metadata    jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now()
);

create table if not exists public.quiz_attempts (
  id              uuid primary key default gen_random_uuid(),
  user_id         uuid not null references public.profiles (id) on delete cascade,
  saved_output_id uuid references public.saved_outputs (id) on delete set null,
  quiz_snapshot   jsonb not null,
  answers         jsonb not null,
  score           integer not null check (score >= 0),
  total_questions integer not null check (total_questions > 0),
  completed_at    timestamptz not null default now(),
  check (score <= total_questions)
);

create table if not exists public.learning_activity (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null references public.profiles (id) on delete cascade,
  activity_type text not null,
  topic         text not null default '',
  details       jsonb not null default '{}'::jsonb,
  created_at    timestamptz not null default now()
);

-- ---------- indexes ---------------------------------------------------
create index if not exists conversations_user_updated_idx on public.conversations (user_id, updated_at desc);
create index if not exists messages_conversation_created_idx on public.messages (conversation_id, created_at);
create index if not exists messages_user_idx on public.messages (user_id);
create index if not exists saved_outputs_user_created_idx on public.saved_outputs (user_id, created_at desc);
create index if not exists saved_outputs_user_type_idx on public.saved_outputs (user_id, output_type);
create index if not exists quiz_attempts_user_completed_idx on public.quiz_attempts (user_id, completed_at desc);
create index if not exists learning_activity_user_created_idx on public.learning_activity (user_id, created_at desc);

-- ---------- triggers --------------------------------------------------
create or replace function public.set_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at = now();
  return new;
end; $$;

drop trigger if exists profiles_set_updated_at on public.profiles;
create trigger profiles_set_updated_at before update on public.profiles
  for each row execute function public.set_updated_at();

drop trigger if exists conversations_set_updated_at on public.conversations;
create trigger conversations_set_updated_at before update on public.conversations
  for each row execute function public.set_updated_at();

-- New message -> bump the parent conversation so "recent conversations" sorts correctly.
create or replace function public.touch_conversation() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  update public.conversations set updated_at = now() where id = new.conversation_id;
  return new;
end; $$;

drop trigger if exists messages_touch_conversation on public.messages;
create trigger messages_touch_conversation after insert on public.messages
  for each row execute function public.touch_conversation();

-- New Supabase Auth user -> profile row (works even when email confirmation is required).
create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.profiles (id, display_name)
  values (new.id, coalesce(nullif(new.raw_user_meta_data ->> 'display_name', ''), split_part(new.email, '@', 1), 'Student'))
  on conflict (id) do nothing;
  return new;
end; $$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------- privileges ------------------------------------------------
-- Signed-in students use the 'authenticated' role; anonymous visitors get nothing.
revoke all on public.profiles, public.conversations, public.messages, public.saved_outputs,
              public.quiz_attempts, public.learning_activity from anon;
grant select, insert, update, delete on public.conversations, public.messages, public.saved_outputs,
              public.quiz_attempts, public.learning_activity to authenticated;
grant select, insert, update on public.profiles to authenticated;   -- no delete: see note below

-- ---------- Row Level Security ----------------------------------------
alter table public.profiles          enable row level security;
alter table public.conversations     enable row level security;
alter table public.messages          enable row level security;
alter table public.saved_outputs     enable row level security;
alter table public.quiz_attempts     enable row level security;
alter table public.learning_activity enable row level security;

-- profiles: students read/insert/update only their own row. There is intentionally NO delete policy:
-- deleting a profile would orphan the auth account. Account removal is an administrator action.
drop policy if exists profiles_select_own on public.profiles;
drop policy if exists profiles_insert_own on public.profiles;
drop policy if exists profiles_update_own on public.profiles;
create policy profiles_select_own on public.profiles for select to authenticated using (id = (select auth.uid()));
create policy profiles_insert_own on public.profiles for insert to authenticated with check (id = (select auth.uid()));
create policy profiles_update_own on public.profiles for update to authenticated
  using (id = (select auth.uid())) with check (id = (select auth.uid()));

-- conversations
drop policy if exists conversations_select_own on public.conversations;
drop policy if exists conversations_insert_own on public.conversations;
drop policy if exists conversations_update_own on public.conversations;
drop policy if exists conversations_delete_own on public.conversations;
create policy conversations_select_own on public.conversations for select to authenticated using (user_id = (select auth.uid()));
create policy conversations_insert_own on public.conversations for insert to authenticated with check (user_id = (select auth.uid()));
create policy conversations_update_own on public.conversations for update to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
create policy conversations_delete_own on public.conversations for delete to authenticated using (user_id = (select auth.uid()));

-- messages: owner of the row AND owner of the parent conversation
drop policy if exists messages_select_own on public.messages;
drop policy if exists messages_insert_own on public.messages;
drop policy if exists messages_update_own on public.messages;
drop policy if exists messages_delete_own on public.messages;
create policy messages_select_own on public.messages for select to authenticated
  using (user_id = (select auth.uid())
         and exists (select 1 from public.conversations c where c.id = conversation_id and c.user_id = (select auth.uid())));
create policy messages_insert_own on public.messages for insert to authenticated
  with check (user_id = (select auth.uid())
              and exists (select 1 from public.conversations c where c.id = conversation_id and c.user_id = (select auth.uid())));
create policy messages_update_own on public.messages for update to authenticated
  using (user_id = (select auth.uid())
         and exists (select 1 from public.conversations c where c.id = conversation_id and c.user_id = (select auth.uid())))
  with check (user_id = (select auth.uid())
              and exists (select 1 from public.conversations c where c.id = conversation_id and c.user_id = (select auth.uid())));
create policy messages_delete_own on public.messages for delete to authenticated
  using (user_id = (select auth.uid())
         and exists (select 1 from public.conversations c where c.id = conversation_id and c.user_id = (select auth.uid())));

-- saved_outputs, quiz_attempts, learning_activity: straightforward ownership
do $$
declare t text;
begin
  foreach t in array array['saved_outputs', 'quiz_attempts', 'learning_activity'] loop
    execute format('drop policy if exists %I on public.%I', t || '_select_own', t);
    execute format('drop policy if exists %I on public.%I', t || '_insert_own', t);
    execute format('drop policy if exists %I on public.%I', t || '_update_own', t);
    execute format('drop policy if exists %I on public.%I', t || '_delete_own', t);
    execute format('create policy %I on public.%I for select to authenticated using (user_id = (select auth.uid()))', t || '_select_own', t);
    execute format('create policy %I on public.%I for insert to authenticated with check (user_id = (select auth.uid()))', t || '_insert_own', t);
    execute format('create policy %I on public.%I for update to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()))', t || '_update_own', t);
    execute format('create policy %I on public.%I for delete to authenticated using (user_id = (select auth.uid()))', t || '_delete_own', t);
  end loop;
end $$;

-- A quiz attempt may only point at a saved output that belongs to the same student.
create or replace function public.check_attempt_owner() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  if new.saved_output_id is not null and not exists (
       select 1 from public.saved_outputs s where s.id = new.saved_output_id and s.user_id = new.user_id) then
    raise exception 'saved_output_id does not belong to this user';
  end if;
  return new;
end; $$;
drop trigger if exists quiz_attempts_check_owner on public.quiz_attempts;
create trigger quiz_attempts_check_owner before insert or update on public.quiz_attempts
  for each row execute function public.check_attempt_owner();
