"""
Vision extraction: sends the (already-moderated) receipt/invoice image to
GPT-4o(-mini) and forces the reply to conform to InvoiceSchema via
response_format. No custom parser per vendor — the model does the layout
reasoning, Pydantic enforces the contract.
"""
import base64
import io
import fitz  # PyMuPDF — renders PDF pages to images (pip-only, no system deps)
from PIL import Image
from openai import OpenAI

from app.config import OPENAI_API_KEY, VISION_MODEL, MODEL_COST_PER_1K_INPUT, MODEL_COST_PER_1K_OUTPUT
from app.schemas import InvoiceSchema

# Cap on how many PDF pages we render/send, to bound token cost on large docs.
MAX_PDF_PAGES = 15

# max_retries lets the SDK ride through transient 429s with exponential backoff.
client = OpenAI(api_key=OPENAI_API_KEY, max_retries=5)

EXTRACTION_PROMPT = """You are a meticulous invoice/receipt data extraction system.
Read the attached image and extract the following fields exactly as they appear:
vendor, invoice_number, date, currency, subtotal, tax, total, and every line item
(description, quantity, unit_price, amount).

For every field, provide a confidence score between 0 and 1 reflecting how certain
you are the value is correct and legible. If a field is missing, illegible, or you
are guessing, use a LOW confidence score (below 0.5) rather than fabricating a
plausible-looking value. Do not invent line items that are not visibly present.
Also provide an overall_confidence score for the whole extraction.
"""


def resize_for_cost_control(image_bytes: bytes, max_dim: int = 2048) -> bytes:
    """Downscale large images before sending to the API to control token cost."""
    img = Image.open(io.BytesIO(image_bytes))
    img = img.convert("RGB")
    if max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def to_data_uri(image_bytes: bytes) -> str:
    b64 = base64.standard_b64encode(image_bytes).decode("utf-8")
    return f"data:image/png;base64,{b64}"


def render_pdf_to_images(pdf_bytes: bytes, max_pages: int = MAX_PDF_PAGES, zoom: float = 2.0) -> list[bytes]:
    """Render each PDF page to a PNG (2x zoom for legibility). Returns a list of PNG bytes."""
    images = []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        matrix = fitz.Matrix(zoom, zoom)
        for page in doc[:max_pages]:
            pix = page.get_pixmap(matrix=matrix)
            images.append(pix.tobytes("png"))
    finally:
        doc.close()
    if not images:
        raise ValueError("PDF contained no renderable pages")
    return images


def load_document_images(file_bytes: bytes, filename: str = "", content_type: str = "") -> list[bytes]:
    """
    Normalize an uploaded document into a list of PNG page images.
    PDFs are rendered page-by-page; a plain image becomes a single-page list.
    Each page is passed through resize_for_cost_control so downstream moderation,
    extraction, and archival all receive consistent, size-bounded PNG bytes.
    """
    is_pdf = (
        content_type == "application/pdf"
        or filename.lower().endswith(".pdf")
        or file_bytes[:5] == b"%PDF-"
    )
    pages = render_pdf_to_images(file_bytes) if is_pdf else [file_bytes]
    return [resize_for_cost_control(p) for p in pages]


def extract_invoice(page_images: list[bytes]) -> tuple[InvoiceSchema, float]:
    """
    Runs GPT-4o vision extraction over one or more page images and returns
    (InvoiceSchema, cost_usd). Multiple pages (e.g. from a multi-page PDF) are
    sent together so the model can reconcile line items and totals across pages.
    Raises if the model output doesn't satisfy the schema (fail loudly, don't
    silently accept malformed data).
    """
    content = [{"type": "text", "text": "Extract the structured invoice data from this document."}]
    for img in page_images:
        content.append({"type": "image_url", "image_url": {"url": to_data_uri(img)}})

    completion = client.beta.chat.completions.parse(
        model=VISION_MODEL,
        messages=[
            {"role": "system", "content": EXTRACTION_PROMPT},
            {"role": "user", "content": content},
        ],
        response_format=InvoiceSchema,
    )

    parsed: InvoiceSchema = completion.choices[0].message.parsed
    usage = completion.usage
    cost_usd = (
        (usage.prompt_tokens / 1000) * MODEL_COST_PER_1K_INPUT
        + (usage.completion_tokens / 1000) * MODEL_COST_PER_1K_OUTPUT
    )
    return parsed, round(cost_usd, 6)
