"""
Schema-contract and pipeline-logic tests.
These run in GitHub Actions before every Docker build/deploy.
No live OpenAI calls are made here — the moderation/vision layers are tested
via pure-logic unit tests so CI never needs a paid API key.
"""
import json
import pytest
from app.schemas import InvoiceSchema, ConfidentField, LineItem
from app.confidence_router import route
from app.pii_redaction import redact


def make_invoice(overall_confidence=0.9, field_confidence=0.9, line_confidence=0.9):
    return InvoiceSchema(
        vendor=ConfidentField(value="Acme Corp", confidence=field_confidence),
        invoice_number=ConfidentField(value="INV-001", confidence=field_confidence),
        date=ConfidentField(value="2026-01-01", confidence=field_confidence),
        currency=ConfidentField(value="USD", confidence=field_confidence),
        subtotal=ConfidentField(value="100.00", confidence=field_confidence),
        tax=ConfidentField(value="10.00", confidence=field_confidence),
        total=ConfidentField(value="110.00", confidence=field_confidence),
        line_items=[
            LineItem(description="Widget", quantity=2, unit_price=50.0, amount=100.0, confidence=line_confidence)
        ],
        overall_confidence=overall_confidence,
    )


class TestSchemaContract:
    def test_invoice_schema_round_trips_json(self):
        """(a) InvoiceSchema must round-trip through JSON without data loss."""
        invoice = make_invoice()
        json_str = invoice.model_dump_json()
        rehydrated = InvoiceSchema.model_validate_json(json_str)
        assert rehydrated == invoice

    def test_confidence_bounds_enforced(self):
        """Confidence must be constrained to [0, 1] — malformed values are rejected."""
        with pytest.raises(Exception):
            ConfidentField(value="x", confidence=1.5)
        with pytest.raises(Exception):
            ConfidentField(value="x", confidence=-0.1)

    def test_line_item_requires_description(self):
        with pytest.raises(Exception):
            LineItem(quantity=1, unit_price=1.0, amount=1.0, confidence=0.9)


class TestConfidenceRouter:
    def test_high_confidence_auto_approves(self):
        invoice = make_invoice(overall_confidence=0.95, field_confidence=0.95, line_confidence=0.95)
        status, flagged = route(invoice, threshold=0.75)
        assert status == "auto_approved"
        assert flagged == []

    def test_low_confidence_field_flagged_for_review(self):
        invoice = make_invoice(field_confidence=0.3)
        status, flagged = route(invoice, threshold=0.75)
        assert status == "pending_review"
        assert "vendor" in flagged

    def test_low_confidence_line_item_flagged(self):
        invoice = make_invoice(line_confidence=0.2)
        status, flagged = route(invoice, threshold=0.75)
        assert status == "pending_review"
        assert any("line_item" in f for f in flagged)

    def test_never_silently_accepts_low_overall_confidence(self):
        invoice = make_invoice(overall_confidence=0.1)
        status, flagged = route(invoice, threshold=0.75)
        assert status == "pending_review"
        assert "overall_confidence" in flagged


class TestPIIRedaction:
    def test_redacts_ssn(self):
        text = "SSN on file: 123-45-6789"
        assert "123-45-6789" not in redact(text)
        assert "REDACTED_SSN" in redact(text)

    def test_redacts_email(self):
        text = "Contact: jane.doe@example.com"
        assert "jane.doe@example.com" not in redact(text)
        assert "REDACTED_EMAIL" in redact(text)

    def test_redacts_phone(self):
        text = "Call +1-555-123-4567 for support"
        assert "555-123-4567" not in redact(text)
        assert "REDACTED_PHONE" in redact(text)

    def test_leaves_non_pii_text_untouched(self):
        text = "Invoice total: $110.00 due on 2026-01-15"
        assert redact(text) == text
