"""
PII redaction: scrubs SSNs, emails, and phone numbers from any text before
it is written to a log line. Applied to the JSON-serialized extraction, not
to the stored record itself (the DB keeps the real values for legitimate use;
only log output is redacted).
"""
import re
from app.config import PII_PATTERNS


def redact(text: str) -> str:
    redacted = text
    for label, pattern in PII_PATTERNS.items():
        redacted = re.sub(pattern, f"[REDACTED_{label.upper()}]", redacted)
    return redacted


def safe_log(logger, message: str, payload: str = ""):
    """Helper: logs a message with any PII in the payload redacted first."""
    logger.info(f"{message} {redact(payload)}")
