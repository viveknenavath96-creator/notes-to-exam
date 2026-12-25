# Notes-to-Exam

**Drop in your lecture PDFs and notes. Ask anything and get grounded answers with exact page receipts. Sit auto-graded mock exams and practice sets, then drill only the topics you keep getting wrong.**

A multi-user study studio: every student signs in with their own account, and every answer is assembled from sentences in *their own* documents with exact page citations (click a citation to open the page image with the passage highlighted). Practice and mock exams are generated from the same indexed passages, graded on the server, and turned into per-topic mastery analytics with a one-click focus quiz and retake loop.

**Your uploads are the only default source.** A fresh account starts with an empty library. The bundled CS 230 demo pack is strictly opt-in: it is never used for your questions, quiz questions, answer options, refusal suggestions, focus quizzes or sample report unless you explicitly load it — and even when it is loaded, your own sources stay the default for Ask, Practice and Progress.

**Accounts and isolation.** Registration, login, password recovery, profiles, document/quiz/result ownership rows and mirrored source files use **Supabase Auth + PostgreSQL (with RLS) + private Storage**. Flask talks to Supabase only from the server with the service-role key; that key never reaches the browser. Each student gets a physically separate `Library` under `data/users/<user_id>/`, and every API route checks both the session user and their ownership rows — hiding buttons in the frontend is never the protection. Parsing, retrieval, embedding, question generation and grading still run on this machine. No telemetry, no CDN, no external fonts or scripts.

![Landing page](docs/screenshots/01-hero.png)

---

## Quick start

### 1. Supabase project setup (once)

1. Create a project at <https://supabase.com> (free tier is fine).
2. In the project's **SQL Editor**, run `db_migrations/001_initial_schema.sql`, then `db_migrations/002_admin_and_storage.sql`. Both are idempotent. Migration 002 adds `student_profiles.is_admin` and creates the private `student-files` Storage bucket (the app also creates that bucket on first upload if it is missing).
3. In **Project Settings → API**, copy the **Project URL**, the **anon/publishable key** and the **service_role/secret key**.
4. Copy `.env.example` to `.env` and fill in:
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `SUPABASE_SERVICE_KEY` (server-only secret — never put it in JS or commit it)
   - `FLASK_SECRET_KEY` (a long random string, e.g. `python -c "import secrets; print(secrets.token_hex(32))"`)
   - `PUBLIC_BASE_URL` (recommended for local use: `http://127.0.0.1:8765`) — the public address used in confirmation and password-reset email links. If unset, the app uses whichever host you opened in the browser.
   - optional: `SUPABASE_STORAGE_BUCKET` (default `student-files`), `NTE_HOST`, `NTE_PORT`, `NTE_DATA_DIR`, `NTE_SESSION_HOURS`, `SESSION_COOKIE_SECURE=true` when serving over HTTPS, `NTE_TRUST_PROXY=true` only when running behind an HTTPS reverse proxy such as Render.
5. In **Authentication → URL Configuration** (Supabase Dashboard):
   - **Site URL:** `http://127.0.0.1:8765`
   - **Redirect URLs:** add `http://127.0.0.1:8765/auth/confirm` (if you also open the app at `http://localhost:8765`, add `http://localhost:8765/auth/confirm` too).
   This exact URL is what the app sends as `emailRedirectTo` when a student registers and as the redirect for password-reset emails. If it is missing from the allowlist, Supabase silently falls back to the Site URL, which is why an unconfigured project can send students to `http://localhost:3000` and show "This site can't be reached".
6. **Email confirmation (keep it on):** the app never disables confirmation. Registration sends a Supabase confirmation email whose link returns to `http://127.0.0.1:8765/auth/confirm`; that page validates the token with Flask and takes the student to the sign-in page with an "Email confirmed" notice. Supabase's built-in SMTP only allows a couple of emails per hour, so for real use configure your own SMTP under **Authentication → SMTP Settings** (or wait when the form shows the "too many confirmation emails" message). The sign-in page has a **Resend it** link for lost or expired confirmation emails.
7. **Admin access:** register normally through `/auth`, then promote yourself from the project folder:
   ```bash
   python manage.py grant-admin you@example.com
   python manage.py list
   python manage.py revoke-admin you@example.com
   ```
   (`manage.py` is a local CLI that uses the service-role key; there is no web route for granting admin. You can also run `UPDATE student_profiles SET is_admin = true WHERE email = 'you@example.com';` in the SQL editor after migration 002.) Admin rights are re-checked against the database on every request.

### 2. Run the app

```bash
# Python 3.12+ (pinned to 3.12.8 in .python-version; built and tested on 3.14)
pip install -r requirements.txt
python app.py                       # → http://127.0.0.1:8765

python app.py --port 9000           # custom port
python app.py --dev                 # Flask dev server with debug (local only — never in production)
```

Open <http://127.0.0.1:8765>:

1. **Create an account** via `/auth` (or click **Log in / Create account** in the homepage header). Registration asks for full name, email, optional phone, password and confirm password. Open the confirmation link in your inbox: it verifies your email with Supabase, returns to `/auth/confirm` on this Flask app, and redirects you to the sign-in page with a success notice. Then log in with email + password. Sessions are server-side signed cookies (HttpOnly, SameSite=Lax) and every write API is CSRF-protected. The homepage is public, but the student-only studio tabs (Ask, Practice, Progress, Library) require an account: clicking into one while logged out — or opening a deep link such as `/?tab=practice` — redirects to `/auth?mode=login&next=...` and returns you to that tab after signing in.
2. Go to **Studio → Library** and drop in a lecture PDF, a Markdown/text file, or paste notes directly. Everything is parsed page by page and indexed under your private folder (a couple of seconds).
3. **Ask** a question — the answer quotes your pages with numbered citations. Click a citation to open the **Source Lens** with the exact page and highlighted passage.
4. **Practice** — pick a mock exam or practice set, choose the mix of question types, then sit it. Short answers are graded against a rubric.
5. **Dashboard** (`/dashboard`) — your uploaded notes, generated quizzes and graded attempts with average score and weak topics. Admins also get `/admin` with a read-only overview of all students plus account deletion.

Runtime state lives under `data/users/<user_id>/` (created on first sign-in; ownership rows and mirrored files live in Supabase). Optional environment variables: `PUBLIC_BASE_URL`, `NTE_HOST`, `NTE_PORT`, `NTE_DATA_DIR` (root folder for local library, index, rendered pages and quizzes — default `data/`).

**Light / Dark theme.** Every page (`/`, `/auth`, `/auth/confirm`, `/dashboard`, `/admin`) has a visible sun/moon toggle in its header. First-time visitors always start in **Light Mode** (the OS dark preference is ignored); the choice is saved in `localStorage` under `nte.theme`, applied by a tiny inline script before first paint (so there is no flash of the wrong theme), and restored on every page and the next visit. The shared controller is `static/js/theme.js`; the hero canvas listens for the `nte:theme` event to recolour itself.

### 3. Deploying on Render (production)

The repository is ready for [Render](https://render.com) as a Python web service. Nothing in this repo creates or pays for a service by itself — you connect your own private GitHub repository and click through the Render Dashboard.

**What is already in the project**

| File | Purpose |
|---|---|
| `requirements.txt` | Pinned runtime dependencies, including `gunicorn==27.0.1` (the production WSGI server). |
| `.python-version` | Pins Python `3.12.8` (numpy 2.5 needs Python 3.12+). |
| `Procfile` | `web: gunicorn app:app --bind 0.0.0.0:$PORT ...` for hosts that read Procfiles. |
| `render.yaml` | Render Blueprint: build/start commands, `/api/health` health check, env-var names (secrets use `sync: false`, `FLASK_SECRET_KEY` is generated by Render). |
| `app.py` (`app = create_app()`) | WSGI entry point `app:app` imported by Gunicorn. `python app.py` also honours `PORT` and binds `0.0.0.0` when `PORT` is set. |
| `.gitignore` | Blocks `.env`, keys, credentials, `data/`, uploads, logs and screenshots from Git. |

**Build command (Render → Build Command)**

```bash
pip install --upgrade pip && pip install -r requirements.txt
```

**Start command (Render → Start Command)**

```bash
gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --worker-class gthread --timeout 180 --graceful-timeout 30 --keep-alive 5 --forwarded-allow-ips="*" --access-logfile - --error-logfile -
```

- `--workers 1 --threads 8 --worker-class gthread` is deliberate: the per-student library cache and index live in local files + memory, so one process with threads listens on Render's `$PORT`. Do not add more workers on one instance.
- `--timeout 180` allows large PDF uploads and indexing to finish.
- `--forwarded-allow-ips="*"` lets Gunicorn trust Render's proxy headers; combined with `NTE_TRUST_PROXY=true` the app sees `https://` and sets HSTS.
- Never run `python app.py --dev` (Flask debug server) in production.

**Environment variables to set in the Render Dashboard (names only — never commit values)**

| Name | Required? | Notes |
|---|---|---|
| `SUPABASE_URL` | Yes | Supabase Project URL. |
| `SUPABASE_ANON_KEY` | Yes | Supabase anon/publishable key. |
| `SUPABASE_SERVICE_KEY` | Yes | Server-only service-role/secret key. Mark as secret; never expose to the browser. |
| `FLASK_SECRET_KEY` | Yes | Long random string used to sign session cookies. `render.yaml` sets `generateValue: true`; if you create the service manually, generate one with `python -c "import secrets; print(secrets.token_hex(32))"`. |
| `PUBLIC_BASE_URL` | Yes (recommended) | Your live HTTPS URL, e.g. `https://<service-name>.onrender.com` (no trailing slash). If unset on Render, the app falls back to Render's `RENDER_EXTERNAL_URL`. |
| `SESSION_COOKIE_SECURE` | Preset `true` | HTTPS-only session cookie. Defaults to `true` when `PUBLIC_BASE_URL` is `https://` or `RENDER=true`; set `false` only for local `http://` testing. |
| `NTE_TRUST_PROXY` | Preset `true` | Trust `X-Forwarded-Proto/Host` from Render's proxy so `request.is_secure`/HSTS work. Leave `false` locally. |
| `SUPABASE_STORAGE_BUCKET` | Preset `student-files` | Private bucket for mirrored uploads. |
| `NTE_SESSION_HOURS` | Preset `12` | Session lifetime in hours (minimum 1). |
| `NTE_DATA_DIR` | Only with a persistent disk | Root folder for the local study cache (default `data/`). Set to the disk's mount path (e.g. `/var/data`) on a paid plan. |

**Deploy steps**

1. On GitHub, create a **private** repository and push this project (`.env` is ignored — verify with `git status` that it is not staged). Never commit `data/` or `.env`.
2. In the Render Dashboard choose **New + → Blueprint** and pick the repository (or **New + → Web Service** and enter the build/start commands above manually). If asked for a branch, use your default branch.
3. Enter the secret values for `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_KEY` and `PUBLIC_BASE_URL` when prompted (or later under **Environment**). Generate `FLASK_SECRET_KEY` if Render did not do so automatically.
4. Deploy and wait for the health check at `/api/health` to pass. Copy the service URL Render gives you (`https://<service-name>.onrender.com`).
5. Set `PUBLIC_BASE_URL` to that exact URL (no trailing slash) and save — Render restarts the service with the new value.
6. In **Supabase Dashboard → Authentication → URL Configuration**:
   - add `https://<service-name>.onrender.com` as a **Redirect URL** and set **Site URL** to it for production;
   - keep (or add) `https://<service-name>.onrender.com/auth/confirm` in **Redirect URLs** — this is where confirmation and password-reset emails return; the page is `/auth/confirm`.
   - You can keep the local `http://127.0.0.1:8765/...` entries for local development.
7. Make sure `db_migrations/001_initial_schema.sql` and `db_migrations/002_admin_and_storage.sql` have been run in the production Supabase project, and configure **custom SMTP** (see Honest limits) before real students register.
8. Run the old `manage.py` admin commands locally against the same Supabase project, or promote yourself in the SQL editor.

**Important Render free-plan notes**

- **Ephemeral filesystem:** on the free plan, files written to the instance (including the local study cache under `data/`) are lost on every restart, deploy or spin-down. Uploaded source files are mirrored to private Supabase Storage and ownership/quiz/result rows live in Supabase PostgreSQL, but the app does **not** yet rebuild each student's local index, rendered pages and generated quiz files from Supabase on a cold start. After a restart, students can still sign in and their Supabase rows are intact, but their local library may appear empty until they re-upload; treat this as a real limitation for graded/real use. To avoid it, attach a Render persistent disk (paid plan) mounted at e.g. `/var/data` and set `NTE_DATA_DIR=/var/data`. Keep exactly one instance either way.
- **Spin-down:** free web services sleep after a period of inactivity, so the first visit afterwards takes several seconds to wake up.
- **Secrets:** set real keys only in Render's Environment/Secret Files UI, never in `render.yaml`. If keys were ever shared or committed, rotate them in Supabase → Project Settings → API and update Render.

### The optional demo pack

The **Library** tab shows an *"Optional demo pack — not loaded"* banner. Click **Load demo pack** to index the bundled **CS 230 · Machine Learning Foundations** course (4 lecture PDFs × 6 pages + a 2-page markdown study-notes pack = 26 pages, 75 passages, 18 topics). Remove it again with **Remove demo pack** — your own uploads are untouched.

Scope rules, enforced in the engine and covered by tests:

| Situation | What Ask / Practice / Progress use by default |
|---|---|
| Empty library | Nothing — Ask refuses with an honest "library is empty" message, Practice shows an empty state, Progress shows no sample. |
| Your own uploads exist (demo pack not loaded) | **Only your documents.** |
| You explicitly loaded the demo pack **and** have your own uploads | **Only your documents** — the demo pack is excluded from answers, quiz questions, distractors, topics, suggestions, focus quizzes and the sample attempt. You can still tick a demo source explicitly in the Ask source filter or the Practice source picker. |
| You explicitly loaded the demo pack and have nothing of your own | The demo pack (clearly labelled), until you add your own material. |
| Explicit `doc_ids` in an API call | Exactly those documents. |

---

## What you can do

| | |
|---|---|
| **Ask with receipts** | Type a question in plain language. The answer is extractive — assembled from the source sentences, never invented — with numbered citation chips. Each chip opens the **Source Lens**: the rendered PDF page (or the original notes) with the quoted passage highlighted at the exact position. Questions your sources cannot answer are refused honestly instead of hallucinated. |
| **Practice sets** | Choose question types and counts, filter by source or topic, and get a set with instant per-question checks: multiple choice and true/false are graded the moment you pick; short answers get a rubric verdict with key-point coverage, a similarity score and a model answer. |
| **Mock exams** | Exam conditions: countdown timer, no feedback until you submit, jump palette, confirmation for blanks, auto-submit at zero. Submit to get a full graded report. |
| **Weak-topic analytics** | Every attempt is broken down by topic (mastery %, weak / developing / strong) and by question type. The report recommends what to do next, lists the exact source pages for each weak topic, and builds a **focus quiz** from just those sections — still scoped to the sources the exam came from. |
| **Progress radar** | Graded attempts and generated quizzes are saved to your account (PostgreSQL ownership rows + per-student library). Progress shows your trend across attempts, mastery bars per topic, and an attempt history with focus / retake / view / delete actions. With no attempts yet and sources on the shelf, it offers a clearly-labelled *Sample attempt* built from your current default sources. |
| **Library** | Drag in PDFs, Markdown or text files (or paste notes directly). Notes are split into virtual pages at headings and `<!-- page break -->` markers. Delete sources you no longer need; load or remove the optional demo pack as one unit. |

---

## Optional demo pack: what to ask

After clicking **Load demo pack** in the Library, try these in **Ask**:

- `What is cross-entropy?`
- `Explain the bias-variance tradeoff`
- `What is the difference between L1 and L2 regularization?`
- `When should you prefer recall over precision?`
- `How does backpropagation work?`
- `Who won the 1998 FIFA World Cup?` → honest refusal with suggestions

With only your own sources loaded, a demo-only question such as `What is cross-entropy?` is refused — and the test suite asserts that no CS 230 term leaks into answers, quiz questions, distractors, topics, suggestions or the sample report.

---

## How it works

```
 PDF / Markdown / pasted notes
        │
        ▼
 parsing.py     page-by-page text + positioned lines (PyMuPDF) / structured blocks (notes)
        │       inferred section headings, formulas, callouts, code
        ▼
 chunking.py    structure-aware, ~100-word passages that never cross a page boundary
        │       (so every citation page is exact); review sections flagged
        ▼
 retrieval.py   hybrid index built with pandas + scikit-learn:
        │         • BM25 keyword score (pure Python)
        │         • word TF-IDF cosine
        │         • character n-gram TF-IDF cosine (typo / spelling robust)
        │         • LSA dense embeddings (TruncatedSVD; dimension adapts to library size)
        │       fused, then MMR-reranked for diverse evidence
        ▼
 qa.py          deterministic extractive answering: intent detection
        │       (definition / process / compare / list / preference …),
        │       sentence scoring, comparison & preference synthesis,
        │       out-of-domain gate scoped to the selected documents
        ▼
 quizgen.py     MCQ (cloze + reverse-definition), true/false (term or number
        │       mutation), short answer (reference + key points) — with seed
        │       diversity and topic/source filters. Question banks and
        │       distractor pools are built only from the scoped chunks.
        ▼
 grading.py     instant checks, rubric short-answer grading (key-point coverage
        │       + hybrid similarity, earned rounded to 0.25), topic & type
        │       analytics, recommendations, focus topics, review payloads
        ▼
 library.py     persistent state (data/), index persistence (joblib),
                scope resolution (your sources by default), demo pack
                opt-in/removal, page rendering + highlight rects, quiz
                storage, scope-aware sample attempt
```

**Visual direction.** A "study atelier" editorial look: warm cream paper with a film grain, ink black, cobalt / lime / coral accents, Instrument Serif display type against Manrope and IBM Plex Mono, a kinetic marquee, a paper-collage hero with a live "concept constellation" canvas (seeded from your default sources), and a complete Light / Dark theme. Light Mode is the default for first-time visitors; every page has a visible sun/moon toggle in the header, the choice is saved in `localStorage` (`nte.theme`) and applied before first paint so there is no wrong-theme flash. All fonts are local `woff2` files — no external requests. Reflections and motion respect `prefers-reduced-motion`; layouts adapt down to 360 px phones.

**Frontend.** Server-rendered single page (Jinja template) + plain JavaScript modules attached to `window.NTE` — no build step, no Node, no CDN:

| File | Responsibility |
|---|---|
| `static/js/theme.js` | shared Light / Dark controller loaded on every page: pre-paint default, `#themeToggle` click binding, `localStorage` persistence (`nte.theme`), cross-tab sync, `theme-color` meta, `nte:theme` event |
| `static/js/core.js` | state, API helper, icons, formatting, tabs, toasts, confirm dialog, scope helpers, hero canvas & preview |
| `static/js/lens.js` | Source Lens overlay (PDF highlight rects, notes blocks, paging, keyboard) |
| `static/js/ask.js` | chat thread, answers, citation chips, follow-ups, source filter |
| `static/js/practice.js` | builder, quiz lifecycle, topic & focus quiz entry points, scope-aware payloads |
| `static/js/exam.js` | exam runner (timer, palette, instant checks) and results report |
| `static/js/progress.js` | progress hero, trend, mastery aggregation, history, scope-aware sample preview |
| `static/js/library.js` | source shelf, uploads (drag-and-drop), paste notes, delete, load/remove demo pack |
| `static/js/main.js` | boot order, deep links (`#practice`, `#progress`, `#library`, `?tab=`), shortcuts |

Styles are split by surface in `static/css/` (`base`, `hero`, `studio`, `lens`, `practice`, `results`, `workspace`, `responsive`).

---

## Project layout

```
notes-to-exam/
├─ app.py                     Flask app: pages, auth/CSRF, studio JSON API, admin API, WSGI entry point `app:app`, waitress/gunicorn entry
├─ backend.py                 SupabaseBackend: Auth (signup, email confirmation, login, recovery, resend) + PostgreSQL ownership rows + Storage + admin (server-only)
├─ manage.py                  local CLI: grant-admin / revoke-admin / list (no web route)
├─ Procfile                   Render/Heroku-style web process: gunicorn app:app on 0.0.0.0:$PORT
├─ render.yaml                Render Blueprint: build/start commands, /api/health health check, env-var names (secrets not stored)
├─ .python-version            Python 3.12.8 pinned for Render (numpy 2.5 requires 3.12+)
├─ db_migrations/
│  ├─ 001_initial_schema.sql  profiles, documents, quizzes, exam results + RLS policies
│  └─ 002_admin_and_storage.sql  is_admin column + private student-files Storage bucket
├─ engine/
│  ├─ parsing.py              PDF text/layout extraction, notes → structured pages
│  ├─ chunking.py             structure-aware chunking
│  ├─ concepts.py             definitions, facts, terms, keyphrases
│  ├─ retrieval.py            hybrid index, BM25, TF-IDF, LSA, MMR
│  ├─ qa.py                   grounded answering + out-of-domain gate
│  ├─ quizgen.py              MCQ / true-false / short-answer generation
│  ├─ grading.py              checks, rubric grading, analytics, recommendations
│  ├─ library.py              persistence, ingestion, scope resolution, page views, quizzes, sample attempt
│  └─ textutil.py             tokenising, stemming, sentence splitting, helpers
├─ templates/index.html       the public homepage + single-page studio
├─ templates/auth.html        registration, login, forgot-password, reset-password and resend-confirmation panels
├─ templates/auth_confirm.html  landing page for Supabase email links (confirmation + recovery callback)
├─ templates/dashboard.html   private student dashboard (documents, quizzes, results, progress)
├─ templates/admin.html       admin-only overview
├─ static/                    css/, js/, fonts/, favicon.svg
├─ demo_pack/                 optional CS 230 lecture PDFs + study notes (.md) — never loaded automatically
├─ scripts/                   build_demo_pack.py + demo_content.py (regenerate the PDFs)
├─ tests/                     unittest suite (engine, API, parsing/chunking, auth/isolation/admin, deployment config + theme)
├─ e2e_walkthrough.py         legacy pre-accounts browser walkthrough (see Testing)
├─ docs/screenshots/          curated screenshots captured by the walkthrough
├─ data/                      runtime state; per-student libraries under data/users/<user_id>/
├─ .env.example               safe placeholders (copy to .env; .env is git-ignored)
└─ requirements.txt
```

---

## API reference

All endpoints are JSON unless noted; errors are `{"error": "...", "message": "..."}` (plus a stable `code` where useful) with an appropriate status code. Pages: `/` (public landing page; `/?tab=ask|practice|progress|library` is student-only and redirects anonymous visitors to `/auth?mode=login&next=/?tab=...`), `/auth` (register/login/recovery/resend), `/auth/confirm` (Supabase email-link callback), `/dashboard` (signed-in), `/admin` (admin only).

**Auth and CSRF.** Authentication is enforced centrally in a `before_request` gate: every `/api/*` route is private unless its endpoint is on the public allow-list (`/api/health` and `/api/auth/register|login|logout|me|confirm|resend-confirmation|recovery|reset-password`). Anonymous calls — `GET` or `POST`/`DELETE`, with or without a CSRF token — receive `401 {"error": "Authentication required. Please sign in.", "code": "auth_required"}` as JSON before CSRF is checked, so clients never get an HTML login page or a misleading CSRF error. Signed-in students calling admin endpoints get `403`. All `POST`/`DELETE` `/api/*` requests except `/api/auth/logout` require the per-session CSRF token from the page's `<meta name="csrf-token">` in the `X-CSRF-Token` header, and cross-site `Origin` / `Sec-Fetch-Site` values are rejected with `403`. `NTE.api()` in `static/js/core.js` adds the header automatically and redirects to login (once, preserving the current page or studio tab) on any `401`; the standalone auth/dashboard/admin pages do the same inline. Student panels never show an endless spinner for a missing private overview — anonymous visitors see a sign-in card and a failed overview request offers **Try again**.

| Method & path | Purpose |
|---|---|
| `GET /` | Public homepage + studio shell |
| `GET /?tab=ask｜practice｜progress｜library` | Student-only studio deep link: anonymous visitors are redirected to `/auth?mode=login&next=/?tab=<tab>`; signed-in students get the page (the tab opens after login) |
| `GET /auth?mode=register｜login&next=/path` | Registration or login page (forgot/reset panels included); when already signed in, redirects to a safe relative `next` target or `/dashboard` |
| `GET /auth/confirm` | Landing page for Supabase email links (served with `no-store`, `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex`). Reads one-time tokens from the URL **fragment**, validates them via `POST /api/auth/confirm`, then sends the student to `/auth?mode=login&confirmed=1`. Recovery links are forwarded to `/auth`, where the reset-password panel lives. |
| `POST /api/auth/register` | `{full_name, email, phone?, password, confirm_password}` → `201 {ok, user, needs_email_confirmation, message}`. Validates every field, blocks duplicate emails, ignores any `is_admin`/`role` fields, never stores plaintext passwords. Supabase is called with `email_redirect_to = PUBLIC_BASE_URL + /auth/confirm`, so the confirmation link always returns to this Flask app (Supabase email confirmation stays enabled). |
| `POST /api/auth/confirm` | `{access_token}` (from the callback URL fragment) or `{token_hash, type}` (for `TokenHash`-style templates). Verifies the token with Supabase Auth server-side, ensures the student profile exists, and returns `{ok, message, email, redirect: "/auth?mode=login&confirmed=1"}`. It never creates a login session, never stores or logs the token, and returns `400 invalid_confirmation_token` for expired/reused/bogus links. Requires the CSRF header. |
| `POST /api/auth/resend-confirmation` | `{email}` → generic `200` message (never reveals whether an account exists or is already confirmed) and sends a fresh signup confirmation email whose link returns to `/auth/confirm`. Surfaces the Supabase email rate limit as `429`. Requires the CSRF header. |
| `POST /api/auth/login` | `{email, password, next?}` → `{ok, user, redirect, csrf_token}`. Starts a fresh session and sends students to `/dashboard` (or a safe relative `next`). An unconfirmed account gets `403 {code: "email_not_confirmed"}` with a clear message. |
| `POST /api/auth/logout` | Clears the session → `{ok, redirect: "/"}`. Never blocked by CSRF so users cannot get stuck. |
| `GET /api/auth/me` | Current `{ok, user: {id, email, full_name, is_admin}, csrf_token}` or `401` |
| `POST /api/auth/recovery` | `{email}` → generic `200` message (never reveals whether the account exists) and emails a Supabase reset link that returns to `/auth/confirm` (the callback forwards it to `/auth` and opens the reset panel). If Supabase rejects the email with `over_email_send_rate_limit`, returns `429 {code: "rate_limit", error: "Too many password reset emails have been requested right now, so no new reset email was sent. Please wait a while and try again."}` instead of pretending the email was sent. The reset form ignores repeated submits while a request is in flight and keeps the button disabled for 30 seconds afterwards. |
| `POST /api/auth/reset-password` | `{access_token, password, confirm_password}` from the recovery link hash → updates the password, then asks the student to sign in |
| `GET /dashboard` · `GET /api/dashboard` | Signed-in student's documents, quizzes, graded attempts and progress summary |
| `GET /admin` | Admin-only HTML overview (signed-in non-admins get `403 Admin access required`; anonymous visitors are sent to login) |
| `GET /api/admin/overview` · `/api/admin/students` · `/api/admin/students/<user_id>` | Admin-only totals, student list, per-student detail (normal students get `403`) |
| `DELETE /api/admin/students/<user_id>` | Admin-only delete: removes the Supabase Auth user (profiles/rows cascade), mirrored Storage files and the student's local library folder. An admin cannot delete their own account. |
| `GET /api/health` | Liveness + counts (counts reflect the signed-in student's library, `0` when anonymous) |
| `GET /api/overview` | Course, docs (each with `is_demo`), topics, stats, `default_scope` (`empty` / `user` / `demo`), `default_doc_ids`, `default_stats`, `demo_available`, `has_demo`, suggestions derived from the default scope, engine info |
| `POST /api/ask` | `{question, doc_ids?, topics?}` → grounded answer (`lead`, `points`, `citations[]` with quotes, `confidence`, `follow_ups`, `plain_text`, `meta.searched`) or `{found: false, message, suggestions}`. Without `doc_ids`, searches your own sources (demo pack only when it is all there is). |
| `GET /api/documents/<id>/pages/<n>?quotes_json=[...]` | Page view: PDF image URL + dimensions + highlight rects, or notes blocks |
| `GET /api/documents/<id>/pages/<n>/image` · `GET /api/documents/<id>/file` | Rendered page image (PNG) · original file |
| `POST /api/quizzes` | `{mode: "mock"｜"practice", counts: {mcq, truefalse, short}, doc_ids?, topics?, seed?}` → 201 public quiz (answers hidden, includes `doc_ids`). Without `doc_ids`, built only from your default sources. |
| `GET /api/quizzes/<id>` | Public quiz payload |
| `POST /api/quizzes/<id>/check` | `{question_id, answer}` → instant verdict, earned points, feedback, key points, model answer, citation |
| `POST /api/quizzes/<id>/grade` | `{answers: {qid: answer}}` → full graded result: score, grade, `doc_ids`, topic mastery, weak / developing / strong lists, by-type breakdown, recommendations, focus topics, review items |
| `GET /api/sample-attempt` | Deterministic, clearly-labelled (`is_sample: true`) sample graded result built from your default scope for the Progress preview (404 when the library is empty) |
| `POST /api/upload` | multipart `files` (≤ 8 files, PDF / MD / TXT, ≤ 40 MB per request) → `{added, errors, overview}` |
| `POST /api/notes` | `{text, title?}` → `{added, overview}` |
| `DELETE /api/documents/<id>` | Remove a source and rebuild the index |
| `POST /api/demo/restore` | **Explicit opt-in:** index any missing demo-pack files → `{added, overview}` |
| `DELETE /api/demo` | Remove every demo-pack source from the shelf and index (your uploads stay) → `{removed, overview}` |

All studio routes below are scoped to the signed-in student: document/page/file/quiz/check/grade routes return `404` for ids that belong to another student (or have no ownership row for the caller), and each student's `Library` only contains their own sources.

Grading bands: **weak** &lt; 70 %, **developing** 70–84.9 %, **strong** ≥ 85 % mastery. Short-answer points are awarded in 0.25 increments; MCQs are 1 point, true/false 1 point, short answers 2 points (or more for multi-idea prompts).

---

## Testing

```bash
# 1) Unit + API + auth suite (stdlib unittest; uses an in-memory FakeBackend, no network)
python -m unittest discover -s tests -t . -v
```

The suite (112 tests) covers PDF/notes parsing, chunk boundaries, retrieval helpers, grounded answers and citation-quote-to-page agreement, out-of-domain refusal, source filtering, page views and highlight rects, quiz schema and hidden answers, instant checks, rubric grading (quarter-point rounding), perfect / blank / weak-topic analytics, the sample attempt, uploads, deletes, demo restore/remove, the default-scope contract, **and** the account layer: `/auth` renders real registration/login forms, registration validation and duplicate-email blocking, no plaintext password or self-elevation, login → `/dashboard` → logout, safe `next` redirects, password recovery/reset (including surfacing Supabase's `over_email_send_rate_limit` as a truthful `429 rate_limit` with no "email sent" claim, keeping other provider failures generic, and the form's in-flight guard + 30-second resend cooldown), CSRF + cross-site blocking, anonymous API `401`s, admin pages/APIs blocked for normal students and unlocked only by the database flag, admin delete (not self), and cross-student isolation across every document/page/file/quiz/check/grade/dashboard route plus mirrored-file and ownership-row checks. Dedicated student-route protection tests verify that every protected `/api/*` endpoint (GET, POST and DELETE, with or without a CSRF token) answers anonymous callers with JSON `401 auth_required`, that public auth/health endpoints stay reachable, that `/?tab=ask|practice|progress|library` deep links redirect anonymous visitors to login with a safe `next` (and signed-in students land back on that tab), that open-redirect variants are rejected, and that the frontend guard/fallback wiring exists (with no endless spinner for a missing overview). The auth tests run against `tests/helpers.py::FakeBackend`, so they never create real Supabase users. `tests/test_deploy_theme.py` adds deployment-readiness checks (`gunicorn` in `requirements.txt`, `.python-version`, `Procfile`/`render.yaml` build + start + health check + env-var names with no embedded secrets, WSGI entry point `app:app`, `PORT`/`0.0.0.0` defaults, `ProxyFix` + HTTPS cookie defaults, `RENDER_EXTERNAL_URL` fallback, `.gitignore` secrecy rules) and theme checks (every template starts in Light Mode with a `#themeToggle` in its header, loads `static/js/theme.js` in `<head>`, no `prefers-color-scheme` fallback on first visit, no duplicate toggle binding in `core.js`, dark tokens present, and signed-in dashboard/admin render the toggle). Browser checks were also run with Playwright on desktop and mobile viewports for Light-default rendering, toggling, persistence after reload and contrast across Dashboard, Practice, Progress, Library, Login, Registration and the other pages.

The old `e2e_walkthrough.py` was written before accounts existed and does not sign in, so it is no longer part of the automated pass. Live browser verification of the account flow (register/login/recovery pages, dashboard, upload + notes, quiz generation/grading, admin page, two-student isolation) was run against a real Supabase project with temporary users that were deleted afterwards (61/61 browser checks passed, 0 page errors). If you want to repeat it, sign in through `/auth` first or adapt `e2e_walkthrough.py` to create a test user and log in before the studio steps.

---

## Rebuilding the demo pack (optional)

The bundled PDFs were generated with Pillow + PyMuPDF so that every page has real text layers, page numbers, formulas and diagrams:

```bash
python scripts/build_demo_pack.py        # rewrites demo_pack/*.pdf + build/ previews
rm -rf data                              # force a clean re-index on next start
```

The sample-attempt fixture is generated from whatever is in the default scope at request time; it follows the demo pack only when the pack is the library's only material.

---

## Honest limits

- Answering and grading are **extractive and deterministic** — deliberately, so that every claim can be tied to a page and everything works offline. They are not a substitute for a generative model on open-ended synthesis; short-answer grading rewards coverage of the reference's key ideas and similarity to the source wording.
- Accounts, profiles, ownership rows, quiz/result records and mirrored source files are stored in Supabase (Auth + PostgreSQL + private Storage). The per-student library cache, index, rendered pages and active quiz files live on the server under `data/users/<user_id>/`; preferences and the theme stay in this browser's `localStorage`. Indexing, answering, quiz generation and grading run locally on the server.
- The database is the source of truth for ownership: deleting a student removes the Auth user (rows cascade via `ON DELETE CASCADE`), mirrored Storage objects and the local library folder. If Supabase Storage is briefly unreachable, uploads still succeed locally (`file_path` stays empty) and the local per-student folder remains authoritative.
- PDF highlight rectangles depend on the PDF having a text layer. Scanned/image-only PDFs will upload but cannot be quoted or highlighted reliably.
- Uploads are accepted one request at a time (up to 8 files, 40 MB total); the index rebuild is synchronous.
- **Email confirmation** uses Supabase Auth with confirmation left ON. Confirmation and reset links are verified by Supabase, then return to `/auth/confirm` with short-lived tokens in the URL fragment; Flask validates the token with Supabase before confirming and never creates a session from it. Confirm/reset links expire according to your Supabase settings — the callback shows a friendly message with a resend/retry path if a link is expired or already used. If `PUBLIC_BASE_URL` (or the host you registered from) is not listed under **Authentication → URL Configuration → Redirect URLs**, Supabase falls back to the Site URL and the email link will point at the wrong place.
- **Email delivery / custom SMTP (recommended for real use):** Supabase's built-in SMTP only allows a couple of emails per hour for the whole project and shares that allowance between signup-confirmation and password-recovery emails. When it is exhausted, `/api/auth/recovery` and `/api/auth/resend-confirmation` now return `429 rate_limit` with a clear "no new email was sent" message and log the reason on the server; they never claim an email went out. To lift the limit without changing app code, open the Supabase Dashboard → **Project Settings → Authentication → SMTP Settings** (older dashboards: **Authentication → SMTP Settings**), enable **Custom SMTP**, and enter your provider's host, port (`587` for STARTTLS or `465` for SSL), username, password, sender email on a verified domain, and sender name (e.g. Resend, Postmark, SendGrid, Mailgun, Amazon SES, or your own mail server). Configure SPF, DKIM and DMARC for that domain, keep **Confirm email** enabled, and check the confirmation and reset links after changing SMTP. Optional extra throttles and email templates live under **Authentication → Rate Limits** and **Authentication → Email Templates**; leave the rate limits in place, since they protect your sending reputation.
- Sessions are signed-cookie based (`FLASK_SECRET_KEY`); set `SESSION_COOKIE_SECURE=true` when serving over HTTPS. For a real deployment, put the app behind HTTPS (Render does this for you), configure Supabase custom SMTP, and keep `.env` off version control.
- **Render free plan / ephemeral disk:** the free instance has an ephemeral filesystem and sleeps when idle. Supabase keeps Auth users, ownership rows, quiz/result rows and mirrored source files, but the local study cache under `data/` (parsed pages, search index, generated quiz JSON) is lost on restart, redeploy or spin-down and is not rebuilt from Supabase automatically yet. For real classes, attach a persistent disk and set `NTE_DATA_DIR` (paid plan) or plan to add Supabase rehydration later. Keep one instance only, since the cache is local to that instance.
- **Security note:** if real Supabase keys were ever committed to `.env.example` or shared, rotate them in the Supabase dashboard (Project Settings → API) and update `.env`. `.env` is git-ignored; `.env.example` contains placeholders only.
