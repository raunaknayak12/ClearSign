"""ClearSign API — Main Application Entry Point.

STATELESS CONSTRAINT (TRD §8.2):
    ClearSign v1.0 has NO authentication by design — no JWT, OAuth,
    session cookies, or login flows. This is an explicit architectural
    decision, not an omission. All routes are public.

    No file content is persisted anywhere. No database, no Redis,
    no external storage. All data lives in-memory for the duration
    of a single request lifecycle and is discarded immediately after.

    The only access-control mechanisms are:
    1. CORS origin restriction (production: clearsign.vercel.app only)
    2. IP-based rate limiting
"""

import os
import time
from collections import OrderedDict

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from .routers import analyse, qa
from .services.groq_client import MODEL_LARGE, check_model_reachable

# Load environment variables from .env file
load_dotenv()

# ---------------------------------------------------------------------------
# App Initialisation
# ---------------------------------------------------------------------------

app = FastAPI(
    title="ClearSign API",
    description="AI-powered document analysis — clause breakdown and Q&A",
    version="1.0.0",
    docs_url="/docs" if os.getenv("ENVIRONMENT", "development") == "development" else None,
    redoc_url=None,
)

# ---------------------------------------------------------------------------
# CORS Configuration (Phase 3.2 — TRD §8.3)
# ---------------------------------------------------------------------------

allowed_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in allowed_origins],
    allow_credentials=False,
    allow_methods=["POST", "GET"],
    allow_headers=["Content-Type"],
)

# ---------------------------------------------------------------------------
# Rate Limiting (Phase 3.3 — TRD §8.3)
# In-memory IP request counter. No Redis required.
# Returns 429 when limit exceeded.
# ---------------------------------------------------------------------------

RATE_LIMIT_REQUESTS = 30  # max requests per window
RATE_LIMIT_WINDOW_SECONDS = 60  # window duration
MAX_RATE_LIMIT_KEYS = 10_000  # bounded LRU cap to prevent memory growth

# {ip: [timestamp, ...]}
_rate_limit_store: OrderedDict[str, list[float]] = OrderedDict()


def _get_client_ip(request: Request) -> str:
    """Extract client IP, preferring edge-proxy headers over socket host."""
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    if cf_ip:
        return cf_ip
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    forwarded_for = request.headers.get("x-forwarded-for", "").strip()
    if forwarded_for:
        parts = [p.strip() for p in forwarded_for.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.client.host if request.client else "unknown"


def _evict_rate_limit_store(window_start: float) -> None:
    """Prune expired IP buckets and enforce MAX_RATE_LIMIT_KEYS via LRU."""
    expired = [
        ip
        for ip, timestamps in _rate_limit_store.items()
        if not any(t > window_start for t in timestamps)
    ]
    for ip in expired:
        _rate_limit_store.pop(ip, None)

    while len(_rate_limit_store) > MAX_RATE_LIMIT_KEYS:
        _rate_limit_store.popitem(last=False)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    """In-memory TTL/LRU rate limiter per client IP.

    Note: A shared store (e.g., Upstash/Redis) is required for
    multi-instance consistency across serverless workers.
    """
    if request.url.path in ("/health", "/api/health"):
        return await call_next(request)

    client_ip = _get_client_ip(request)
    now = time.time()
    window_start = now - RATE_LIMIT_WINDOW_SECONDS

    timestamps = [
        t for t in _rate_limit_store.get(client_ip, []) if t > window_start
    ]
    if timestamps:
        _rate_limit_store[client_ip] = timestamps
        _rate_limit_store.move_to_end(client_ip)
    else:
        _rate_limit_store.pop(client_ip, None)

    if len(timestamps) >= RATE_LIMIT_REQUESTS:
        return Response(
            content='{"detail": "Too many requests. Please try again shortly."}',
            status_code=429,
            media_type="application/json",
        )

    timestamps.append(now)
    _rate_limit_store[client_ip] = timestamps
    _rate_limit_store.move_to_end(client_ip)

    if len(_rate_limit_store) > MAX_RATE_LIMIT_KEYS:
        _evict_rate_limit_store(window_start)

    return await call_next(request)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

app.include_router(analyse.router, prefix="/api/v1", tags=["Analysis"])
app.include_router(qa.router, prefix="/api/v1", tags=["Q&A"])


@app.get("/health", tags=["Infrastructure"])
@app.get("/api/health", tags=["Infrastructure"])
async def health_check():
    """Health check endpoint for infrastructure monitoring.

    Phase 3.4 — All routes are public. No auth header required.
    Returns 200 OK with status, version, and model reachability.
    """
    model_reachable = await check_model_reachable()
    return {
        "status": "ok",
        "version": "1.0",
        "model": MODEL_LARGE,
        "model_reachable": model_reachable,
    }
