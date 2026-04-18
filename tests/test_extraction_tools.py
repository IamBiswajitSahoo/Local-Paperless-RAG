"""Tests for Phase 5E-3 — ExtractDocument tool."""

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

# ── Load modules by file path ────────────────────────────────────

_root = Path(__file__).parent.parent / "pipelines"
_tools_dir = _root / "agent" / "tools"
_extraction_dir = _root / "extraction"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_load_module("pipelines.agent.tools._vault", _tools_dir / "_vault.py")
_load_module("pipelines.agent.tools._state", _tools_dir / "_state.py")
_protocol = _load_module("pipelines.extraction.protocol", _extraction_dir / "protocol.py")
_load_module("pipelines.extraction.liteparse", _extraction_dir / "liteparse.py")
_extraction_pkg = _load_module("pipelines.extraction", _extraction_dir / "__init__.py")
sys.modules["extraction"] = _extraction_pkg
_et = _load_module(
    "pipelines.agent.tools.extraction_tools", _tools_dir / "extraction_tools.py"
)

ExtractDocument = _et.ExtractDocument
ParseResult = _protocol.ParseResult
PageResult = _protocol.PageResult


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def vault_root(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_ROOT", str(tmp_path))
    (tmp_path / "raw").mkdir()
    return tmp_path


@pytest.fixture
def sample_pdf(vault_root):
    pdf = vault_root / "raw" / "42-test-doc.pdf"
    pdf.write_bytes(b"%PDF-1.4-fake")
    return pdf


def _mock_parse_result(text="# Extracted\n\nContent.", pages=None, page_count=2):
    pages = pages or [
        PageResult(page_num=1, text="# Extracted"),
        PageResult(page_num=2, text="Content."),
    ]
    return ParseResult(
        text=text, pages=pages, page_count=page_count, method="liteparse"
    )


# ── ExtractDocument tests ─────────────────────────────────────────


class TestExtractDocument:
    @pytest.mark.asyncio
    async def test_basic_extraction(self, sample_pdf):
        mock_parser = AsyncMock()
        mock_parser.parse = AsyncMock(return_value=_mock_parse_result())

        with patch.object(_et, "get_parser", return_value=mock_parser):
            result = await ExtractDocument.ainvoke(
                {"raw_path": "raw/42-test-doc.pdf"}
            )

        assert result["text"] == "# Extracted\n\nContent."
        assert result["page_count"] == 2
        assert result["method"] == "liteparse"
        assert len(result["pages"]) == 2
        assert result["pages"][0] == {"page_num": 1, "text": "# Extracted"}
        assert result["pages"][1] == {"page_num": 2, "text": "Content."}

    @pytest.mark.asyncio
    async def test_passes_absolute_path_to_parser(self, sample_pdf, vault_root):
        mock_parser = AsyncMock()
        mock_parser.parse = AsyncMock(return_value=_mock_parse_result())

        with patch.object(_et, "get_parser", return_value=mock_parser):
            await ExtractDocument.ainvoke({"raw_path": "raw/42-test-doc.pdf"})

        called_path = mock_parser.parse.call_args[0][0]
        assert called_path == vault_root / "raw" / "42-test-doc.pdf"

    @pytest.mark.asyncio
    async def test_file_not_found(self):
        with pytest.raises(Exception, match="PDF not found"):
            await ExtractDocument.ainvoke({"raw_path": "raw/nonexistent.pdf"})

    @pytest.mark.asyncio
    async def test_not_a_pdf(self, vault_root):
        txt = vault_root / "raw" / "test.txt"
        txt.write_text("not a pdf")
        with pytest.raises(Exception, match="Not a PDF"):
            await ExtractDocument.ainvoke({"raw_path": "raw/test.txt"})

    @pytest.mark.asyncio
    async def test_path_escape_rejected(self, vault_root):
        with pytest.raises(Exception, match="escapes vault"):
            await ExtractDocument.ainvoke({"raw_path": "../../etc/passwd"})

    @pytest.mark.asyncio
    async def test_empty_extraction(self, sample_pdf):
        mock_parser = AsyncMock()
        mock_parser.parse = AsyncMock(
            return_value=ParseResult(text="", pages=[], page_count=0, method="liteparse")
        )

        with patch.object(_et, "get_parser", return_value=mock_parser):
            result = await ExtractDocument.ainvoke(
                {"raw_path": "raw/42-test-doc.pdf"}
            )

        assert result["text"] == ""
        assert result["pages"] == []
        assert result["page_count"] == 0

    @pytest.mark.asyncio
    async def test_parser_error_propagates(self, sample_pdf):
        mock_parser = AsyncMock()
        mock_parser.parse = AsyncMock(side_effect=RuntimeError("service down"))

        with patch.object(_et, "get_parser", return_value=mock_parser):
            with pytest.raises(RuntimeError, match="service down"):
                await ExtractDocument.ainvoke(
                    {"raw_path": "raw/42-test-doc.pdf"}
                )
