"""
LedgerLens FastAPI backend.

Pipeline: upload -> moderation gate -> vision extraction (Pydantic-enforced)
-> confidence routing -> watermark + persist -> (optional) human review -> approve.
"""
import json
import logging
import os
import time
import uuid

from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.responses import Response, FileResponse
from sqlalchemy.orm import Session
from openai import APIStatusError, OpenAIError
from pydantic import ValidationError

from app.config import UPLOADS_DIR
from app.database import init_db, get_session, Document
from app.schemas import IngestResponse, ReviewRow, ApproveRequest, ApproveResponse, InvoiceSchema
from app.moderation import check_images
from app.vision_extraction import extract_invoice, to_data_uri, load_document_images
from app.confidence_router import route
from app.watermark import watermark_and_save
from app.pii_redaction import redact
from app.metrics import (
    moderation_latency_seconds,
    extraction_latency_seconds,
    token_cost_usd_total,
    documents_ingested_total,
    metrics_response,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ledgerlens")


def _original_path(doc_id: str, filename: str) -> str:
    """Path where the untouched uploaded document is archived, keyed by doc_id."""
    ext = os.path.splitext(filename or "")[1] or ".bin"
    return os.path.join(UPLOADS_DIR, f"{doc_id}_original{ext}")


def _openai_http_error(stage: str, e: OpenAIError) -> HTTPException:
    """
    Translate an OpenAI SDK error into a clean HTTP response instead of a 500.
    Preserves the upstream status code (e.g. 429 quota, 401 auth) and message so
    the caller sees an actionable reason rather than 'Internal Server Error'.
    """
    detail = str(e)
    status = 502  # bad gateway: an upstream dependency failed
    if isinstance(e, APIStatusError):
        status = e.status_code
        try:
            body = e.body
            if isinstance(body, dict):
                detail = body.get("error", {}).get("message") or detail
        except Exception:
            pass
    logger.error(f"{stage} call to OpenAI failed ({status}): {detail}")
    return HTTPException(status_code=status, detail=f"{stage} failed: {detail}")


app = FastAPI(title="LedgerLens", version="1.0.0")

init_db()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ingest", response_model=IngestResponse)
async def ingest(file: UploadFile = File(...), db: Session = Depends(get_session)):
    doc_id = str(uuid.uuid4())
    raw_bytes = await file.read()

    # 0. Normalize the upload (image or PDF) into one or more PNG page images.
    try:
        page_images = load_document_images(raw_bytes, file.filename or "", file.content_type or "")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not read file as an image or PDF: {e}")

    # 1. Moderation gate — runs before ANY LLM extraction call, on every page.
    try:
        with moderation_latency_seconds.time():
            mod_result = check_images([to_data_uri(img) for img in page_images])
    except OpenAIError as e:
        raise _openai_http_error("Moderation", e)

    if mod_result.blocked:
        doc = Document(
            id=doc_id,
            filename=file.filename,
            status="blocked",
            blocked_reason=mod_result.reason,
        )
        db.add(doc)
        db.commit()
        documents_ingested_total.labels(status="blocked").inc()
        logger.info(f"Document {doc_id} blocked: {mod_result.reason}")
        return IngestResponse(doc_id=doc_id, status="blocked", blocked_reason=mod_result.reason)

    # 2. Vision extraction, schema-enforced (all pages sent together).
    try:
        with extraction_latency_seconds.time():
            extracted, cost_usd = extract_invoice(page_images)
    except OpenAIError as e:
        raise _openai_http_error("Extraction", e)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=f"Extraction failed schema validation: {e}")

    token_cost_usd_total.inc(cost_usd)

    # 3. Confidence-based routing.
    status, flagged_fields = route(extracted)

    # 4. Archive the untouched original upload (so reviewers can download the source),
    #    plus a watermarked first page as the provenance record.
    with open(_original_path(doc_id, file.filename or ""), "wb") as f:
        f.write(raw_bytes)
    image_path = watermark_and_save(page_images[0], doc_id)

    extracted_json = extracted.model_dump_json()

    doc = Document(
        id=doc_id,
        filename=file.filename,
        status=status,
        extracted_json=extracted_json,
        flagged_fields=",".join(flagged_fields),
        image_path=image_path,
        cost_usd=cost_usd,
    )
    db.add(doc)
    db.commit()

    documents_ingested_total.labels(status=status).inc()
    # PII-redacted log line — never log raw extracted PII.
    logger.info(f"Document {doc_id} ingested, status={status} extracted={redact(extracted_json)[:200]}")

    return IngestResponse(
        doc_id=doc_id,
        status=status,
        extracted=extracted,
        flagged_fields=flagged_fields,
        cost_usd=cost_usd,
    )


@app.get("/review", response_model=list[ReviewRow])
def get_review_queue(db: Session = Depends(get_session)):
    # Include approved docs too, so approving doesn't make an item vanish from the
    # queue — only an explicit delete removes it. Approved rows carry the corrected
    # (reviewed) data so the reviewer sees/downloads their edits.
    rows = (
        db.query(Document)
        .filter(Document.status.in_(["pending_review", "approved"]))
        .order_by(Document.created_at.desc())
        .all()
    )
    return [
        ReviewRow(
            doc_id=r.id,
            filename=r.filename,
            status=r.status,
            extracted_json=r.reviewed_json or r.extracted_json,
            flagged_fields=(r.flagged_fields or "").split(",") if r.flagged_fields else [],
            created_at=r.created_at.isoformat(),
        )
        for r in rows
    ]


@app.post("/approve", response_model=ApproveResponse)
def approve(req: ApproveRequest, db: Session = Depends(get_session)):
    doc = db.query(Document).filter(Document.id == req.doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Validate the corrected payload against the schema before accepting it.
    try:
        InvoiceSchema.model_validate_json(req.corrected_json)
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Corrected data failed schema validation: {e}")

    doc.reviewed_json = req.corrected_json
    doc.status = "approved"
    db.commit()

    logger.info(f"Document {req.doc_id} approved by reviewer. {redact(req.corrected_json)[:200]}")
    return ApproveResponse(doc_id=req.doc_id, status="approved")


@app.get("/documents/{doc_id}")
def get_document(doc_id: str, db: Session = Depends(get_session)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "doc_id": doc.id,
        "filename": doc.filename,
        "status": doc.status,
        "extracted_json": doc.extracted_json,
        "reviewed_json": doc.reviewed_json,
        "flagged_fields": doc.flagged_fields,
        "cost_usd": doc.cost_usd,
        "created_at": doc.created_at.isoformat(),
    }


@app.get("/documents/{doc_id}/original")
def download_original(doc_id: str, db: Session = Depends(get_session)):
    """Return the untouched original document (PDF/image) that was uploaded."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    path = _original_path(doc_id, doc.filename or "")
    if not os.path.exists(path):
        raise HTTPException(
            status_code=404,
            detail="Original file not available (document may predate original archiving).",
        )
    return FileResponse(path, filename=doc.filename or os.path.basename(path))


@app.delete("/documents/{doc_id}")
def delete_document(doc_id: str, db: Session = Depends(get_session)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Best-effort removal of the archived files (watermarked image + original upload).
    for path in (doc.image_path, _original_path(doc_id, doc.filename or "")):
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError as e:
                logger.warning(f"Could not delete file {path} for {doc_id}: {e}")

    db.delete(doc)
    db.commit()
    logger.info(f"Document {doc_id} deleted")
    return {"doc_id": doc_id, "status": "deleted"}


@app.get("/metrics")
def metrics():
    body, content_type = metrics_response()
    return Response(content=body, media_type=content_type)
