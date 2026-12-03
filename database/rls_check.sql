-- Manual Row Level Security check. Run in the Supabase SQL Editor AFTER schema.sql and after two test accounts exist.
-- Replace the two UUIDs with real user ids (Authentication -> Users). Everything runs in a transaction that is rolled back.
begin;

-- Act as student A
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA","role":"authenticated"}', true);

insert into public.saved_outputs (user_id, output_type, title, content)
values ('AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA', 'Quiz', 'A private note', 'secret');       -- expected: succeeds

-- Student A must NOT be able to write rows for student B (expected: ERROR new row violates row-level security policy)
-- insert into public.saved_outputs (user_id, output_type, title, content)
-- values ('BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB', 'Quiz', 'forged', 'x');

-- Act as student B
select set_config('request.jwt.claims', '{"sub":"BBBBBBBB-BBBB-BBBB-BBBB-BBBBBBBBBBBB","role":"authenticated"}', true);
select count(*) as rows_visible_to_b from public.saved_outputs;                             -- expected: 0 (A's row is invisible)
delete from public.saved_outputs where title = 'A private note';                            -- expected: DELETE 0 (nothing matched under RLS)

-- Anonymous visitors get nothing
reset role;
set local role anon;
select count(*) from public.saved_outputs;                                                  -- expected: ERROR permission denied

rollback;
