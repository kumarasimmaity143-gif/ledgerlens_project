# LedgerLens — Document Intelligence

Drop in a photo of any receipt or invoice; get schema-validated structured data,
per-field confidence scores, and a review queue for anything the model isn't sure
about. No custom parser per vendor.

## Architecture

```
Streamlit UI ──▶ FastAPI /ingest ──▶ Moderation gate (OpenAI Moderation API)
                                          │ (blocks unsafe images before any
                                          │  extraction call is made)
                                          ▼
                                  GPT-4o-mini vision extraction
                                  (Pydantic response_format = InvoiceSchema)
                                          ▼
                                  Confidence router
                                  (any field < 0.75 ⇒ pending_review)
                                          ▼
                          ┌───────────────┴───────────────┐
                          ▼                                ▼
                 auto_approved                     pending_review
                 (stored as-is)              (surfaced in Streamlit reviewer
                                               tab; human corrects & approves)
                          │                                │
                          └───────────────┬────────────────┘
                                          ▼
                     PIL watermark (doc_id + timestamp) → uploads/
                     SQLite record (documents table)
                     PII-redacted log line
                     Prometheus counters/histograms → /metrics
```

**Why this design:** raw vision-LLM output is fragile — amounts come back as
strings, dates are ambiguous, and the model can hallucinate a line item rather
than admit uncertainty. The fix isn't a better prompt, it's structural:
1. **Pydantic schema contract** (`InvoiceSchema`) — the API layer rejects
   malformed shapes before they ever reach the database.
2. **Per-field confidence** — every field carries the model's own uncertainty,
   and low-confidence fields are routed to a human instead of silently trusted.
3. **Moderation before extraction** — unsafe uploads never reach the paid vision
   call at all.

## Project structure

```
ledgerlens/
├── app/
│   ├── main.py                # FastAPI app: /ingest /review /approve /metrics
│   ├── config.py               # thresholds, model names, PII regex patterns
│   ├── schemas.py               # Pydantic contracts (InvoiceSchema, LineItem, ...)
│   ├── database.py              # SQLAlchemy models + session
│   ├── moderation.py            # OpenAI Moderation gate
│   ├── vision_extraction.py     # GPT-4o vision call, schema-enforced
│   ├── confidence_router.py     # routes low-confidence fields to review
│   ├── watermark.py              # PIL provenance stamping
│   ├── pii_redaction.py         # regex PII scrubbing for logs
│   └── metrics.py                # Prometheus counters/histograms
├── tests/
│   └── test_schema_contracts.py # pytest suite run in CI
├── streamlit_app.py              # Upload + reviewer UI
├── Dockerfile
├── docker-compose.yml             # local API + Streamlit stack
├── .github/workflows/ci-cd.yml    # pytest → Docker build → Cloud Run deploy
├── requirements.txt
├── .env.example
└── README.md
```

## Setup — run it locally (no Docker)

```bash
git clone <your-repo-url>
cd ledgerlens
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env and paste your OpenAI API key

# Terminal 1 — API
uvicorn app.main:app --reload --port 8000

# Terminal 2 — UI
streamlit run streamlit_app.py
```

Open http://localhost:8501, upload a receipt/invoice image, and watch it flow
through moderation → extraction → routing.

## Setup — run it with Docker Compose

```bash
cp .env.example .env   # fill in OPENAI_API_KEY
docker compose up --build
```

- API: http://localhost:8000/docs (interactive Swagger UI)
- Streamlit UI: http://localhost:8501
- Metrics: http://localhost:8000/metrics

## Running tests

```bash
pytest tests/ -v
```

11 tests cover: schema round-tripping, confidence-bound validation, the
confidence-router's auto-approve/flag logic, and PII redaction. No live
OpenAI calls are made in the test suite — moderation and extraction results
are exercised as pure Pydantic/logic tests so CI never needs a paid key.

## Deploying to Cloud Run

1. Push this repo to GitHub.
2. Add these repo secrets (Settings → Secrets → Actions):
   - `GCP_SA_KEY` — a service-account JSON key with Cloud Run Admin + Storage Admin
   - `GCP_PROJECT_ID`
   - `GCP_REGION` (e.g. `us-central1`)
   - `OPENAI_API_KEY`
3. Push to `main` — `.github/workflows/ci-cd.yml` runs pytest, then builds and
   deploys the Docker image to Cloud Run automatically.
4. **Note on storage**: Cloud Run's local filesystem is ephemeral. For a real
   deployed demo, either (a) accept that uploads/SQLite reset on each
   container restart (fine for a class demo), or (b) swap `DATABASE_URL` to a
   Cloud SQL Postgres instance and write images to a GCS bucket instead of
   local `uploads/`.

If you don't want to wire up GCP secrets, the CI job still runs pytest on
every push — that alone satisfies "GitHub Actions CI runs pytest before every
Docker build." Deploy manually instead:

```bash
docker build -t ledgerlens .
docker tag ledgerlens gcr.io/<PROJECT_ID>/ledgerlens
docker push gcr.io/<PROJECT_ID>/ledgerlens
gcloud run deploy ledgerlens \
  --image gcr.io/<PROJECT_ID>/ledgerlens \
  --platform managed --region <REGION> \
  --allow-unauthenticated \
  --set-env-vars OPENAI_API_KEY=<your-key>
```

## Build note (what's core vs. stretch, known limitations)

**Shipped (core outcomes):**
- ✅ Streamlit upload UI with OpenAI Moderation gate before any LLM call
- ✅ GPT-4o-mini vision extraction enforced against `InvoiceSchema` via
  `response_format`
- ✅ Per-field confidence scores; anything below 0.75 → `pending_review`
- ✅ Reviewer UI (`st.data_editor`) to correct/approve flagged fields
- ✅ PIL visible watermark (doc ID + timestamp) on every stored image
- ✅ FastAPI `/ingest`, `/review`, `/approve` with Pydantic validation
  throughout
- ✅ Dockerized; GitHub Actions runs pytest before build
- ✅ Prometheus metrics (`moderation_latency_seconds`,
  `extraction_latency_seconds`, `token_cost_usd_total`,
  `documents_ingested_total`) at `/metrics`
- ✅ Regex PII redaction (SSN/email/phone) applied before any log line

**Key decisions:**
- Used `gpt-4o-mini` by default instead of full `gpt-4o` to keep per-document
  cost near-zero for a class demo; swap via `VISION_MODEL` env var if
  extraction accuracy needs improving on messy handwriting.
- SQLite for storage — sufficient for a single-instance demo; documented the
  Cloud Run ephemeral-disk caveat and the Postgres upgrade path above rather
  than over-engineering it for a capstone.
- Confidence thresholding is a single global constant (`REVIEW_THRESHOLD`)
  rather than per-field thresholds — simpler to reason about and to grade;
  easy to extend to a per-field config dict later.

**Known limitations / not implemented (stretch):**
- No vector-DB semantic search over archived invoices (stretch goal in the brief)
- No LangGraph-based review workflow with `interrupt()` nodes — the review
  queue is a simple polling endpoint, which is sufficient for the core
  outcome
- No voice-summary (Whisper → TTS) feature
- Grafana dashboard config isn't included as a provisioned JSON — `/metrics`
  is live and Prometheus-scrapeable; wiring an actual Grafana instance is a
  30-minute add-on if required for the demo video (point Prometheus's
  `scrape_configs` at `/metrics` and import a generic "HTTP service" panel
  set)
