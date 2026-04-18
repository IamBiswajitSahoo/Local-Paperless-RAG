"""LiteParseParser — HTTP client for the LiteParse service.

Uploads PDFs to the LiteParse service at $LITEPARSE_URL and maps
the response to a ParseResult. Satisfies the PdfParser protocol.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

from .protocol import PageResult, ParseResult

logger = logging.getLogger(__name__)


class LiteParseParser:
    def __init__(self, service_url: str, timeout: float = 300.0):
        self._service_url = service_url.rstrip("/")
        self._timeout = timeout

    async def parse(self, pdf_path: Path) -> ParseResult:
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF not found: {pdf_path}")

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            with open(pdf_path, "rb") as f:
                response = await client.post(
                    f"{self._service_url}/parse",
                    files={"file": (pdf_path.name, f, "application/pdf")},
                )

            if response.status_code != 200:
                detail = response.text[:500]
                raise RuntimeError(
                    f"LiteParse service returned {response.status_code}: {detail}"
                )

            data = response.json()

        pages = [
            PageResult(page_num=p["page_num"], text=p["text"])
            for p in data.get("pages", [])
        ]

        return ParseResult(
            text=data.get("text", ""),
            pages=pages,
            page_count=data.get("page_count", len(pages)),
            method=data.get("method", "liteparse"),
        )
