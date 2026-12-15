# ClearSign Frontend

Next.js `14.2.35` (App Router, TypeScript, Tailwind CSS) UI and Vercel serverless API wrapper for **ClearSign**.

## Key Directories & Files

- `app/page.tsx` — Document upload landing page
- `app/analyse/page.tsx` — Progressive SSE clause breakdown, risk badges, clause-level Q&A drawer, and PDF export
- `components/upload/DropZone.tsx` — Drag-and-drop & file picker UI
- `components/results/` — `ClauseCard.tsx`, `ClauseList.tsx`, `QAPanel.tsx`, `ResultsHeader.tsx`
- `hooks/useSSE.ts` & `hooks/useFileUpload.ts` — Streaming SSE parser (with CRLF normalization & structured error handling) and upload lifecycle
- `lib/constants.ts` & `lib/api.ts` — Client-side upload limit (`NEXT_PUBLIC_MAX_FILE_MB`) and API client helpers (`/api/v1/analyse`, `/api/v1/qa`, `/api/v1/report`)
- `next.config.mjs` — Proxies `/api/*` to `http://localhost:8000/api/*` in development and `/api/index.py` in production, and attaches browser security headers (`CSP`, `HSTS`, `X-Frame-Options`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`)
- `api/index.py` & `api/_backend/` — Vercel Python ASGI entrypoint and synced copy of `backend/app`
- `requirements.txt` & `vercel.json` — Pinned Python serverless dependencies and `maxDuration: 60` function configuration

## Environment Variables

Copy `../.env.example` to `.env.local` for local development:
- `NEXT_PUBLIC_API_URL` — Leave empty (`""`) so relative `/api/*` requests use Next.js rewrites
- `NEXT_PUBLIC_MAX_FILE_MB` — Client-side file size limit displayed in the UI (`4` in Vercel Production, `10` default locally; keep `Sensitive = OFF` in Vercel)

## Commands

```bash
npm ci
npm run dev          # Local dev server on http://localhost:3000
npx tsc --noEmit     # TypeScript type check
npm run lint         # ESLint check
npm run build        # Production Next.js build
```

> [!TIP]
> On Windows, if the repository is inside a OneDrive-synced directory, copy the project to a local non-OneDrive folder (such as `%TEMP%`) before running `npm run build` so OneDrive sync locks do not interfere with `.next/` output.
