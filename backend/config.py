from __future__ import annotations

import logging

from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    # ── Data extraction APIs ──────────────────────────────────────────────
    # Rainforest is the only product-data source (see services/extractor.py).
    rainforest_api_key: str = ""
    amazon_domain: str = "amazon.com"
    # Apify is used only for public-profile scraping, not product data.
    apify_api_token: str = ""

    # ── AI Inference - Google Gemini (Free Tier) ──────────────────────────
    # Get free key at: https://aistudio.google.com/
    # Optional at import time so the app (and the test suite / CI) can boot
    # without secrets; presence is validated at startup via validate_required().
    google_api_key: str = ""

    # ── Embeddings — Voyage AI (Anthropic's embedding platform) ────────────
    # Get free key at: https://www.voyageai.com/  (50M tokens/month free tier)
    voyage_api_key: str = ""

    # ── Deployment ────────────────────────────────────────────────────────
    allowed_origins: str = "http://localhost:3000"

    # ── Observability (Sentry) ────────────────────────────────────────────
    # DSN is read from the environment, never hard-coded. Leave blank to
    # disable Sentry entirely. PII forwarding is OFF by default.
    sentry_dsn: str = ""
    sentry_environment: str = "development"
    sentry_traces_sample_rate: float = 0.0
    sentry_send_default_pii: bool = False

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        # Ignore unrecognized keys rather than refusing to boot. Deployment
        # platforms inject their own variables (Cloud Run sets PORT, K_SERVICE,
        # …) and operators keep retired keys in local .env files; neither
        # should be able to crash the app at import time.
        "extra": "ignore",
    }

    @property
    def allowed_origins_list(self) -> list[str]:
        """Parse the comma-separated CORS origins into a clean list."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def missing_required_keys(self) -> list[str]:
        """Return the names of required secrets that are not configured."""
        missing = []
        if not self.google_api_key:
            missing.append("GOOGLE_API_KEY")
        if not self.voyage_api_key:
            missing.append("VOYAGE_API_KEY")
        return missing

    def validate_required(self) -> None:
        """Log a clear warning when required secrets are missing.

        We warn (instead of raising) so that infrastructure probes such as
        the /health endpoint keep working even before secrets are wired up.
        Endpoints that actually need the keys fail with a clear error.
        """
        missing = self.missing_required_keys()
        if missing:
            logger.warning(
                "Missing required environment variables: %s. "
                "AI inference and embedding endpoints will not work until these are set.",
                ", ".join(missing),
            )


settings = Settings()
