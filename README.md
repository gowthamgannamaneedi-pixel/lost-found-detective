# Lost & Found Detective

**Live demo: https://lostfounddetective.vercel.app**

An AI-powered lost-and-found platform. People report lost or found items with a
description, place, time and an optional photo. A small team of agents then
**matches** lost and found reports, **verifies ownership** with questions only
the real owner can answer, **notifies** both sides, and closes the case with a
**pickup-code handover**.

Built with **Gemini** (multimodal analysis, re-ranking, question generation and
answer grading), **Firestore** (storage) and **Cloud Run** (hosting).

## How it meets each judging parameter

| Parameter | Where to look |
|---|---|
| **Problem alignment** | Every part of the brief is an agent: images + text + time + place matching (`app/matching.py`, Gemini re-rank), ownership questions (`VerificationAgent`), notifications (`NotificationAgent`), recovery (`RecoveryAgent`, pickup-code handover). Each case page shows an **agent activity timeline** of what each agent did. |
| **Google services** | Gemini 2.5 Flash for photo understanding, photo autofill, re-ranking, question writing and answer grading (`app/ai.py`); Firestore storage with server-side COUNT aggregations (`app/storage.py`); Cloud Run-ready Dockerfile. |
| **Security** | Hashed manage tokens and pickup codes (constant-time compare), per-case and per-handover **brute-force lockouts**, request size cap before reading the body, image byte sniffing, strict CSP and headers, per-IP rate limit, prompt-injection guard, secret-leak check on generated questions, contacts shared only after verification. CI runs Ruff's bandit (`S`) rules, `pip-audit` and `npm audit` on every push; Dependabot opens weekly update PRs; see `SECURITY.md`. |
| **Efficiency** | Cheap deterministic scoring first; Gemini only re-ranks the top 5. Gemini calls have a timeout and heuristic fallback. Stats are cached for 5 s and cleared on writes; Firestore counts are server-side. Gzip responses, year-long immutable caching for versioned assets, no front-end framework (no build, ~30 KB JS). Polling pauses in background tabs. |
| **Testing** | 84 pytest tests: agent and workflow unit tests, scoring signals, full API flows, security (lockouts, size limits, headers), AI parsing with a fake Gemini client, and automated accessibility checks. 24 front-end unit tests (`node --test`, no extra dependencies) for the API client, saved cases and flow rules. 93% back-end coverage, enforced (`--cov-fail-under=85`) on every push by GitHub Actions (`.github/workflows/ci.yml`). |
| **Accessibility** | Landmarks, skip link, labelled fields, ARIA tabs with arrow keys, `aria-live` updates, error summary that links to each invalid field, `aria-busy` on long actions, 44 px targets, WCAG AA contrast in both themes, reduced motion. `tests/test_accessibility.py` checks labels, ARIA references, the tab pattern, zoom and colour contrast on every push. |
| **Code quality** | One class per agent, a thin `Workflow` coordinator, routes split by resource, typed response models, one error class per failure, all user-facing text in `app/messages.py`, no magic numbers. `Repository` and `AIProvider` protocols make storage and AI swappable. The front end is split into ES modules with JSDoc, with pure flow rules in `static/js/rules.js`. CI enforces `mypy --strict`, `ruff` (docstrings, complexity ≤ 8, bandit security rules) and formatting for Python, and ESLint (complexity ≤ 8, no `innerHTML`) plus TypeScript checking of the JSDoc types (`tsc --checkJs`) for JavaScript. |

## The agentic workflow

```
report ──► IntakeAgent ──► MatchingAgent ──► NotificationAgent (used by every agent)
            (Gemini:        (1. deterministic      (in-app inbox for
             photo + text    score: category,       both sides)
             → attributes)   time, distance, words
                             2. Gemini re-ranks
                                the top 5)
                                   │
owner clicks "This is mine" ──► VerificationAgent
                                 (Gemini writes questions from the finder's
                                  secret detail, never revealing it; grades
                                  the answers; 3 attempts max)
                                   │ verified
                                   ▼
                         contacts exchanged + one-time pickup code
                                   │ finder enters code
                                   ▼
                         both items marked recovered, rival claims closed
```

| Agent | File | Job |
|---|---|---|
| IntakeAgent | `app/agents.py` | Stores the report with attributes extracted from text and photo |
| MatchingAgent | `app/agents.py`, `app/matching.py` | Cheap scoring of every open item, then Gemini re-ranks the top candidates |
| VerificationAgent | `app/agents.py`, `app/ai.py` | Ownership quiz built from the finder's hidden details, graded with limited attempts |
| RecoveryAgent | `app/agents.py` | Checks the pickup code, closes both reports and any rival claims |
| NotificationAgent | `app/agents.py`, `app/messages.py` | Messages each side through its private case inbox, credited to the acting agent |

### Code layout

```
app/
  main.py         application factory: middleware, routes, static files
  routes/         HTTP endpoints by resource: meta, items, cases
  schemas.py      typed API responses (also the OpenAPI docs at /docs)
  workflow.py     Workflow coordinator, AccessGuard (tokens + lockouts), CountsCache
  agents.py       the five agents
  matching.py     deterministic scoring signals
  ai.py           AIProvider protocol, GeminiAI and HeuristicAI fallback
  models.py       domain models and validation
  storage.py      Repository protocol, in-memory and Firestore stores
  security.py     hashing, rate limiting, lockouts, security headers
  errors.py       domain errors with their HTTP status
  messages.py     every notification text
  config.py       settings from environment variables
static/
  index.html      single page, no framework and no build step
  styles.css      theme (dark and light), layout, motion (respects reduced motion)
  js/main.js      entry point: wires the modules together
  js/report.js    report form, photo preview, Gemini photo autofill
  js/case-view.js private case: matches, verification, handover, agent timeline
  js/browse.js    search of open reports
  js/board.js     live case board
  js/tabs.js      accessible tabs
  js/api.js       the only module that calls the server
  js/store.js     cases saved on this device
  js/dom.js       safe DOM helpers (text only, never HTML)
  js/rules.js     pure flow rules (who acts next, dates, scores), unit tested
tests/
  test_*.py       pytest: API, agents, workflow, matching, AI, security, accessibility
  js/*.test.js    node --test: API client, saved cases, flow rules
```

If Gemini is not configured, times out or fails, every agent falls back to a
deterministic heuristic, so the app keeps working.

## Security and privacy

- Each report gets a random **manage token**. Only its SHA-256 hash is stored, and
  it's sent in an `X-Manage-Token` header, never in URLs.
- Public views never include contact emails, hidden details or token hashes.
  Contacts are shared only after verification.
- Generated questions are checked for leaked secret words before being shown.
- User text goes to Gemini as quoted data, with instructions to ignore commands in it.
- Image uploads are checked by their bytes (JPEG/PNG/WebP), limited to 5 MB and not stored.
- Wrong manage tokens or pickup codes lock that case or handover for 15 minutes
  after 10 tries; oversized requests are refused before the body is read.
- Strict CSP and security headers, per-IP rate limiting, Pydantic validation,
  non-root container, API key from Secret Manager.

## Accessibility

Semantic landmarks, skip link, labelled fields with hints, ARIA tabs with
keyboard support, `aria-live` status messages, focus moved to errors and results,
44 px touch targets, visible focus ring, dark mode, reduced motion.
These are tested automatically in `tests/test_accessibility.py` (labels, ARIA
references, tab pattern, zoom allowed, WCAG AA contrast in both themes).

## Run locally

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows;  source .venv/bin/activate on macOS/Linux
pip install -r requirements-dev.txt
ruff check . && mypy && pytest --cov
npm ci && npm run check         # front end: ESLint, tsc --checkJs, unit tests
uvicorn app.main:app --reload --port 8080
```

Set `GEMINI_API_KEY` (from Google AI Studio) to turn on Gemini. Other settings are listed in `.env.example`.

## Deploy to Cloud Run

```bash
PROJECT=your-project-id
REGION=asia-south1
gcloud config set project $PROJECT
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com firestore.googleapis.com secretmanager.googleapis.com
gcloud firestore databases create --location=$REGION

printf "YOUR_GEMINI_KEY" | gcloud secrets create gemini-api-key --data-file=-
NUM=$(gcloud projects describe $PROJECT --format='value(projectNumber)')
gcloud secrets add-iam-policy-binding gemini-api-key \
  --member="serviceAccount:${NUM}-compute@developer.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor
gcloud projects add-iam-policy-binding $PROJECT \
  --member="serviceAccount:${NUM}-compute@developer.gserviceaccount.com" \
  --role=roles/datastore.user

gcloud run deploy lost-found-detective --source . --region $REGION \
  --allow-unauthenticated \
  --set-env-vars STORAGE_BACKEND=firestore,GOOGLE_CLOUD_PROJECT=$PROJECT \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest
```

## Free alternative: Render

`render.yaml` deploys the same container on Render's free plan: **New → Blueprint**,
pick this repo, paste `GEMINI_API_KEY`. The free plan sleeps after 15 idle minutes
and keeps data in memory only.

## Front end on Vercel

`vercel.json` serves `static/` from Vercel's CDN and forwards `/api/*` to the
Render back end, so the browser talks to one origin and no CORS is needed.
Import the repo in Vercel with the default settings.

## API

| Method | Path | Auth |
|---|---|---|
| POST | `/api/items` (multipart) | none, returns `manage_token` once |
| GET | `/api/items?kind=&category=&q=` | none (public view) |
| GET | `/api/items/{id}` | none (public view) |
| GET | `/api/cases/{id}` | `X-Manage-Token` |
| POST | `/api/cases/{id}/matches/{mid}/verify` | owner token |
| POST | `/api/cases/{id}/matches/{mid}/answers` | owner token |
| POST | `/api/cases/{id}/matches/{mid}/pickup` | finder token |

Interactive docs: `/docs`.
