# Deployment Guide (Vercel Production)

ClearSign runs as a unified **Next.js 14 + FastAPI Python Serverless** deployment on **Vercel**. All `/api/*` requests are routed on the same origin to `frontend/api/index.py` via `frontend/vercel.json` and `frontend/next.config.mjs`.

> [!NOTE]
> `render.yaml` and `backend/Dockerfile` remain in the repository only as optional standalone container references and are **not** used by Vercel production.

---

## 1. Vercel Project Configuration

1. Import `raunaknayak12/ClearSign` into [Vercel](https://vercel.com/new).
2. Set **Root Directory** to `frontend`.
3. Keep **Production Branch** set to `main`.
4. Verify the included Vercel deployment files under `frontend/`:
   - `frontend/vercel.json`: configures `"framework": "nextjs"`, `"functions": { "api/index.py": { "maxDuration": 60 } }`, and rewrites `/api/(.*)` to `/api/index.py`.
   - `frontend/requirements.txt`: pins all Python runtime dependencies (`fastapi`, `pydantic`, `pymupdf`, `python-docx`, `groq`, `python-multipart`, `python-dotenv`, `reportlab`, `httpx`, `lxml`) so Vercel's Python builder installs them cleanly.
   - `frontend/api/_backend/app/main.py`: guards `python-dotenv` import safely for serverless environments where `.env` files are absent and variables are injected by Vercel.

---

## 2. Environment Variables

Configure these variables in **Vercel > Settings > Environment Variables** for **Production** (and **Preview** if testing branches):

| Variable | Scope | Type | Value | Notes |
|---|---|---|---|---|
| `GROQ_API_KEY` | Production / Preview | Secret | `gsk_...` | Groq API key; never expose client-side |
| `GROQ_MODEL_LARGE` | Production / Preview | Secret or Config | `openai/gpt-oss-120b` | Model for clause breakdown |
| `GROQ_MODEL_SMALL` | Production / Preview | Secret or Config | `openai/gpt-oss-20b` | Model for classification & Q&A |
| `MAX_FILE_SIZE_MB` | Production / Preview | Secret or Config | `4` | Keeps multipart uploads under Vercel's ~4.5 MB request body limit |
| `NEXT_PUBLIC_MAX_FILE_MB` | Production / Preview | **Config (`Sensitive = OFF`)** | `4` | Build-time client guard matching `MAX_FILE_SIZE_MB` (requires a redeploy after changing) |
| `ALLOWED_ORIGINS` | Production / Preview | Config / Secret | Exact `https://...` origin (no trailing slash) | **Required** in production (`ENVIRONMENT=production` fails closed if unset) |
| `ENVIRONMENT` | Production / Preview | Config | `production` | Enables strict production CORS & hides `/docs` |

> [!IMPORTANT]
> Changing `NEXT_PUBLIC_MAX_FILE_MB` requires triggering a **Redeploy** so Next.js bakes the updated limit into the client bundle.

---

## 3. Keeping Both Backends in Sync

The FastAPI codebase lives in `backend/app/` for local development/testing and is mirrored in `frontend/api/_backend/app/` for Vercel's Python function bundle. Always mirror edits across both directories:

```bash
diff -ruN --exclude=__pycache__ --exclude=*.pyc backend/app frontend/api/_backend/app
```

CI (`.github/workflows/ci.yml`) automatically fails if these two directories diverge.

---

## 4. Verification Before & After Deploy

### Local CI & Build Verification
```bash
# Backend lint & tests (from backend/)
ruff check --config pyproject.toml app tests ../frontend/api
pytest tests/ -v --ignore=tests/test_upload_manual.py --ignore=tests/test_e2e.py --ignore=tests/test_multi_upload.py --ignore=tests/test_web_search.py

# Frontend typecheck, lint & production build (from frontend/ — use a non-OneDrive directory on Windows)
npm ci
npx tsc --noEmit
npm run lint
npm run build
```

### Live Production Smoke Checks
1. **Health Endpoint:**
   ```bash
   curl https://clearsign-gamma.vercel.app/api/health
   # Expected HTTP 200: {"status":"ok","version":"1.0","model":"openai/gpt-oss-120b","model_reachable":true}
   ```
2. **Valid Document Flows:** Upload a standard PDF, a DOCX, and a non-Latin document (e.g., Hindi/Devanagari DOCX) and confirm progressive SSE clause streaming and clean UTF-8 rendering.
3. **Error Handling Flows:**
   - Upload a password-protected PDF → displays `"This PDF is password-protected. Please upload an unlocked PDF or DOCX."`
   - Upload a file over `4 MB` → returns HTTP `413` with `"File too large. Maximum size is 4 MB."`
4. **Runtime Log Audit:** Check Vercel **Logs** (`Status >= 500` / `Error`) to confirm zero `ModuleNotFoundError`, zero unhandled exceptions, Groq `200 OK` responses, and **zero document, clause, or query text** logged.

---

## 5. Rollback Procedure

If a Production deployment exhibits elevated `5xx` errors, startup failures, or `model_reachable: false`:
1. In **Vercel > Deployments**, locate the previous `Ready` Production deployment, open the `...` menu, and select **Instant Rollback**.
2. Revert any incompatible Production environment variable edits and redeploy if needed.
