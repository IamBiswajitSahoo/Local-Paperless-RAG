"""Extraction module — PdfParser factory.

Usage:
    from extraction import get_parser
    parser = get_parser()
    result = await parser.parse(pdf_path)
"""

import os

from .protocol import PageResult, ParseResult, PdfParser


def get_parser(backend: str | None = None) -> PdfParser:
    """Return a configured PdfParser for the given backend.

    Reads PARSE_BACKEND env var if backend is not specified.
    Currently supported: "liteparse" (default).
    """
    backend = backend or os.getenv("PARSE_BACKEND", "liteparse")

    if backend == "liteparse":
        from .liteparse import LiteParseParser

        url = os.getenv("LITEPARSE_URL", "")
        if not url:
            raise RuntimeError("LITEPARSE_URL environment variable must be set")
        return LiteParseParser(service_url=url)

    raise ValueError(f"Unknown parse backend: {backend!r}")


__all__ = ["get_parser", "PdfParser", "ParseResult", "PageResult"]
