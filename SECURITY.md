# Security policy

## Reporting a vulnerability

Please report security problems privately to the maintainer through their
GitHub profile rather than in a public issue. Include steps to reproduce and the
impact you expect. We aim to reply within three working days.

## How the app protects people

| Risk | Protection | Where |
|---|---|---|
| Someone claims an item that isn't theirs | Gemini writes questions from a secret detail only the owner knows; answers are graded; 3 attempts; contacts shared only after verification | `app/agents.py` (`VerificationAgent`) |
| Guessing manage tokens or pickup codes | Only SHA-256 hashes are stored, compared in constant time; 10 wrong guesses lock the case or handover for 15 minutes | `app/security.py`, `app/workflow.py` |
| Personal data leaks | Public views never include emails, secret details or token hashes; tokens travel in a header, never in URLs | `app/schemas.py`, `static/js/api.js` |
| Prompt injection through report text | User text is sent to Gemini as quoted data with instructions to ignore commands in it; generated questions are checked for leaked secret words | `app/ai.py` |
| Malicious uploads | Images are checked by their bytes (JPEG, PNG, WebP), capped at 5 MB and never stored | `app/security.py`, `app/routes/items.py` |
| Abuse and resource exhaustion | Per-IP rate limit; oversized requests refused before the body is read | `app/security.py` |
| Cross-site scripting | Strict Content-Security-Policy (`script-src 'self'`); the front end only writes text (`textContent`), and ESLint forbids `innerHTML` | `app/security.py`, `eslint.config.js` |
| Vulnerable dependencies | Exact version pins; `pip-audit` and `npm audit` fail CI on every push if a known vulnerability appears | `requirements.txt`, `package-lock.json`, `.github/workflows/ci.yml` |
| Secrets in the repository | The Gemini key comes from the environment (Secret Manager on Cloud Run); `.env` files are git-ignored | `app/config.py`, `.gitignore` |

The container runs as an unprivileged user (`Dockerfile`).
