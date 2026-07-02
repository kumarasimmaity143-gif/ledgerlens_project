"""
Moderation gate: screens every uploaded image BEFORE any vision/extraction
call is made. Image moderation requires the omni-moderation-latest model
and a structured content list — the default text-only endpoint rejects images.
"""
from dataclasses import dataclass
from openai import OpenAI

from app.config import OPENAI_API_KEY, MODERATION_MODEL, MODERATION_BLOCK_THRESHOLD

# max_retries lets the SDK ride through transient 429s with exponential backoff
# instead of failing the whole request on the first rate-limit hit.
client = OpenAI(api_key=OPENAI_API_KEY, max_retries=5)


@dataclass
class ModerationResult:
    blocked: bool
    reason: str
    scores: dict


def check_images(data_uris: list[str]) -> ModerationResult:
    """
    Run OpenAI Moderation on one or more image data URIs (e.g. every page of a
    PDF). The moderation endpoint accepts only ONE image per request, so each
    page is screened in its own call. Blocks if ANY page trips a category
    threshold. Returns a ModerationResult; blocked=True means the pipeline must
    stop before any generation/extraction call is made.
    """
    multi_page = len(data_uris) > 1
    worst_scores: dict = {}
    worst_triggered: dict = {}
    worst_reason = ""
    first_scores: dict = {}

    for page_idx, uri in enumerate(data_uris):
        response = client.moderations.create(
            model=MODERATION_MODEL,
            input=[{"type": "image_url", "image_url": {"url": uri}}],
        )
        result = response.results[0]
        scores = dict(result.category_scores)
        if page_idx == 0:
            first_scores = scores

        triggered = {cat: s for cat, s in scores.items() if s >= MODERATION_BLOCK_THRESHOLD}
        if triggered:
            top_category = max(triggered, key=triggered.get)
            # Keep the single highest-scoring hit across all pages as the reason.
            if triggered[top_category] > max(worst_triggered.values(), default=-1.0):
                worst_triggered = triggered
                page_note = f" on page {page_idx + 1}" if multi_page else ""
                worst_reason = (
                    f"Content flagged for: {top_category} "
                    f"(score={triggered[top_category]:.2f}){page_note}"
                )
                worst_scores = scores

    if worst_triggered:
        return ModerationResult(blocked=True, reason=worst_reason, scores=worst_scores)

    return ModerationResult(blocked=False, reason="", scores=first_scores)


def check_image(data_uri: str) -> ModerationResult:
    """Backwards-compatible single-image wrapper around check_images."""
    return check_images([data_uri])
