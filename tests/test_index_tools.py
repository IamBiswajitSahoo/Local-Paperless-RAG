"""Tests for Phase 5C index tools — SearchIndex, UpsertIndex, DeleteIndex.

Requires the test Postgres container:
    docker compose -f docker-compose.test.yml up -d
"""

import importlib.util
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# ── Load modules by file path (avoid v1 imports) ──────────────────

_tools_dir = Path(__file__).parent.parent / "pipelines" / "agent" / "tools"
_store_dir = Path(__file__).parent.parent / "pipelines" / "store"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_models = _load_module("pipelines.store.models", _store_dir / "models.py")
_db = _load_module("pipelines.store.db", _store_dir / "db.py")
_ds = _load_module("pipelines.store.document_store", _store_dir / "document_store.py")
_store_pkg = type(sys)("store")
_store_pkg.db = _db
_store_pkg.models = _models
_store_pkg.document_store = _ds
sys.modules["store"] = _store_pkg
sys.modules["store.db"] = _db
sys.modules["store.models"] = _models
sys.modules["store.document_store"] = _ds
_it = _load_module("pipelines.agent.tools.index_tools", _tools_dir / "index_tools.py")

DocumentStore = _ds.DocumentStore
SearchIndex = _it.SearchIndex
UpsertIndex = _it.UpsertIndex
DeleteIndex = _it.DeleteIndex


# ── Helpers ────────────────────────────────────────────────────────


def _patch_session(db_engine):
    """Patch the async_session used by index_tools to use the test DB."""
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    return patch.object(_it, "async_session", factory)


async def _insert_sample(db_session, paperless_id=42, slug="test-doc", title="Test Document"):
    """Insert a sample row directly via DocumentStore."""
    store = DocumentStore(db_session)
    await store.upsert_index(
        paperless_id=paperless_id,
        slug=slug,
        title=title,
        raw_path=f"raw/{paperless_id}-{slug}.pdf",
        doc_type="invoice",
        correspondent="ACME Corp",
        tags=["finance", "2026"],
        entity="Biswajit Sahoo",
        wiki_path=f"wiki/documents/{slug}.md",
        page_count=3,
    )


# ── SearchIndex ────────────────────────────────────────────────────


class TestSearchIndex:
    @pytest.mark.asyncio
    async def test_search_by_paperless_id_found(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"paperless_id": 42})
        assert result["count"] == 1
        assert result["results"][0]["paperless_id"] == 42
        assert result["results"][0]["title"] == "Test Document"
        assert result["results"][0]["entity"] == "Biswajit Sahoo"
        assert result["results"][0]["page_count"] == 3

    @pytest.mark.asyncio
    async def test_search_by_paperless_id_not_found(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"paperless_id": 999})
        assert result["count"] == 0
        assert result["results"] == []

    @pytest.mark.asyncio
    async def test_search_by_query_title(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"query": "Test Document"})
        assert result["count"] >= 1
        assert any(r["paperless_id"] == 42 for r in result["results"])

    @pytest.mark.asyncio
    async def test_search_by_query_correspondent(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"query": "ACME"})
        assert result["count"] >= 1

    @pytest.mark.asyncio
    async def test_search_by_query_tags_with_boost(self, clean_db, _db_migrated):
        """Tags score 1x — combine with another field to reach the >= 2 threshold."""
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"query": "finance ACME"})
        assert result["count"] >= 1

    @pytest.mark.asyncio
    async def test_search_by_query_tag_only_below_threshold(self, clean_db, _db_migrated):
        """A tag-only match scores 1, below the >= 2 threshold — returns nothing."""
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"query": "finance"})
        assert result["count"] == 0

    @pytest.mark.asyncio
    async def test_search_by_query_no_match(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"query": "zzzznonexistent"})
        assert result["count"] == 0

    @pytest.mark.asyncio
    async def test_search_no_args_raises(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            with pytest.raises(Exception, match="at least one"):
                await SearchIndex.ainvoke({})

    @pytest.mark.asyncio
    async def test_search_result_has_score(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"query": "Test"})
        if result["count"] > 0:
            assert "score" in result["results"][0]

    @pytest.mark.asyncio
    async def test_search_id_mode_no_score(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await SearchIndex.ainvoke({"paperless_id": 42})
        assert "score" not in result["results"][0]


# ── UpsertIndex ────────────────────────────────────────────────────


class TestUpsertIndex:
    @pytest.mark.asyncio
    async def test_insert_new(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            result = await UpsertIndex.ainvoke({
                "paperless_id": 100,
                "slug": "new-doc",
                "title": "New Document",
                "raw_path": "raw/100-new-doc.pdf",
                "doc_type": "receipt",
                "correspondent": "Amazon",
                "tags": ["shopping"],
                "entity": "Biswajit Sahoo",
                "wiki_path": "wiki/documents/new-doc.md",
                "page_count": 1,
            })
        assert result["success"] is True
        assert result["action"] == "insert"

    @pytest.mark.asyncio
    async def test_update_existing(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await UpsertIndex.ainvoke({
                "paperless_id": 42,
                "slug": "test-doc",
                "title": "Updated Title",
                "raw_path": "raw/42-test-doc.pdf",
            })
        assert result["success"] is True
        assert result["action"] == "update"

        with _patch_session(_db_migrated):
            search = await SearchIndex.ainvoke({"paperless_id": 42})
        assert search["results"][0]["title"] == "Updated Title"

    @pytest.mark.asyncio
    async def test_insert_with_paperless_modified(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            result = await UpsertIndex.ainvoke({
                "paperless_id": 200,
                "slug": "dated-doc",
                "title": "Dated Document",
                "raw_path": "raw/200-dated-doc.pdf",
                "paperless_modified": "2026-04-18T10:30:00+05:30",
            })
        assert result["success"] is True
        assert result["action"] == "insert"

    @pytest.mark.asyncio
    async def test_insert_minimal_fields(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            result = await UpsertIndex.ainvoke({
                "paperless_id": 300,
                "slug": "minimal",
                "title": "Minimal Doc",
                "raw_path": "raw/300-minimal.pdf",
            })
        assert result["success"] is True
        assert result["action"] == "insert"


# ── DeleteIndex ────────────────────────────────────────────────────


class TestDeleteIndex:
    @pytest.mark.asyncio
    async def test_delete_existing(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            result = await DeleteIndex.ainvoke({"paperless_id": 42})
        assert result["success"] is True
        assert result["found"] is True

        with _patch_session(_db_migrated):
            search = await SearchIndex.ainvoke({"paperless_id": 42})
        assert search["count"] == 0

    @pytest.mark.asyncio
    async def test_delete_nonexistent(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            result = await DeleteIndex.ainvoke({"paperless_id": 999})
        assert result["success"] is True
        assert result["found"] is False

    @pytest.mark.asyncio
    async def test_delete_then_reinsert(self, clean_db, _db_migrated):
        await _insert_sample(clean_db)
        with _patch_session(_db_migrated):
            await DeleteIndex.ainvoke({"paperless_id": 42})
            result = await UpsertIndex.ainvoke({
                "paperless_id": 42,
                "slug": "reinserted",
                "title": "Reinserted Doc",
                "raw_path": "raw/42-reinserted.pdf",
            })
        assert result["action"] == "insert"


# ── Integration: full lifecycle ────────────────────────────────────


class TestIndexLifecycle:
    @pytest.mark.asyncio
    async def test_insert_search_update_delete(self, clean_db, _db_migrated):
        with _patch_session(_db_migrated):
            insert = await UpsertIndex.ainvoke({
                "paperless_id": 500,
                "slug": "lifecycle-doc",
                "title": "Lifecycle Test",
                "raw_path": "raw/500-lifecycle-doc.pdf",
                "correspondent": "TestCorp",
                "tags": ["test", "lifecycle"],
                "entity": "Test Entity",
                "page_count": 5,
            })
            assert insert["action"] == "insert"

            search = await SearchIndex.ainvoke({"query": "Lifecycle"})
            assert search["count"] == 1
            assert search["results"][0]["tags"] == ["test", "lifecycle"]

            update = await UpsertIndex.ainvoke({
                "paperless_id": 500,
                "slug": "lifecycle-doc",
                "title": "Lifecycle Test v2",
                "raw_path": "raw/500-lifecycle-doc.pdf",
                "page_count": 6,
            })
            assert update["action"] == "update"

            verify = await SearchIndex.ainvoke({"paperless_id": 500})
            assert verify["results"][0]["title"] == "Lifecycle Test v2"
            assert verify["results"][0]["page_count"] == 6

            delete = await DeleteIndex.ainvoke({"paperless_id": 500})
            assert delete["found"] is True

            gone = await SearchIndex.ainvoke({"paperless_id": 500})
            assert gone["count"] == 0
