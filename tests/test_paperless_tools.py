"""Tests for Phase 5D paperless tools — SearchPaperless, DownloadPaperless.

All tests mock PaperlessClient — no real paperless-ngx server needed.
"""

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

# ── Load modules by file path (avoid v1 imports) ──────────────────

_tools_dir = Path(__file__).parent.parent / "pipelines" / "agent" / "tools"
_paperless_dir = Path(__file__).parent.parent / "pipelines" / "paperless"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_vault = _load_module("pipelines.agent.tools._vault", _tools_dir / "_vault.py")
_state = _load_module("pipelines.agent.tools._state", _tools_dir / "_state.py")
_paperless_models = _load_module(
    "pipelines.paperless.models", _paperless_dir / "models.py"
)
_paperless_client_mod = _load_module(
    "pipelines.paperless.client", _paperless_dir / "client.py"
)
_paperless_pkg = type(sys)("paperless")
_paperless_pkg.client = _paperless_client_mod
_paperless_pkg.models = _paperless_models
sys.modules["paperless"] = _paperless_pkg
sys.modules["paperless.client"] = _paperless_client_mod
sys.modules["paperless.models"] = _paperless_models
_pt = _load_module(
    "pipelines.agent.tools.paperless_tools", _tools_dir / "paperless_tools.py"
)

SearchPaperless = _pt.SearchPaperless
DownloadPaperless = _pt.DownloadPaperless
_slugify = _pt._slugify
_get_metadata_maps = _pt._get_metadata_maps
_metadata_cache = _pt._metadata_cache

PaperlessDocument = _paperless_models.PaperlessDocument
PaginatedPaperlessDocuments = _paperless_models.PaginatedPaperlessDocuments
PaperlessTag = _paperless_models.PaperlessTag
PaperlessCorrespondent = _paperless_models.PaperlessCorrespondent
PaperlessDocumentType = _paperless_models.PaperlessDocumentType


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def vault_root(tmp_path, monkeypatch):
    """Set VAULT_ROOT to a temp directory for every test."""
    monkeypatch.setenv("VAULT_ROOT", str(tmp_path))
    (tmp_path / "raw").mkdir()
    return tmp_path


@pytest.fixture(autouse=True)
def paperless_env(monkeypatch):
    monkeypatch.setenv("PAPERLESS_URL", "http://test:8000")
    monkeypatch.setenv("PAPERLESS_TOKEN", "test-token")


@pytest.fixture(autouse=True)
def clear_metadata_cache():
    _pt._metadata_cache.clear()
    yield
    _pt._metadata_cache.clear()


def _make_doc(
    id=42,
    title="Test Document",
    correspondent=1,
    document_type=2,
    tags=None,
    created="2026-01-15",
    modified="2026-01-20",
    page_count=3,
):
    return PaperlessDocument(
        id=id,
        title=title,
        correspondent=correspondent,
        document_type=document_type,
        tags=tags or [10, 20],
        created=created,
        modified=modified,
        page_count=page_count,
    )


def _make_mock_client(docs=None, single_doc=None, pdf_bytes=b"%PDF-fake"):
    client = AsyncMock()
    client.close = AsyncMock()

    if docs is not None:
        client.search_documents = AsyncMock(
            return_value=PaginatedPaperlessDocuments(
                count=len(docs), results=docs
            )
        )

    if single_doc is not None:
        client.get_document = AsyncMock(return_value=single_doc)

    client.download_document = AsyncMock(return_value=pdf_bytes)

    client.get_tags = AsyncMock(
        return_value=[
            PaperlessTag(id=10, name="invoice", slug="invoice"),
            PaperlessTag(id=20, name="personal", slug="personal"),
        ]
    )
    client.get_correspondents = AsyncMock(
        return_value=[
            PaperlessCorrespondent(id=1, name="ACME Corp", slug="acme-corp"),
        ]
    )
    client.get_document_types = AsyncMock(
        return_value=[
            PaperlessDocumentType(id=2, name="Invoice", slug="invoice"),
        ]
    )
    return client


# ── Slugify tests ─────────────────────────────────────────────────


class TestSlugify:
    def test_basic(self):
        assert _slugify("My Test Document") == "my-test-document"

    def test_special_chars(self):
        assert _slugify("Invoice #123 (Final)") == "invoice-123-final"

    def test_underscores(self):
        assert _slugify("some_file_name") == "some-file-name"

    def test_multiple_spaces(self):
        assert _slugify("lots   of   spaces") == "lots-of-spaces"

    def test_truncation(self):
        long_title = "a" * 100
        assert len(_slugify(long_title)) == 80

    def test_empty(self):
        assert _slugify("") == ""

    def test_leading_trailing_dashes(self):
        assert _slugify("--hello--") == "hello"


# ── SearchPaperless tests ────────────────────────────────────────


class TestSearchPaperless:
    @pytest.mark.asyncio
    async def test_basic_search(self):
        doc = _make_doc()
        mock_client = _make_mock_client(docs=[doc])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await SearchPaperless.ainvoke({"query": "test"})

        assert result["count"] == 1
        hit = result["results"][0]
        assert hit["id"] == 42
        assert hit["title"] == "Test Document"
        assert hit["correspondent"] == "ACME Corp"
        assert hit["doc_type"] == "Invoice"
        assert hit["tags"] == ["invoice", "personal"]
        assert hit["created"] == "2026-01-15"
        assert hit["page_count"] == 3

    @pytest.mark.asyncio
    async def test_empty_results(self):
        mock_client = _make_mock_client(docs=[])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await SearchPaperless.ainvoke({"query": "nonexistent"})

        assert result["count"] == 0
        assert result["results"] == []

    @pytest.mark.asyncio
    async def test_missing_correspondent(self):
        doc = _make_doc(correspondent=None)
        mock_client = _make_mock_client(docs=[doc])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await SearchPaperless.ainvoke({"query": "test"})

        assert result["results"][0]["correspondent"] is None

    @pytest.mark.asyncio
    async def test_missing_doc_type(self):
        doc = _make_doc(document_type=None)
        mock_client = _make_mock_client(docs=[doc])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await SearchPaperless.ainvoke({"query": "test"})

        assert result["results"][0]["doc_type"] is None

    @pytest.mark.asyncio
    async def test_unknown_tag_id(self):
        doc = _make_doc(tags=[10, 999])
        mock_client = _make_mock_client(docs=[doc])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await SearchPaperless.ainvoke({"query": "test"})

        assert result["results"][0]["tags"] == ["invoice", "tag_999"]

    @pytest.mark.asyncio
    async def test_empty_query_raises(self):
        with pytest.raises(Exception, match="query must not be empty"):
            await SearchPaperless.ainvoke({"query": "   "})

    @pytest.mark.asyncio
    async def test_limit_clamped(self):
        doc = _make_doc()
        mock_client = _make_mock_client(docs=[doc])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            await SearchPaperless.ainvoke({"query": "test", "limit": 50})

        mock_client.search_documents.assert_called_once_with("test", page_size=25)

    @pytest.mark.asyncio
    async def test_limit_min_clamped(self):
        doc = _make_doc()
        mock_client = _make_mock_client(docs=[doc])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            await SearchPaperless.ainvoke({"query": "test", "limit": 0})

        mock_client.search_documents.assert_called_once_with("test", page_size=1)

    @pytest.mark.asyncio
    async def test_multiple_results(self):
        docs = [_make_doc(id=i, title=f"Doc {i}") for i in range(3)]
        mock_client = _make_mock_client(docs=docs)

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await SearchPaperless.ainvoke({"query": "test"})

        assert result["count"] == 3
        assert [r["id"] for r in result["results"]] == [0, 1, 2]

    @pytest.mark.asyncio
    async def test_client_closed_on_success(self):
        mock_client = _make_mock_client(docs=[])

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            await SearchPaperless.ainvoke({"query": "test"})

        mock_client.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_client_closed_on_error(self):
        mock_client = _make_mock_client(docs=[])
        mock_client.search_documents = AsyncMock(side_effect=RuntimeError("boom"))

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            with pytest.raises(RuntimeError, match="boom"):
                await SearchPaperless.ainvoke({"query": "test"})

        mock_client.close.assert_awaited_once()


# ── DownloadPaperless tests ──────────────────────────────────────


class TestDownloadPaperless:
    @pytest.mark.asyncio
    async def test_basic_download(self, vault_root):
        doc = _make_doc()
        mock_client = _make_mock_client(single_doc=doc, pdf_bytes=b"%PDF-1.4")

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await DownloadPaperless.ainvoke({"paperless_id": 42})

        assert result["raw_path"] == "raw/42-test-document.pdf"
        assert result["slug"] == "test-document"
        assert result["title"] == "Test Document"
        assert result["correspondent"] == "ACME Corp"
        assert result["doc_type"] == "Invoice"
        assert result["tags"] == ["invoice", "personal"]
        assert result["created"] == "2026-01-15"
        assert result["paperless_modified"] == "2026-01-20"
        assert result["page_count"] == 3
        assert result["already_present"] is False

        pdf_path = vault_root / "raw" / "42-test-document.pdf"
        assert pdf_path.exists()
        assert pdf_path.read_bytes() == b"%PDF-1.4"

    @pytest.mark.asyncio
    async def test_idempotent_skip(self, vault_root):
        doc = _make_doc()
        mock_client = _make_mock_client(single_doc=doc)

        # Pre-create the file
        pdf_path = vault_root / "raw" / "42-test-document.pdf"
        pdf_path.write_bytes(b"existing")

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await DownloadPaperless.ainvoke({"paperless_id": 42})

        assert result["already_present"] is True
        mock_client.download_document.assert_not_awaited()
        assert pdf_path.read_bytes() == b"existing"

    @pytest.mark.asyncio
    async def test_force_redownload(self, vault_root):
        doc = _make_doc()
        mock_client = _make_mock_client(single_doc=doc, pdf_bytes=b"new-content")

        # Pre-create the file
        pdf_path = vault_root / "raw" / "42-test-document.pdf"
        pdf_path.write_bytes(b"old-content")

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await DownloadPaperless.ainvoke(
                {"paperless_id": 42, "force": True}
            )

        assert result["already_present"] is False
        mock_client.download_document.assert_awaited_once()
        assert pdf_path.read_bytes() == b"new-content"

    @pytest.mark.asyncio
    async def test_creates_raw_dir(self, vault_root):
        # Remove the raw dir so the tool must create it
        (vault_root / "raw").rmdir()
        doc = _make_doc()
        mock_client = _make_mock_client(single_doc=doc)

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await DownloadPaperless.ainvoke({"paperless_id": 42})

        assert (vault_root / "raw" / "42-test-document.pdf").exists()

    @pytest.mark.asyncio
    async def test_no_correspondent(self, vault_root):
        doc = _make_doc(correspondent=None)
        mock_client = _make_mock_client(single_doc=doc)

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await DownloadPaperless.ainvoke({"paperless_id": 42})

        assert result["correspondent"] is None

    @pytest.mark.asyncio
    async def test_no_doc_type(self, vault_root):
        doc = _make_doc(document_type=None)
        mock_client = _make_mock_client(single_doc=doc)

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            result = await DownloadPaperless.ainvoke({"paperless_id": 42})

        assert result["doc_type"] is None

    @pytest.mark.asyncio
    async def test_client_closed(self, vault_root):
        doc = _make_doc()
        mock_client = _make_mock_client(single_doc=doc)

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            await DownloadPaperless.ainvoke({"paperless_id": 42})

        mock_client.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_client_closed_on_error(self):
        mock_client = _make_mock_client()
        mock_client.get_document = AsyncMock(side_effect=RuntimeError("fail"))

        with patch.object(_pt, "_get_paperless_client", return_value=mock_client):
            with pytest.raises(RuntimeError, match="fail"):
                await DownloadPaperless.ainvoke({"paperless_id": 42})

        mock_client.close.assert_awaited_once()


# ── Metadata cache tests ─────────────────────────────────────────


class TestMetadataCache:
    @pytest.mark.asyncio
    async def test_cache_hit(self):
        mock_client = AsyncMock()
        mock_client.get_tags = AsyncMock(return_value=[])
        mock_client.get_correspondents = AsyncMock(return_value=[])
        mock_client.get_document_types = AsyncMock(return_value=[])

        # First call populates cache
        await _get_metadata_maps(mock_client)
        assert mock_client.get_tags.await_count == 1

        # Second call hits cache
        await _get_metadata_maps(mock_client)
        assert mock_client.get_tags.await_count == 1

    @pytest.mark.asyncio
    async def test_cache_expired(self):
        mock_client = AsyncMock()
        mock_client.get_tags = AsyncMock(return_value=[])
        mock_client.get_correspondents = AsyncMock(return_value=[])
        mock_client.get_document_types = AsyncMock(return_value=[])

        await _get_metadata_maps(mock_client)

        # Expire the cache
        _pt._metadata_cache["maps"] = (0.0, _pt._metadata_cache["maps"][1])

        await _get_metadata_maps(mock_client)
        assert mock_client.get_tags.await_count == 2


# ── Env validation tests ─────────────────────────────────────────


class TestEnvValidation:
    def test_missing_url(self, monkeypatch):
        monkeypatch.delenv("PAPERLESS_URL", raising=False)
        with pytest.raises(RuntimeError, match="PAPERLESS_URL"):
            _pt._get_paperless_client()

    def test_missing_token(self, monkeypatch):
        monkeypatch.delenv("PAPERLESS_TOKEN", raising=False)
        with pytest.raises(RuntimeError, match="PAPERLESS_TOKEN"):
            _pt._get_paperless_client()
