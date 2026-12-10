# Lost & Found Detective

**Live demo: https://lostfounddetective.vercel.app**

An AI-powered lost-and-found platform. People report lost or found items with a
description, place, time and an optional photo. A small team of agents then
**matches** lost and found reports, **verifies ownership** with questions only
the real owner can answer, **notifies** both sides, and closes the case with a
**pickup-code handover**.

Built with **Gemini** (multimodal analysis, re-ranking, question generation and
answer grading), **Firestore** (storage) and **Cloud Run** (hosting).

## The agentic workflow

```
report ──► IntakeAgent ──► MatchingAgent ──► NotificationAgent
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
| IntakeAgent | `app/agents.py` | Validates the report and extracts attributes from text and photo |
| MatchingAgent | `app/agents.py`, `app/matching.py` | Cheap scoring of every open item, then Gemini re-ranks the top candidates |
| VerificationAgent | `app/agents.py`, `app/ai.py` | Ownership quiz built from the finder's hidden details |
| NotificationAgent | `app/agents.py` | Messages each side through its private case inbox |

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
- Strict CSP and security headers, per-IP rate limiting, Pydantic validation,
  non-root container, API key from Secret Manager.

## Accessibility

Semantic landmarks, skip link, labelled fields with hints, ARIA tabs with
keyboard support, `aria-live` status messages, focus moved to errors and results,
44 px touch targets, visible focus ring, dark mode, reduced motion.

## Run locally

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows;  source .venv/bin/activate on macOS/Linux
pip install -r requirements-dev.txt
pytest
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
