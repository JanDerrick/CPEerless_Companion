# CPEerless Companion: Development, Deployment and Execution Guide

This guide takes you from an empty machine to a running local app, explains how the code is organised so you can extend it, and
walks through deploying it on Streamlit Community Cloud. Short version: [README.md](README.md).

**Contents:** 1 Overview · 2 Run it locally · 3 First-run tour · 4 Development · 5 Testing · 6 Deployment · 7 Troubleshooting · 8 Security and known limitations

---

## 1. Overview

```
 Student ──► Streamlit UI (views/*) ──► Orchestrator (agents/) ──► Tools (tools/*) ──► Gemini (utils/gemini_client.py)
                │                           │  guardrails first                │ deterministic helpers (Python AST check,
                │                           │  plan → validate → run           │ Boolean/QM solver, BM25 retrieval)
                ▼                           ▼
        Supabase Auth + Postgres (database/*)  ← user-scoped client + RLS: students only ever see their own rows
```

Design rules the code follows:

1. **Teach, don't just answer.** Prompts demand structured teaching (sections, hints before solutions, knowledge checks).
2. **Never execute student code.** Python gets `ast.parse` only; C-family languages get a bracket-balance heuristic; everything else is
   labelled "AI-assisted, not compiler-verified".
3. **Never trust the model's facts blindly.** Line numbers are re-located from code snippets, trace tables are validated, links/DOIs not on
   an allow-list are removed, PDF citations are checked against retrieved passages, Boolean results are computed in Python.
4. **Never say "saved" unless the database confirmed it.** A write that returns no row is treated as a failure.
5. **Treat all text as untrusted:** student code, PDFs and saved material are wrapped in tags and the model is told they are data.

Deviations from the original brief (all intentional):

| Change | Reason |
|---|---|
| `pages/` is named **`views/`** | Streamlit auto-publishes any `pages/` folder as a menu that would bypass the login gate. |
| Extra files: `tools/base.py`, `tools/cpe_tutor.py`, `utils/gemini_client.py`, `utils/prompts.py`, `views/_common.py`, `requirements-dev.txt`,  `database/rls_check.sql` | Shared code kept out of the UI; one place for every Gemini call. |
| No DELETE policy on `profiles` | Deleting a profile would orphan the auth account; account removal is an administrator action. |

---

## 2. Run it locally (execution)

### 2.1 Prerequisites
- Python 3.11 or newer, Git, a Google account (Gemini key), a free Supabase account.

### 2.2 Get the code running
```bash
cd cpe-buddy
python -m venv .venv                      # Windows: py -m venv .venv
source .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt       # runtime + test dependencies
```

### 2.3 Gemini API key
1. Open <https://aistudio.google.com/apikey> and create a key.
2. Pick a model with `GEMINI_MODEL`. The default is `gemini-3.8-flash`. For a free/low-quota classroom deployment try
   `gemini-3.5-flash-lite`. Google retires models regularly, so check <https://ai.google.dev/gemini-api/docs/models> before each semester.
   (When this project was written, that page said the Gemini 2.5 family was restricted for *new* projects, so it is not used.)

### 2.4 Supabase project
1. **Create the project** at <https://supabase.com/dashboard> → *New project*. Save the database password somewhere safe (the app does not need it).
2. **Auth settings:** *Authentication → Providers → Email*: enabled. *Confirm email*: **on** for production. Off is convenient for local
   testing because new accounts can log in immediately.
3. **Create the schema:** *SQL Editor → New query* → paste the whole of `database/schema.sql` → **Run**. Expect "Success. No rows returned".
   The script is idempotent, so re-running it is safe. In *Table Editor*, every table should show **RLS enabled**.
4. **Copy the keys:** *Project Settings → API (or API Keys)*: copy the **Project URL** and the **anon (legacy) / publishable** key.
   **Never** copy the `service_role` / `secret` key into this app (it would bypass RLS). The app aborts at start-up if it detects one.
   If a *publishable* key is rejected by your installed supabase-py version, use the legacy anon key instead.

### 2.5 Secrets
Either file works; Streamlit secrets win over environment variables.

```toml
# .streamlit/secrets.toml
GEMINI_API_KEY = "..."
GEMINI_MODEL = "gemini-3.8-flash"
SUPABASE_URL = "https://xxxx.supabase.co"
SUPABASE_ANON_KEY = "..."
```
or copy `.env.example` → `.env`. Both are git-ignored.

### 2.6 Start
```bash
streamlit run app.py
```
Open <http://localhost:8501>. If anything is missing the app shows a setup screen listing exactly which settings are absent.

---

## 3. First-run tour (acceptance walkthrough)

Do these once after setup. They double as a manual integration test of the live services.

1. **Create account → log in** (confirm the email first if confirmation is on). The sidebar should list 12 pages.
2. **Code Analyzer:** language *Python*, paste `for i in range(3)\n    print(i)` (note the missing colon) → *Debug My Code*.
   Expect a **Confirmed** syntax error on line 1 tagged "verified by Python parser", and original vs. suggested code shown separately.
3. Switch to *Trace My Code* with valid code. Expect a variable table labelled **"reasoned walkthrough, not a real run"**.
4. **AI Learning Buddy:** ask *"Explain this code, find errors, and give me 3 practice problems"* with code in a ``` block.
   Open **What CPEerless Companion did** to see the plan and each tool step. Press 💾 to save an answer.
5. **Digital Logic → Boolean lab:** `A + A'B` → minimal SOP `A + B`.
6. **PDF Learning Assistant:** upload a text-based lecture PDF → *Key definitions*, then ask a question. Citations look like `[file.pdf, p. 3]`.
   A scanned (image-only) PDF should produce an OCR message.
7. **Quiz and Practice:** make a 5-question quiz, submit, and read the explanations. *Learning Progress* should now show 1 quiz.
8. **Row Level Security:** create a second account, log in, and confirm it sees none of the first account's chats, saved items or quizzes.
   For a database-level proof run  `database/rls_check.sql` (instructions inside the file).
9. Log out, then log in again. Chat history and saved materials persist (they are in Supabase). Note that a browser *refresh* ends the session.

---

## 4. Development guide

### 4.1 Request flow (AI Learning Buddy)
1. `views/ai_buddy.py` validates the message and builds a `ToolContext` (level, code, history, PDFs, user-scoped DB client).
2. `Orchestrator.run()` (`agents/orchestrator.py`):
   1. **Guardrails** (`utils/guardrails.py`): profanity (obfuscation-aware, code excluded), harmful requests, off-topic redirect.
   2. **Plan** (`agents/planner.py`): rule-based. One operation → single step, no overhead. Several operations → multi-step plan.
   3. **Simple path:** run one tool. **Complex path:** Gemini *function calling* chooses and sequences tools. Hard limits: `MAX_TOOL_CALLS=6`,
      `MAX_AGENT_ROUNDS=5`, duplicate calls skipped, arguments validated against each tool's JSON schema, failures recorded and shown.
   4. **Assemble:** tool outputs + a short model wrap-up + follow-up suggestions; secrets redacted; activity summary returned.
3. The view saves both messages (only reports a problem if the database did not confirm).

### 4.2 Where things live

| Task | Edit |
|---|---|
| Change the tutor's personality/rules | `utils/prompts.py` (`BASE_SYSTEM`) |
| Change limits (upload size, tool calls, history) | `config.py` |
| Add or change a language | `utils/helpers.py` (`LANGUAGES`, `CODE_HIGHLIGHT`), `tools/code_analyzer.py` (static checks) |
| Add references | `utils/references.py` (`CATALOG`). **Verify each entry against the real book/docs before adding.** |
| Extend the profanity list | `EXTRA_BLOCKED_WORDS` setting, or `BLOCKED_WORDS` in `utils/guardrails.py` |
| Change colours | `.streamlit/config.toml` (theme) and `APP_CSS` in `utils/formatting.py` (maroon `#800000`, gold `#D4A017`) |
| Change a table or policy | `database/schema.sql` (idempotent), then the matching `database/*.py` |

### 4.3 Add a new tool (e.g. "Complexity Analyzer")
1. Create `tools/complexity.py` with a function that validates input, calls `utils.gemini_client` (`generate_text` / `generate_json`),
   validates the result, and returns a `ToolOutput`.
2. Register it in `agents/tool_registry.py` → `build_registry()`: name, one-sentence description, JSON-schema `parameters` (types `string`,
   `integer`, `boolean` with `enum`/`maxLength`/`minimum`/`maximum`), a handler `(ctx, args) -> ToolOutput`, and `requires` (`"code"`, `"docs"`,
   `"db"`, `"save"`) if it needs them. Tools whose requirements are not met are not offered to the model.
3. Teach the planner a keyword in `agents/planner.py` (`OPS`).
4. Add tests (mock `utils.gemini_client.generate_text/generate_json`; see `tests/test_code_analyzer.py`).

### 4.4 Add a page
Create `views/my_page.py` with `render()`, add its name to `PAGE_NAMES` and the module list in `app.py`. Use helpers from `views/_common.py`
(`show_error`, `save_button`, `goto`, `keep`). **Do not put database queries in views**; add a function to `database/` instead.

### 4.5 Streamlit gotchas already handled (keep them in mind)
- A Supabase client holds one user's login: **never** put it in `st.cache_resource`. It lives in `st.session_state["db"]`.
- Widget state is dropped when a page is not rendered; `keep()` re-assigns it. If you give a widget both a non-default `value=`/`index=`
  and `keep()`, Streamlit warns; use `st.session_state.setdefault(key, value)` instead (see `views/quizzes.py`).
- Navigation: call `goto(page)` (sets `_goto`; `app.py` applies it before the sidebar radio is created), then `st.rerun()` if not in a callback.
- Avoid `use_container_width=` (deprecated/removed in recent Streamlit versions); the code leaves it out for compatibility with 1.40+.

---

## 5. Testing

```bash
python -m pytest -q                    # all 161 tests
python -m pytest tests/test_code_analyzer.py -v
```

| File | Covers |
|---|---|
| `test_code_analyzer.py` | static checks, explain sections + retry, debug line-number verification, corrected code shown separately, trace table consistency, errors |
| `test_document_processing.py` | real PDFs built with PyMuPDF: page numbers, retrieval, scanned/corrupt/oversize files, citation checking, prompt-injection neutralising |
| `test_quiz_generator.py` | question counts, structure validation, grading, scoring, review topics |
| `test_guardrails.py` | profanity + obfuscation, false positives, code not rejected, off-topic, harmful, injection, secret redaction |
| `test_orchestrator.py` | planning, argument validation, function-calling loop, limits, duplicate/unknown tools, failure reporting, save authorisation |
| `test_digital_logic.py` | parser, truth tables, minimiser equivalence, K-map, base conversion |
| `test_database.py` | database modules with a mocked client, error translation, unconfirmed writes, token refresh decision |
| `test_gemini_client.py` | request building with real SDK types, retries, friendly errors, redaction |
| `test_app_smoke.py` | every page renders; chat, quiz and code-analysis flows end-to-end with mocks |

**Database check (optional):** `tests/postgres_rls/` runs `schema.sql` twice and 25 RLS behaviours (cross-user reads/writes/deletes, forged `user_id`,
message injection into another user's conversation, CHECK constraints, anon access, triggers, cascades) on a local PostgreSQL 16 with a stubbed `auth` schema.

**What is *not* covered automatically:** live Gemini behaviour (answer quality, real rate limits) and the live Supabase project (auth e-mails, its real `auth` schema).
Cover those with section 3 and `database/rls_check.sql`.

---

## 6. Deployment (Streamlit Community Cloud)

1. **Push to GitHub** (never commit secrets):
   ```bash
   git init && git add . && git status      # confirm .env and secrets.toml are NOT listed
   git commit -m "CPEerless Companion"
   git branch -M main
   git remote add origin https://github.com/<you>/cpeerless-companion.git
   git push -u origin main
   ```
2. Go to <https://share.streamlit.io> → sign in with GitHub → **Create app** → *Deploy a public app from GitHub*
   (a private repo works once you grant access). Repository: yours. Branch: `main`. Main file path: `app.py`.
3. **Advanced settings:** choose Python **3.12** (or 3.11), then paste your secrets in TOML form (same four keys as `secrets.toml.example`).
4. **Deploy.** The first build installs `requirements.txt` and takes a few minutes.
5. **Tell Supabase about the URL:** *Authentication → URL Configuration*: set **Site URL** to `https://<your-app>.streamlit.app` and add it under
   **Redirect URLs**. Without this, confirmation emails point to the wrong place.
6. **Post-deploy checks:** repeat the section 3 tour on the live URL; confirm a second account cannot see the first account's data.
7. **Updating:** `git push` to `main` redeploys automatically. Change secrets under *App settings → Secrets* (the app restarts).
   Database changes: edit `schema.sql` (idempotent) and run it in the SQL Editor *before* pushing code that needs it.
8. **Rollback:** revert the commit and push. Database changes are not rolled back automatically.

Operational notes:
- Free Supabase projects may pause after a period of inactivity; resume them from the dashboard.
- Free Gemini keys have rate limits. If students hit "usage limit" messages, switch `GEMINI_MODEL` to a lighter model or enable billing.
- Community Cloud apps sleep when idle and wake on the next visit.

---

## 7. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Setup screen: "Missing settings" | Secrets not found. Check the file name `.streamlit/secrets.toml` (local) or *App settings → Secrets* (cloud). Keys are case-sensitive. |
| "holds a privileged key" | You pasted the `service_role`/`secret` key. Use the public anon/publishable key. |
| "The AI service rejected our credentials" | Invalid or restricted `GEMINI_API_KEY`. Re-create it in AI Studio. |
| "configured AI model is not available" | `GEMINI_MODEL` is retired or unavailable to your key. Pick one from the [models page](https://ai.google.dev/gemini-api/docs/models). |
| "usage limit was reached" | Gemini rate limit/quota. Wait, use a lighter model, or enable billing. |
| "Please confirm your email first" | Confirm-email is on. Click the link in the email, or turn it off for local testing. |
| Confirmation link opens `localhost` or the wrong site | Set **Site URL** and **Redirect URLs** in Supabase (step 6.5). |
| "Couldn't … the database did not confirm the change" | Tables/policies missing or RLS blocking: re-run `schema.sql`; check the user is logged in (a refresh logs out). |
| "You don't have permission to do that" | An RLS policy rejected the request (e.g. wrong `user_id`). Re-run `schema.sql`; check `rls_check.sql`. |
| "Your session expired" | Token refresh failed (long idle, or the Supabase user was deleted). Log in again. |
| Page refresh logs me out | By design: login lives in server-side session state. Persisting logins across refreshes needs a cookie component (future work). |
| PDF: "contains no extractable text" | Scanned PDF. OCR it first (e.g. with an OCR tool), then upload. |
| PDF upload rejected | Larger than `MAX_PDF_MB` (15) or `MAX_PDF_PAGES` (150). Split the file or raise the limits in `config.py`. |
| Build fails on Streamlit Cloud | Check the build log. Make sure `requirements.txt` is in the repo root and Python is 3.11/3.12. |
| `ModuleNotFoundError` locally | Virtual environment not activated, or `pip install -r requirements.txt` not run. |
| Streamlit warning: "default value but also had its value set via Session State" | See 4.5. Use `setdefault` instead of `value=`. |

---

## 8. Security and known limitations

**Implemented:** user-scoped Supabase client with the public key only (RLS on every table, WITH CHECK on inserts, ownership check for
messages and quiz attempts); start-up refusal for privileged keys; no student code execution (`exec`/`eval`/imports are never used on
submissions; the Boolean parser is a hand-written parser, not `eval`); upload validation (extension, size, magic bytes, page limit, password-protected and
corrupt PDFs); injection-resistant prompts plus neutralising of instruction-like lines in PDFs; allow-listed tools with validated arguments and hard
call limits; secret redaction on every model output; friendly errors with no stack traces; PDFs never persisted.

**Honest limitations**
- **Not verified against live services while building.** Gemini and Supabase were not reachable from the build environment, so those paths were
  tested with mocks (161 tests); the real Streamlit server was booted and every page rendered; `schema.sql` and the RLS policies were verified on a local
  PostgreSQL 16 with a stubbed `auth` schema (25/25 checks). Run the section 3 tour on your real project before relying on it.
- Trace tables and "expected output" are AI reasoning, not a run. They are labelled as such and checked only for structure.
- Non-Python languages get only a bracket heuristic plus AI review. Use a real compiler for confirmation.
- Free-response quiz answers are graded by AI and can be wrong (labelled in the UI). Multiple-choice/true-false/identification are graded in Python.
- The reference catalog is curated from well-known course texts and official docs and is **not live-searched**. Verify entries and editions before release.
- The profanity list is a small starter list (English + some Filipino). Extend it for your campus.
- Off-topic filtering is a conservative heuristic plus the system prompt; a determined student can still drift off topic.
- Sessions end on browser refresh. There is no account deletion (needs the service key, deliberately not in the app).
- No OCR for scanned PDFs and no live web search.
