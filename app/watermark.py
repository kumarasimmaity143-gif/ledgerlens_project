"""
Provenance watermarking: every stored source image gets a visible stamp
(doc ID + timestamp) before archival, so an archived image can always be
traced back to its extraction record.
"""
import os
from datetime import datetime, timezone
from PIL import Image, ImageDraw, ImageFont

from app.config import UPLOADS_DIR


def watermark_and_save(image_bytes: bytes, doc_id: str) -> str:
    """Stamps the image and saves it under UPLOADS_DIR/{doc_id}.png. Returns the path."""
    import io
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")

    draw = ImageDraw.Draw(img, "RGBA")
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    label = f"{doc_id} | {timestamp}"

    try:
        font = ImageFont.load_default()
    except Exception:
        font = None

    bbox = draw.textbbox((0, 0), label, font=font)
    text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    margin = 10
    x = img.width - text_w - margin
    y = img.height - text_h - margin

    # Semi-transparent backing rectangle for legibility, then the text.
    draw.rectangle([x - 4, y - 2, x + text_w + 4, y + text_h + 4], fill=(0, 0, 0, 120))
    draw.text((x, y), label, fill=(255, 255, 255, 220), font=font)

    out_path = os.path.join(UPLOADS_DIR, f"{doc_id}.png")
    img.save(out_path, format="PNG")
    return out_path
