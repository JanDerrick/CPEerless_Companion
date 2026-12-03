# Local PostgreSQL check of schema.sql and RLS (optional, not part of `pytest`)

Validates `database/schema.sql` (runs twice = idempotent) and 25 Row Level Security behaviours against a real PostgreSQL
(tested on 16) using a minimal stand-in for Supabase's `auth` schema.

```bash
createdb cpe
psql -d cpe -f tests/postgres_rls/stub_supabase_auth.sql      # roles anon/authenticated, auth.users, auth.uid()
psql -d cpe -v ON_ERROR_STOP=1 -f database/schema.sql
python tests/postgres_rls/run_rls_checks.py                    # expects: 25/25 passed
```

`run_rls_checks.py` calls `su postgres -c "psql -d cpe ..."` (Linux). Adjust `_run()` for your OS or run as a user that can `psql -d cpe`.
This does **not** replace testing against your real Supabase project (see `database/rls_check.sql`), because Supabase's real
`auth` schema and API layer differ slightly from the stub.
