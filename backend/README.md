# Rufus Twin — Backend

FastAPI service orchestrating the Rufus 6-Stage inference pipeline.

## 🏗 Key Services

### Stage 1: Persona Synthesizer
`services/persona_synthesizer.py`
Synthesizes raw Amazon profile signals (scraped via Apify) into a `PersonaContext`. It determines:
- **Budget Tier**: (Budget, Mid, Premium)
- **Quality Sensitivity**: (High, Low)
- **Key Constraints**: (Price, Quality, Speed, Eco)

### Stage 2: Query Planner
`services/query_planner.py`
A high-speed keyword classifier that determines the `QueryType` (Factual, Comparison, Planning, Agentic). It decides the RAG depth and output emphasis.

### Stage 3: COSMO RAG + UGC Analyzer
- `services/rag_indexer.py`: Semantic retrieval using Voyage AI `voyage-3` embeddings and ChromaDB.
- `services/ugc_analyzer.py`: **The UGC Override rule.** Scans reviews for claims that contradict the listing. If >10% of reviews contradict a marketing claim, it injects a `<UGCContradictions>` block into the prompt.

### Stage 4: Inference Engine
`services/inference.py`
Uses Gemini 2.5 Flash via LangChain to generate the final recommendation. It injects the `PersonaContext` XML and `UGCContradictions` directly into the Human turn for maximum context adherence.

---

## 🛠 Setup

1. **Create a virtualenv and install dependencies**:
   ```bash
   python -m venv .venv
   .venv/Scripts/activate        # Windows
   # source .venv/bin/activate   # macOS / Linux
   pip install -r requirements.txt
   ```

2. **Environment Variables**:
   Copy `.env.example` to `.env` and fill it in.

   Required — the app will not produce useful output without these:
   - `GOOGLE_API_KEY` — Gemini 2.5 Flash (inference + persona synthesis).
   - `VOYAGE_API_KEY` — voyage-3-large embeddings for RAG.
   - `RAINFOREST_API_KEY` — **the only product-data source.** Without it every
     ASIN returns `[Extraction failed …]`, except the bundled demo ASIN
     `B09XS7JWHH`.

   Optional:
   - `AMAZON_DOMAIN` — storefront to query (default `amazon.com`). Must match
     the market your ASINs belong to; use `amazon.in` for INR pricing.
   - `APIFY_API_TOKEN` — public *profile* scraping only, which enables Persona
     Mode. Leave blank to run in Guest Mode.
   - `SENTRY_DSN` — error monitoring. Leave blank to disable. Never commit a
     real DSN; PII forwarding is off by default.

3. **Run Server**:
   ```bash
   uvicorn main:app --reload --port 8000
   ```

## ✅ Tests

Run from `backend/` with the virtualenv active — the suite imports `config`,
`services.*` and `models.*` as top-level modules, which `pytest.ini` arranges
via `pythonpath = .`:

```bash
pytest              # whole suite
pytest -q           # quiet
pytest tests/test_url_guard.py -v
```

No API keys are needed; `tests/conftest.py` injects dummy secrets, and every
test is offline (no network, no LLM calls).

## 📡 API Overview

- `POST /analyze/stream`: The main SSE endpoint. Emits `persona`, `query_plan`, `token`, `report_card`, and `market_estimate` events.
- `POST /profile/extract`: Standalone endpoint to preview persona synthesis from an Amazon profile URL.
