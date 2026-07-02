"""
Pydantic schema contracts.
Every field the vision model extracts is validated against these models,
and every extracted value/sub-value carries a confidence score so low-certainty
fields can be routed to a human reviewer instead of silently trusted.
"""
from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class ConfidentField(BaseModel):
    """A single scalar field plus the model's confidence in it."""
    value: Optional[str] = Field(None, description="Extracted value as a string (empty/None if not found)")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Model's confidence in this value, 0-1")


class LineItem(BaseModel):
    description: str = Field(..., description="Line item description")
    quantity: Optional[float] = Field(None, description="Quantity, if present")
    unit_price: Optional[float] = Field(None, description="Unit price, if present")
    amount: Optional[float] = Field(None, description="Line total")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence in this entire line item")


class InvoiceSchema(BaseModel):
    """
    The structured contract every extraction must satisfy.
    Passed directly as response_format to the OpenAI SDK so malformed
    JSON shapes are rejected by the API layer itself, not by hand-rolled parsing.
    """
    vendor: ConfidentField
    invoice_number: ConfidentField
    date: ConfidentField
    currency: ConfidentField
    subtotal: ConfidentField
    tax: ConfidentField
    total: ConfidentField
    line_items: List[LineItem] = Field(default_factory=list)
    overall_confidence: float = Field(..., ge=0.0, le=1.0)


# ---------- API request / response contracts ----------

class IngestResponse(BaseModel):
    doc_id: str
    status: Literal["auto_approved", "pending_review", "blocked"]
    extracted: Optional[InvoiceSchema] = None
    blocked_reason: Optional[str] = None
    flagged_fields: List[str] = Field(default_factory=list)
    cost_usd: float = 0.0


class ReviewRow(BaseModel):
    doc_id: str
    filename: str
    status: str
    extracted_json: str
    flagged_fields: List[str]
    created_at: str


class ApproveRequest(BaseModel):
    doc_id: str
    corrected_json: str  # full corrected InvoiceSchema, as JSON string, from the reviewer UI


class ApproveResponse(BaseModel):
    doc_id: str
    status: Literal["approved"]
