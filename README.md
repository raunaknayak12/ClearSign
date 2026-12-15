# ClearSign — Understand Before You Sign

ClearSign is an AI-powered legal document analysis web application built for worldwide users. Upload a PDF or DOCX contract and ClearSign extracts the text in-memory, detects the document type, segments clauses deterministically, streams plain-language breakdowns in real time, flags non-standard or high-risk terms, answers follow-up questions per clause, and exports a clean PDF summary.

**Live Application:** [https://clearsign-gamma.vercel.app/](https://clearsign-gamma.vercel.app/)

---

## Key Capabilities

- **Zero-Persistence Privacy** — Uploaded files are processed strictly in-memory for the duration of a single request and immediately discarded. There is no user database, no document storage, no disk cache, and no document, clause, or query text written to runtime logs.
- **Multilingual UTF-8 Support** — Extracts and renders English as well as non-Latin scripts cleanly without mojibake (verified with Hindi/Devanagari alongside Latin scripts).
- **Deterministic Clause Segmentation** — Structural clause segmentation guarantees identical clause counts across repeated runs on the same document, paired with LLM breakdown and automatic reconciliation.
- **Real-Time Progressive Streaming (SSE)** — Streams document classification, progress updates, and clause cards progressively over Server-Sent Events (`text/event-stream`) with CRLF normalization and structured error codes (`unsupported_file`, `encrypted_pdf`, `file_too_large`, `ai_unavailable`, `timeout`, `rate_limited`).
- **Document Classification & Clause-Level Q&A** — Automatically detects contract type (e.g., NDA, Employment, Service, Rental/Lease, Vendor Agreement) and lets users ask targeted questions on individual clauses with optional web-grounded legal definitions.
- **On-the-Fly PDF Reports** — Generates downloadable, structured summary reports in-memory using ReportLab (`POST /api/v1/report`).

---

## Security & Production Hardening

ClearSign is engineered with defense-in-depth protections across the upload, AI, network, and browser layers:

- **Upload & Resource Guards:**
  - Stream-read upload enforcement with a hard byte cap (`MAX_FILE_SIZE_MB` / `NEXT_PUBLIC_MAX_FILE_MB`; configured at **`4 MB`** on Vercel Production to stay safely under Vercel's ~4.5 MB request body limit, defaulting to `10 MB` for self-hosted deployments).
  - Strict MIME allowlist plus magic-byte verification (`%PDF` and `PK\x03\x04`), including `application/octet-stream` / empty-MIME fallback by validated file extension for mobile and desktop browsers.
  - Password-protected PDF detection, legacy `.doc` / corrupted-file rejection, `100`-page PDF cap (`MAX_PDF_PAGES`), and `50 MB` DOCX uncompressed decompression-bomb protection (`MAX_DOCX_UNCOMPRESSED_MB`).
- **Prompt-Injection Isolation & Bounded Payloads:**
  - Untrusted document text, clause text, and user questions are isolated inside escaped data-only delimiters before reaching the LLM.
  - LLM responses for classification, clause breakdown reconciliation, and Q&A are validated against strict Pydantic v2 schemas.
  - Strict payload size bounds on `/api/v1/qa` (`question` <= 500 chars, `clause_text` <= 20,000 chars, `clause_title` <= 300 chars, `document_type` <= 200 chars) and `/api/v1/report` (`clauses` <= 200 items).
- **SSRF-Safe Web Search:**
  - Q&A web grounding enforces HTTPS-only URLs, resolves DNS and blocks private, loopback, link-local, reserved, and multicast IPs across up to 3 redirects, caps response sizes, and outputs Markdown links rather than raw HTML.
- **Transport, CORS, Headers & Rate Limiting:**
  - Production startup fails closed if `ALLOWED_ORIGINS` is missing; browser responses include `Content-Security-Policy`, `Strict-Transport-Security`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Permissions-Policy`.
  - Edge-aware IP rate limiting (`30 requests / 60s / IP`) using bounded TTL/LRU eviction (`10,000` keys max) to prevent unbounded memory growth.

---

## Tech Stack

| Layer | Technology | Details |
|---|---|---|
| Frontend | Next.js `14.2.35` (App Router, TypeScript) | React 18, Tailwind CSS, `react-dropzone`, custom SSE hook (`useSSE.ts`) |
| Backend API | FastAPI (Python 3.12+) | Async pipeline, PyMuPDF (`fitz`), `python-docx`, ReportLab, `httpx`, `lxml` |
| AI Inference | Groq Cloud API | `openai/gpt-oss-120b` (clause breakdown) & `openai/gpt-oss-20b` (classification & Q&A) with exponential-backoff retry & legacy-model fallback |
| Production Hosting | Vercel (All-in-One) | Next.js frontend + Python serverless function (`frontend/api/index.py`, `maxDuration: 60`) via `frontend/vercel.json` |
| CI/CD | GitHub Actions (`.github/workflows/ci.yml`) | Enforces `backend/app` ↔ `frontend/api/_backend/app` parity, `pytest` suite, ESLint, and Next.js production build |

---

## API Endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health`, `/api/health` | Infrastructure health check verifying active large model and live Groq API reachability (`model_reachable`) |
| `POST` | `/api/v1/analyse` | Validates uploaded PDF/DOCX in-memory and streams progressive SSE analysis events |
| `POST` | `/api/v1/qa` | Streams clause-grounded Q&A answers with optional SSRF-safe web search context |
| `POST` | `/api/v1/report` | Generates and returns an in-memory PDF summary (`application/pdf`) |

---

## Getting Started (Local Development)

### Prerequisites
- **Node.js 22+** (matches CI)
- **Python 3.12+**
- A **Groq API key** from [console.groq.com](https://console.groq.com)

### Setup

```bash
# 1. Clone the repository
git clone https://github.com/raunaknayak12/ClearSign.git
cd ClearSign

# 2. Backend (Terminal 1)
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp ../.env.example .env          # Set GROQ_API_KEY and local settings
uvicorn app.main:app --reload --port 8000

# 3. Frontend (Terminal 2)
cd frontend
npm ci
cp ../.env.example .env.local    # Ensure NEXT_PUBLIC_API_URL="" (Next dev rewrites /api/* to :8000)
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) locally, or visit the live hosted app at [https://clearsign-gamma.vercel.app/](https://clearsign-gamma.vercel.app/).

> [!TIP]
> On Windows, if your workspace lives inside a OneDrive-synced folder, run `next build` from a clean non-OneDrive directory to avoid file-locking issues on `.next/`.

---

## Architecture & Repository Layout

```text
ClearSign/
├── frontend/
│   ├── app/
│   │   ├── page.tsx                       # Landing & upload entry
│   │   ├── analyse/page.tsx               # Streaming clause breakdown & Q&A view
│   │   └── layout.tsx                     # Root layout & fonts
│   ├── api/
│   │   ├── index.py                       # Vercel Python ASGI entrypoint
│   │   └── _backend/app/                  # Mirrored FastAPI app for Vercel deployment
│   ├── components/
│   │   ├── upload/DropZone.tsx            # File dropzone & client-side validation
│   │   ├── results/                       # ClauseCard, ClauseList, QAPanel, ResultsHeader
│   │   └── shared/Disclaimer.tsx          # Non-legal-advice notice
│   ├── hooks/
│   │   ├── useFileUpload.ts               # Upload state & navigation handoff
│   │   └── useSSE.ts                      # Resilient SSE parser & error handling
│   ├── lib/                               # api.ts, constants.ts, fileStore.ts, utils.ts
│   ├── next.config.mjs                    # /api/* rewrites & security headers
│   ├── requirements.txt                   # Pinned Python dependencies for Vercel
│   └── vercel.json                        # Vercel Next.js + Python function (maxDuration: 60)
├── backend/
│   ├── app/
│   │   ├── main.py                        # FastAPI app, fail-closed CORS, headers, rate limiter
│   │   ├── middleware/file_validation.py  # Stream byte cap, MIME + magic-byte checks
│   │   ├── models/                        # Pydantic v2 request/response schemas & enums
│   │   ├── prompts/                       # Escaped delimiter-isolated prompts
│   │   ├── routers/                       # /analyse, /qa, /report
│   │   └── services/                      # extractor, classifier, clause_segmenter,
│   │                                      # clause_reconciler, groq_client, pdf_generator, web_search
│   ├── tests/                             # Pytest suite (unit, security, resilience, sync)
│   ├── Dockerfile                         # Optional standalone container image
│   └── requirements.txt                   # Pinned backend & test dependencies
├── .github/workflows/ci.yml               # CI: backend parity diff, pytest, lint, Next build
├── DEPLOYMENT.md                          # Vercel production deployment & verification runbook
└── SECURITY.md                            # Privacy architecture, security controls & secret hygiene
```

Any change under `backend/app/` must be mirrored in `frontend/api/_backend/app/`; CI enforces this automatically with `diff -ruN`.

---

## Documentation & Operations
- **Deployment Runbook:** [DEPLOYMENT.md](DEPLOYMENT.md)
- **Security & Privacy Controls:** [SECURITY.md](SECURITY.md)
- **Frontend Guide:** [frontend/README.md](frontend/README.md)

## Authors & Contact
- **Author:** Raunak Nayak ([GitHub](https://github.com/raunaknayak12) · [LinkedIn](https://linkedin.com/in/raunak-nayak-5b937732a))
- **Live Application:** [https://clearsign-gamma.vercel.app/](https://clearsign-gamma.vercel.app/)

## Disclaimer
ClearSign is an AI assistant built to aid document comprehension. It does not constitute legal advice and does not replace a qualified legal professional.
