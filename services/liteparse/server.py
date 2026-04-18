"""LiteParse HTTP service — wraps the liteparse Python package as a FastAPI endpoint.

Accepts PDF uploads, parses them via LiteParse (which shells out to the `lit` Node CLI),
and returns structured markdown + per-page content. Configures OCR via PADDLEOCR_URL env var.
"""

import logging
import os
import tempfile
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.param_functions import File, Form
from liteparse import LiteParse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

PADDLEOCR_URL = os.getenv("PADDLEOCR_URL", "")
DEFAULT_DPI = int(os.getenv("LITEPARSE_DPI", "200"))
DEFAULT_LANGUAGE = os.getenv("LITEPARSE_LANGUAGE", "eng")

parser = LiteParse()


class PageResult(BaseModel):
    page_num: int
    text: str


class ParseResponse(BaseModel):
    text: str
    pages: list[PageResult]
    page_count: int
    method: str


class HealthResponse(BaseModel):
    status: str
    parse_backend: str
    ocr_url: str


def _parse_pdf(
    pdf_path: Path,
    ocr_enabled: bool = True,
    ocr_server_url: str | None = None,
    ocr_language: str = DEFAULT_LANGUAGE,
    dpi: int = DEFAULT_DPI,
    target_pages: str | None = None,
) -> ParseResponse:
    parse_kwargs: dict = {
        "ocr_enabled": ocr_enabled,
        "dpi": dpi,
        "ocr_language": ocr_language,
    }
    if ocr_server_url:
        parse_kwargs["ocr_server_url"] = ocr_server_url
    if target_pages:
        parse_kwargs["target_pages"] = target_pages

    result = parser.parse(str(pdf_path), **parse_kwargs)

    pages: list[PageResult] = []
    if hasattr(result, "pages") and result.pages:
        for i, page in enumerate(result.pages):
            page_num = getattr(page, "pageNum", i + 1)
            page_text = getattr(page, "text", "")
            if not page_text:
                text_items = getattr(page, "textItems", [])
                if text_items:
                    page_text = "\n".join(
                        getattr(item, "text", str(item)) for item in text_items
                    )
            pages.append(PageResult(page_num=page_num, text=page_text))

    full_text = getattr(result, "text", "") or ""
    if not full_text and pages:
        full_text = "\n\n".join(p.text for p in pages)

    method = "liteparse"
    if ocr_server_url:
        method = "liteparse+paddleocr"

    return ParseResponse(
        text=full_text,
        pages=pages,
        page_count=len(pages) if pages else (1 if full_text else 0),
        method=method,
    )


app = FastAPI(title="LiteParse Service")


@app.post("/parse")
async def parse_endpoint(
    file: UploadFile = File(...),
    ocr_enabled: bool = Form(default=True),
    ocr_language: str = Form(default=DEFAULT_LANGUAGE),
    dpi: int = Form(default=DEFAULT_DPI),
    target_pages: str | None = Form(default=None),
) -> ParseResponse:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    ocr_url = PADDLEOCR_URL if ocr_enabled else None

    try:
        pdf_bytes = await file.read()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(pdf_bytes)
            tmp_path = Path(tmp.name)

        logger.info(
            "Parsing %s (%d bytes, ocr=%s)",
            file.filename,
            len(pdf_bytes),
            "on" if ocr_url else "off",
        )

        result = _parse_pdf(
            pdf_path=tmp_path,
            ocr_enabled=ocr_enabled,
            ocr_server_url=ocr_url,
            ocr_language=ocr_language,
            dpi=dpi,
            target_pages=target_pages,
        )

        logger.info(
            "Parsed %s — %d pages, %d chars, method=%s",
            file.filename,
            result.page_count,
            len(result.text),
            result.method,
        )
        return result

    except Exception as e:
        logger.exception("Parse failed for %s", file.filename)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        tmp_path.unlink(missing_ok=True)


@app.get("/health")
def health() -> HealthResponse:
    return HealthResponse(
        status="healthy",
        parse_backend="liteparse",
        ocr_url=PADDLEOCR_URL or "(disabled)",
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    port = int(os.getenv("LITEPARSE_PORT", "8200"))
    logger.info(
        "Starting LiteParse service on port %d (OCR: %s)",
        port,
        PADDLEOCR_URL or "disabled",
    )
    uvicorn.run(app, host="0.0.0.0", port=port)
