"""
Central configuration for LedgerLens.
All tunable thresholds and settings live here so they're easy to grade / demo.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# --- OpenAI ---
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
VISION_MODEL = os.getenv("VISION_MODEL", "gpt-4o-mini")  # cheaper; swap to gpt-4o for higher accuracy
MODERATION_MODEL = "omni-moderation-latest"

# --- Confidence routing ---
REVIEW_THRESHOLD = float(os.getenv("REVIEW_THRESHOLD", "0.75"))

# --- Moderation thresholds (0-1 category score) ---
MODERATION_BLOCK_THRESHOLD = float(os.getenv("MODERATION_BLOCK_THRESHOLD", "0.5"))

# --- Storage ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
DB_PATH = os.path.join(BASE_DIR, "ledgerlens.db")
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DB_PATH}")

os.makedirs(UPLOADS_DIR, exist_ok=True)

# --- Cost tracking (approx, USD per 1K tokens) — update to match live pricing ---
MODEL_COST_PER_1K_INPUT = float(os.getenv("MODEL_COST_PER_1K_INPUT", "0.00015"))
MODEL_COST_PER_1K_OUTPUT = float(os.getenv("MODEL_COST_PER_1K_OUTPUT", "0.0006"))

# --- PII redaction patterns ---
PII_PATTERNS = {
    "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
    "email": r"\b[\w.\-]+@[\w\-]+\.[a-zA-Z]{2,}\b",
    # Phone: requires a 3-3-4 (US-style) or +country-prefixed grouping so it
    # doesn't false-positive on ISO dates (YYYY-MM-DD) or invoice totals.
    "phone": r"\+\d{1,3}[-.\s]?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b|\b\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b",
}
