# 🎓 CPE Buddy (CPEerless Companion)

An agentic, AI-powered learning companion for **Computer Engineering students**. It teaches students *how* to understand
problems instead of just handing out answers.

**Stack:** Streamlit · Python · Google Gemini API (official `google-genai` SDK) · Supabase (PostgreSQL + Auth + Row Level Security) ·
PyMuPDF · in-memory BM25 retrieval · deployable on Streamlit Community Cloud.

> 📘 **Full guide (execution, development, deployment, troubleshooting): [GUIDE.md](GUIDE.md)**

## Modules

| Module | What it does |
|---|---|
| **Code Analyzer** (highest priority) | Explain, Debug, Trace, Improve, Teach Me and Practice-problem modes for C, C++, Python, Java, JavaScript, Assembly, Arduino, Verilog and VHDL. Code is **never executed**; Python syntax is verified with the real parser, everything else is labelled AI-assisted. |
| AI Learning Buddy | Chat tutor with saved history, follow-up suggestions and an **agentic orchestrator** (multi-step requests, validated tool calls, activity summary). |
| Electronics and Hardware | Components, circuits, troubleshooting, Arduino/ESP32, circuit-photo review (observations vs. assumptions), safety reminders. |
| Digital Logic and Architecture | Tutor plus a deterministic **Boolean lab** (truth tables, minimal SOP, K-maps) and base converter, so results are always mathematically consistent. |
| PDF Learning Assistant | PyMuPDF extraction, page-tagged chunks, BM25 retrieval, summaries, definitions, formulas, **page-verified citations**. PDFs are never stored. |
| Quiz and Practice | 8 question types, answers hidden until submit, automatic + AI grading, explanations, misconceptions, attempts stored in Supabase. |
| Study Reviewer | Reviewers from a topic, PDFs, past conversations or saved material. |
| Library, History, Progress, Settings | Everything is private to the student (RLS). |

## Quick start (local)

1. **Install Python 3.11+** (3.12 recommended) from <https://www.python.org/downloads/>.
2. **Create a virtual environment**
   - Windows: `py -m venv .venv` then `.venv\Scripts\activate`
   - macOS/Linux: `python3 -m venv .venv` then `source .venv/bin/activate`
3. **Install requirements:** `pip install -r requirements.txt` (add `-r requirements-dev.txt` to run tests).
4. **Gemini API key:** create one at <https://aistudio.google.com/apikey>.
5. **Supabase project:** create one at <https://supabase.com/dashboard> (free tier is fine).
6. **Configure Auth:** *Authentication → Providers → Email* must be enabled. For quick local testing you may turn **Confirm email** off;
   keep it on in production.
7. **Create the tables:** open *SQL Editor → New query*, paste all of `database/schema.sql`, click **Run**. It creates the tables,
   indexes, triggers and RLS policies (safe to re-run).
8. **Configure secrets:** copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (or copy `.env.example` to `.env`) and fill in
   `GEMINI_API_KEY`, `SUPABASE_URL` and `SUPABASE_ANON_KEY` (*Project Settings → API*; use the **public anon/publishable** key, never the
   service-role/secret key. The app refuses to start if it detects one).
9. **Run:** `streamlit run app.py` → open <http://localhost:8501>, create an account, and log in.
10. **GitHub:** `git init`, `git add .`, `git commit -m "CPE Buddy"`, create an empty GitHub repo, then `git remote add origin <url>` and
    `git push -u origin main`. The `.gitignore` already excludes `.env` and `secrets.toml`.
11. **Deploy:** <https://share.streamlit.io> → *Create app* → pick your repo, branch `main`, main file `app.py`.
12. **Cloud secrets:** *Advanced settings → Secrets*, paste the contents of your `secrets.toml`. In Supabase set *Authentication → URL
    Configuration → Site URL* to your `https://<app>.streamlit.app` address so confirmation emails link back correctly.
13. **Trouble?** See the troubleshooting table in [GUIDE.md](GUIDE.md#7-troubleshooting).

## Configuration

| Setting | Required | Notes |
|---|---|---|
| `GEMINI_API_KEY` | yes | Google AI Studio key |
| `GEMINI_MODEL` | no | Default `gemini-3.8-flash`. Cheaper: `gemini-3.5-flash-lite`. Check the [current model list](https://ai.google.dev/gemini-api/docs/models). |
| `SUPABASE_URL` | yes | `https://<ref>.supabase.co` |
| `SUPABASE_ANON_KEY` | yes | Public key only |
| `EXTRA_BLOCKED_WORDS` | no | Comma-separated additions to the profanity list |

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q          # 161 tests, no network or API keys needed
```

AI and database calls are mocked in the automated tests. See the manual integration checklist in the guide and
`database/rls_check.sql` for verifying Row Level Security against your real Supabase project.

## Project layout

```
app.py  config.py            entry point, settings
agents/                      orchestrator, planner, tool registry (controlled function calling)
tools/                       code analyzer/tracer/debugger/improver, tutors, PDF, quiz, reviewer
database/                    Supabase modules + schema.sql (tables, indexes, triggers, RLS)
auth/                        login, register, session + token refresh
views/                       the 12 pages (named views/, not pages/, so Streamlit's auto-menu cannot bypass login)
utils/                       guardrails, validators, retrieval, references, Gemini wrapper, prompts, formatting
tests/                       pytest suite
```
