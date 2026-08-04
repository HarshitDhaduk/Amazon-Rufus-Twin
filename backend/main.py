from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from models.response import HealthResponse
from routers import analyze, market, profile

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)

logger = logging.getLogger(__name__)

# ── Observability (Sentry) ────────────────────────────────────────────────────
# The DSN is read from the environment (SENTRY_DSN) and Sentry is only
# initialized when one is provided. Hard-coding a DSN in source — as was done
# previously — leaks a project credential into every clone of a public repo and
# lets anyone forge events into the project. PII forwarding is off by default.
if settings.sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        send_default_pii=settings.sentry_send_default_pii,
    )
    logger.info("Sentry initialized (environment=%s)", settings.sentry_environment)
else:
    logger.info("SENTRY_DSN not set — error monitoring disabled")

# Surface any missing required secrets early, with a clear message.
settings.validate_required()

app = FastAPI(
    title="Rufus Twin API",
    description="Amazon Rufus Digital Twin — AEO Diagnostics & Market Sizing",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS ──────────────────────────────────────────────────────────────────────
# Credentials + wildcard origins are mutually exclusive per the CORS spec (and
# rejected by browsers), so only enable credentials when explicit origins are
# configured. This avoids silently broken auth and accidental "*" exposure.
origins = settings.allowed_origins_list
allow_credentials = "*" not in origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=allow_credentials,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Routers
app.include_router(analyze.router)
app.include_router(market.router)
app.include_router(profile.router)


# Health Check
@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health() -> HealthResponse:
    return HealthResponse()


@app.get("/", include_in_schema=False)
async def root():
    return {"message": "Rufus Twin API is running. Visit /docs for the API reference."}