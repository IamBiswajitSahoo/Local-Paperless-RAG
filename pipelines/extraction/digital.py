"""Digital PDF extraction using PyMuPDF — text blocks + embedded images.

Also detects pages with vector diagrams (high drawing count, low text)
and rasterizes them so the vision LLM can describe their content.
"""

import io
import logging

import fitz  # PyMuPDF
from PIL import Image

from .models import ExtractedPage

logger = logging.getLogger(__name__)

# Pages with more drawings than this AND less text than MIN_TEXT are treated as diagram pages
MIN_DRAWINGS_FOR_DIAGRAM = 50
MIN_TEXT_FOR_NON_DIAGRAM = 100
RASTERIZE_DPI = 150


def extract_page_text(page: fitz.Page) -> str:
    """Extract text from a digital PDF page preserving layout order."""
    blocks = page.get_text("blocks")
    # blocks are (x0, y0, x1, y1, text, block_no, block_type)
    # block_type 0 = text, 1 = image
    text_blocks = [b[4] for b in blocks if b[6] == 0]
    return "\n".join(text_blocks).strip()


def extract_page_images(page: fitz.Page, doc: fitz.Document, min_size: int = 100) -> list[bytes]:
    """Extract embedded raster images from a page, filtering out tiny icons."""
    images: list[bytes] = []
    for img_info in page.get_images(full=True):
        xref = img_info[0]
        try:
            base_image = doc.extract_image(xref)
            if base_image["width"] < min_size or base_image["height"] < min_size:
                continue

            # Convert to PNG for consistent downstream processing
            img_bytes = base_image["image"]
            img = Image.open(io.BytesIO(img_bytes))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            images.append(buf.getvalue())
        except Exception:
            logger.warning("Failed to extract image xref=%d from page %d", xref, page.number)

    return images


def _is_vector_diagram_page(page: fitz.Page, text: str) -> bool:
    """Detect pages where content is primarily vector drawings (diagrams, schematics).

    These pages have many drawing primitives but little extractable text,
    meaning the visual content is rendered as vector paths rather than
    embedded raster images.
    """
    drawing_count = len(page.get_drawings())
    text_len = len(text.strip())
    return drawing_count >= MIN_DRAWINGS_FOR_DIAGRAM and text_len < MIN_TEXT_FOR_NON_DIAGRAM


def _rasterize_page(page: fitz.Page) -> bytes:
    """Render a PDF page to a PNG image."""
    pix = page.get_pixmap(dpi=RASTERIZE_DPI)
    return pix.tobytes(output="png")


def extract_digital_pdf(pdf_bytes: bytes) -> list[ExtractedPage]:
    """Extract all pages from a digital PDF.

    For pages with embedded raster images, extracts them directly.
    For pages with vector diagrams (many drawings, little text),
    rasterizes the entire page so the vision LLM can describe it.
    """
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages: list[ExtractedPage] = []

    for page in doc:
        text = extract_page_text(page)
        images = extract_page_images(page, doc)
        is_diagram = False

        # If no embedded images but page has vector diagrams, rasterize it
        if not images and _is_vector_diagram_page(page, text):
            logger.info(
                "Page %d has %d vector drawings and %d chars text — rasterizing",
                page.number + 1, len(page.get_drawings()), len(text.strip()),
            )
            images = [_rasterize_page(page)]
            is_diagram = True

        pages.append(ExtractedPage(
            page_num=page.number, text=text, images=images,
            is_diagram=is_diagram, source="digital",
        ))

    doc.close()
    return pages
