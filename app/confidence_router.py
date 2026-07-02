"""
Confidence router: decides which fields need a human, rather than trusting
every model output equally. This is the core reliability mechanism of the
whole product — never auto-approve everything.
"""
from typing import List, Tuple
from app.schemas import InvoiceSchema
from app.config import REVIEW_THRESHOLD


def route(extracted: InvoiceSchema, threshold: float = REVIEW_THRESHOLD) -> Tuple[str, List[str]]:
    """
    Returns (status, flagged_field_names).
    status is 'auto_approved' if every field clears the threshold,
    else 'pending_review'.
    """
    flagged = []

    scalar_fields = {
        "vendor": extracted.vendor,
        "invoice_number": extracted.invoice_number,
        "date": extracted.date,
        "currency": extracted.currency,
        "subtotal": extracted.subtotal,
        "tax": extracted.tax,
        "total": extracted.total,
    }
    for name, field in scalar_fields.items():
        if field.confidence < threshold:
            flagged.append(name)

    for i, item in enumerate(extracted.line_items):
        if item.confidence < threshold:
            flagged.append(f"line_item[{i}]:{item.description[:30]}")

    if extracted.overall_confidence < threshold:
        flagged.append("overall_confidence")

    status = "pending_review" if flagged else "auto_approved"
    return status, flagged
