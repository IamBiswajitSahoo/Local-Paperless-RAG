"""Tests for Phase 5E-2 — PdfParser protocol, LiteParseParser client, get_parser factory."""

import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

# ── Load modules by file path ────────────────────────────────────

_extraction_dir = Path(__file__).parent.parent / "pipelines" / "extraction"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_protocol = _load_module("pipelines.extraction.protocol", _extraction_dir / "protocol.py")
_liteparse = _load_module("pipelines.extraction.liteparse", _extraction_dir / "liteparse.py")
_init = _load_module("pipelines.extraction", _extraction_dir / "__init__.py")

PdfParser = _protocol.PdfParser
ParseResult = _protocol.ParseResult
PageResult = _protocol.PageResult
LiteParseParser = _liteparse.LiteParseParser
get_parser = _init.get_parser


# ── Protocol tests ───────────────────────────────────────────────


class TestProtocol:
    def test_liteparse_satisfies_protocol(self):
        parser = LiteParseParser(service_url="http://test:8200")
        assert isinstance(parser, PdfParser)

    def test_custom_class_satisfies_protocol(self):
        class MyParser:
            async def parse(self, pdf_path: Path) -> ParseResult:
                return ParseResult(text="hello", page_count=1, method="custom")

        assert isinstance(MyParser(), PdfParser)

    def test_parse_result_defaults(self):
        r = ParseResult(text="hello")
        assert r.pages == []
        assert r.page_count == 0
        assert r.method == ""


# ── LiteParseParser tests ────────────────────────────────────────


_SENTINEL = object()


def _mock_response(text="# Hello", pages=_SENTINEL, page_count=1, method="liteparse"):
    if pages is _SENTINEL:
        pages = [{"page_num": 1, "text": "# Hello"}]
    return httpx.Response(
        200,
        json={"text": text, "pages": pages, "page_count": page_count, "method": method},
    )


class TestLiteParseParser:
    @pytest.mark.asyncio
    async def test_parse_success(self, tmp_path):
        pdf = tmp_path / "test.pdf"
        pdf.write_bytes(b"%PDF-fake")
        parser = LiteParseParser(service_url="http://test:8200")

        mock_transport = AsyncMock(spec=httpx.AsyncBaseTransport)
        mock_transport.handle_async_request = AsyncMock(
            return_value=_mock_response(
                text="# Doc Title\n\nContent here.",
                pages=[
                    {"page_num": 1, "text": "# Doc Title"},
                    {"page_num": 2, "text": "Content here."},
                ],
                page_count=2,
                method="liteparse+paddleocr",
            )
        )

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(
                return_value=_mock_response(
                    text="# Doc Title\n\nContent here.",
                    pages=[
                        {"page_num": 1, "text": "# Doc Title"},
                        {"page_num": 2, "text": "Content here."},
                    ],
                    page_count=2,
                    method="liteparse+paddleocr",
                )
            )
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            result = await parser.parse(pdf)

        assert result.text == "# Doc Title\n\nContent here."
        assert result.page_count == 2
        assert result.method == "liteparse+paddleocr"
        assert len(result.pages) == 2
        assert result.pages[0].page_num == 1
        assert result.pages[1].text == "Content here."

    @pytest.mark.asyncio
    async def test_parse_file_not_found(self):
        parser = LiteParseParser(service_url="http://test:8200")
        with pytest.raises(FileNotFoundError, match="PDF not found"):
            await parser.parse(Path("/nonexistent/file.pdf"))

    @pytest.mark.asyncio
    async def test_parse_service_error(self, tmp_path):
        pdf = tmp_path / "test.pdf"
        pdf.write_bytes(b"%PDF-fake")
        parser = LiteParseParser(service_url="http://test:8200")

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(
                return_value=httpx.Response(500, text="Internal server error")
            )
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            with pytest.raises(RuntimeError, match="500"):
                await parser.parse(pdf)

    @pytest.mark.asyncio
    async def test_parse_empty_pages(self, tmp_path):
        pdf = tmp_path / "test.pdf"
        pdf.write_bytes(b"%PDF-fake")
        parser = LiteParseParser(service_url="http://test:8200")

        with patch("httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.post = AsyncMock(
                return_value=_mock_response(text="content", pages=[], page_count=0)
            )
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client_cls.return_value = mock_client

            result = await parser.parse(pdf)

        assert result.text == "content"
        assert result.pages == []
        assert result.page_count == 0

    def test_trailing_slash_stripped(self):
        parser = LiteParseParser(service_url="http://test:8200/")
        assert parser._service_url == "http://test:8200"


# ── Factory tests ────────────────────────────────────────────────


class TestGetParser:
    def test_liteparse_backend(self, monkeypatch):
        monkeypatch.setenv("LITEPARSE_URL", "http://test:8200")
        parser = get_parser("liteparse")
        assert isinstance(parser, PdfParser)
        assert type(parser).__name__ == "LiteParseParser"

    def test_default_backend(self, monkeypatch):
        monkeypatch.setenv("LITEPARSE_URL", "http://test:8200")
        monkeypatch.setenv("PARSE_BACKEND", "liteparse")
        parser = get_parser()
        assert isinstance(parser, PdfParser)

    def test_missing_url_raises(self, monkeypatch):
        monkeypatch.delenv("LITEPARSE_URL", raising=False)
        with pytest.raises(RuntimeError, match="LITEPARSE_URL"):
            get_parser("liteparse")

    def test_unknown_backend_raises(self):
        with pytest.raises(ValueError, match="Unknown parse backend"):
            get_parser("nonexistent")

    def test_env_var_override(self, monkeypatch):
        monkeypatch.setenv("PARSE_BACKEND", "liteparse")
        monkeypatch.setenv("LITEPARSE_URL", "http://test:8200")
        parser = get_parser()
        assert isinstance(parser, PdfParser)
