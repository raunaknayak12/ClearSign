# Security & Privacy Policy

## Privacy Architecture (Zero Persistence)

ClearSign processes uploaded documents strictly in memory for the duration of a single HTTP request:

- **No Storage or Caching:** There is no database, no object store, and no disk caching (`app/cache/` was permanently removed). Document bytes and extracted text are discarded when the request completes.
- **Zero Content in Logs:** Application and runtime logs record only aggregate metadata (such as page counts, text-segment counts, clause counts, character counts, and HTTP status codes). Extracted document text, clause text, user Q&A queries, and secrets are never logged.

---

## Implemented Security Controls

| Area | Control |
|---|---|
| **Upload Validation** | Stream-read byte cap (`MAX_FILE_SIZE_MB`, set to `4 MB` in Vercel Production), strict MIME allowlist + magic-byte checks (`%PDF` / `PK\x03\x04`), safe `application/octet-stream` extension fallback, encrypted-PDF detection, and legacy `.doc` / corrupted-file rejection. |
| **Parser DoS Protection** | Hard limits on PDF page count (`MAX_PDF_PAGES=100`) and uncompressed DOCX archive expansion (`MAX_DOCX_UNCOMPRESSED_MB=50`) to mitigate decompression bombs. |
| **API Input Bounds** | Strict Pydantic v2 `max_length` constraints on `/api/v1/qa` (`question <= 500`, `clause_text <= 20000`, `clause_title <= 300`, `document_type <= 200`) and `/api/v1/report` (`document_type <= 200`, `clauses <= 200` items). |
| **Prompt-Injection Isolation** | Escaped XML/delimiter isolation around untrusted document text, clause text, and user questions with explicit data-only instructions and strict Pydantic JSON schema validation of LLM outputs. |
| **SSRF Protection (Web Search)** | HTTPS-only enforcement, DNS resolution blocking private, loopback, link-local, reserved, and multicast IPs (re-checked across up to `3` redirects), `1 MB` / `64 KB` response caps, and Markdown-only links (no raw HTML injection). |
| **HTTP & CORS Hardening** | Production fails closed if `ALLOWED_ORIGINS` is unset; responses attach `Content-Security-Policy`, `Strict-Transport-Security`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Permissions-Policy`. |
| **Rate Limiting** | Edge-header-aware (`CF-Connecting-IP`, `X-Real-IP`, `X-Forwarded-For`) per-IP limiter (`30 req / 60s`) with bounded TTL/LRU eviction (`10,000` keys max). *(Note: in-memory per worker instance; multi-instance strict global limiting requires an external store such as Upstash/Redis.)* |

---

## Secret Management & Git Hygiene

Never commit secrets or local environment files:
- `backend/.env` (contains `GROQ_API_KEY`)
- `frontend/.env.local`
- Any file containing real API keys or tokens

Only `.env.example` (placeholder values) should be tracked in version control. Set production secrets exclusively in **Vercel > Settings > Environment Variables**:

| Variable | Classification | Where |
|---|---|---|
| `GROQ_API_KEY` | Secret | Vercel Environment Variables (server-side only) |
| `GROQ_MODEL_LARGE` | Secret / Config | Vercel Environment Variables |
| `GROQ_MODEL_SMALL` | Secret / Config | Vercel Environment Variables |
| `MAX_FILE_SIZE_MB` | Secret / Config | Vercel Environment Variables |
| `ALLOWED_ORIGINS` | Config / Secret | Vercel Environment Variables |
| `NEXT_PUBLIC_MAX_FILE_MB` | Public Config (`Sensitive = OFF`) | Vercel Environment Variables (must match `MAX_FILE_SIZE_MB`) |

### Pre-Push Check
```powershell
git status --ignored
git ls-files | Select-String "\.env"
```
If any `.env` file other than `.env.example` appears in `git ls-files`, **do not push**.

### Key Rotation
If an API key or secret is ever committed or exposed, rotate it immediately in [console.groq.com](https://console.groq.com) and update the secret in Vercel before redeploying.
