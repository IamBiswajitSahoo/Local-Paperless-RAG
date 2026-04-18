"""PdfParser protocol — pluggable interface for PDF extraction backends.

Any class with a matching `parse` method satisfies the protocol. Swap backends
by deploying a new service and changing the PARSE_BACKEND env var.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass
class PageResult:
    page_num: int
    text: str


@dataclass
class ParseResult:
    text: str
    pages: list[PageResult] = field(default_factory=list)
    page_count: int = 0
    method: str = ""


@runtime_checkable
class PdfParser(Protocol):
    async def parse(self, pdf_path: Path) -> ParseResult: ...
