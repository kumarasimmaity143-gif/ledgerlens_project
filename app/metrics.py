"""
Prometheus instrumentation: moderation latency, extraction latency,
per-document cost, and auto-approval rate — scraped at /metrics.
"""
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

moderation_latency_seconds = Histogram(
    "moderation_latency_seconds", "Time spent in the moderation gate"
)
extraction_latency_seconds = Histogram(
    "extraction_latency_seconds", "Time spent in GPT-4o vision extraction"
)
token_cost_usd_total = Counter(
    "token_cost_usd_total", "Cumulative USD cost of vision extraction calls"
)
documents_ingested_total = Counter(
    "documents_ingested_total", "Total documents ingested", ["status"]
)


def metrics_response():
    return generate_latest(), CONTENT_TYPE_LATEST
