"""Digital PDF extraction using PyMuPDF — text blocks + embedded images."""

import io
import logging

import fitz  # PyMuPDF
from PIL import Image

logger = logging.getLogger(__name__)


class PageContent:
    """Extracted content from a single PDF page."""

    def __init__(self, page_num: int, text: str, images: list[bytes] | None = None):
        self.page_num = page_num
        self.text = text
        self.images = images or []


def extract_page_text(page: fitz.Page) -> str:
    """Extract text from a digital PDF page preserving layout order."""
    blocks = page.get_text("blocks")
    # blocks are (x0, y0, x1, y1, text, block_no, block_type)
    # block_type 0 = text, 1 = image
    text_blocks = [b[4] for b in blocks if b[6] == 0]
    return "\n".join(text_blocks).strip()


def extract_page_images(page: fitz.Page, doc: fitz.Document, min_size: int = 100) -> list[bytes]:
    """Extract embedded images from a page, filtering out tiny icons."""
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


def extract_digital_pdf(pdf_bytes: bytes) -> list[PageContent]:
    """Extract all pages from a digital PDF."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    pages: list[PageContent] = []

    for page in doc:
        text = extract_page_text(page)
        images = extract_page_images(page, doc)
        pages.append(PageContent(page_num=page.number, text=text, images=images))

    doc.close()
    return pages
