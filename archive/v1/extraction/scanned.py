"""Scanned PDF extraction — pdf2image + PaddleOCR via PPStructureV3."""

import io
import logging
import os
import tempfile

import numpy as np
from pdf2image import convert_from_bytes
from PIL import Image

from .models import ExtractedPage
from .ocr import get_ocr

logger = logging.getLogger(__name__)

OCR_DPI = int(os.getenv("OCR_DPI", "200"))


def _is_diagram_page(img: Image.Image, threshold: float = 60.0) -> bool:
    """Detect diagram pages by grayscale standard deviation heuristic."""
    gray = img.convert("L")
    arr = np.array(gray, dtype=np.float32)
    return float(arr.std()) > threshold


def _image_to_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def ocr_page(img: Image.Image) -> str:
    """Run PaddleOCR on a PIL image via the global singleton."""
    ocr = get_ocr()

    # PPStructureV3 expects a file path, so save to a temp file
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        img.save(tmp, format="PNG")
        tmp_path = tmp.name

    try:
        result = await ocr.extract(tmp_path, output="markdown")
        return result if isinstance(result, str) else "\n".join(result)
    finally:
        os.unlink(tmp_path)


async def extract_scanned_pdf(pdf_bytes: bytes) -> list[ExtractedPage]:
    """Extract all pages from a scanned PDF via OCR."""
    pil_images = convert_from_bytes(pdf_bytes, dpi=OCR_DPI)
    pages: list[ExtractedPage] = []

    for page_num, img in enumerate(pil_images):
        is_diagram = _is_diagram_page(img)
        text = await ocr_page(img)
        image_bytes = _image_to_bytes(img)

        pages.append(
            ExtractedPage(
                page_num=page_num,
                text=text,
                images=[image_bytes],
                is_diagram=is_diagram,
                source="ocr",
            )
        )

    return pages
