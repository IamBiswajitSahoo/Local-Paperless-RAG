"""Tests for Phase 5B vault tools — ReadFrontmatter, WriteFrontmatter."""

import importlib.util
import os
import sys
import time
import pytest
from pathlib import Path

# Load tool modules directly by file path to avoid agent/__init__.py
# which imports v1 paperless_tools and its archived dependencies.
_tools_dir = Path(__file__).parent.parent / "pipelines" / "agent" / "tools"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_vault = _load_module("agent.tools._vault", _tools_dir / "_vault.py")
_state = _load_module("agent.tools._state", _tools_dir / "_state.py")
_vt = _load_module("agent.tools.vault_tools", _tools_dir / "vault_tools.py")

validate_vault_path = _vault.validate_vault_path

ReadFrontmatter = _vt.ReadFrontmatter
WriteFrontmatter = _vt.WriteFrontmatter
_read_state = _vt._read_state
_parse_frontmatter = _vt._parse_frontmatter
_serialize_frontmatter = _vt._serialize_frontmatter


# ── Frontmatter parsing helpers ────────────────────────────────────


class TestParseFrontmatter:
    def test_valid_frontmatter(self):
        text = "---\ntitle: Test\ntags: [a, b]\n---\n\nBody here."
        fm, body = _parse_frontmatter(text)
        assert fm == {"title": "Test", "tags": ["a", "b"]}
        assert "Body here." in body

    def test_no_frontmatter(self):
        text = "Just plain text, no frontmatter."
        fm, body = _parse_frontmatter(text)
        assert fm == {}
        assert body == text

    def test_empty_string(self):
        fm, body = _parse_frontmatter("")
        assert fm == {}
        assert body == ""

    def test_only_frontmatter_no_body(self):
        text = "---\ntitle: Only Meta\n---\n"
        fm, body = _parse_frontmatter(text)
        assert fm == {"title": "Only Meta"}
        assert body.strip() == ""

    def test_malformed_yaml(self):
        text = "---\n: : : broken\n---\nBody."
        fm, body = _parse_frontmatter(text)
        assert fm == {}
        assert body == text

    def test_non_dict_yaml(self):
        text = "---\n- item1\n- item2\n---\nBody."
        fm, body = _parse_frontmatter(text)
        assert fm == {}
        assert body == text

    def test_unclosed_frontmatter(self):
        text = "---\ntitle: Unclosed\nBody without closing delimiter."
        fm, body = _parse_frontmatter(text)
        assert fm == {}
        assert body == text

    def test_leading_newlines_stripped(self):
        text = "\n\n---\ntitle: After Blanks\n---\nBody."
        fm, body = _parse_frontmatter(text)
        assert fm == {"title": "After Blanks"}

    def test_dashes_in_body_not_confused(self):
        text = "---\ntitle: Test\n---\n\nSome body\n---\nMore body."
        fm, body = _parse_frontmatter(text)
        assert fm == {"title": "Test"}
        assert "Some body" in body
        assert "More body" in body


class TestSerializeFrontmatter:
    def test_round_trip(self):
        original = {"paperless_id": 42, "tags": ["a", "b"], "title": "Test"}
        serialized = _serialize_frontmatter(original)
        assert serialized.startswith("---\n")
        assert serialized.endswith("---")
        fm, _ = _parse_frontmatter(serialized + "\n")
        assert fm == original

    def test_preserves_key_order(self):
        from collections import OrderedDict
        data = OrderedDict([("z_key", 1), ("a_key", 2), ("m_key", 3)])
        serialized = _serialize_frontmatter(dict(data))
        lines = serialized.split("\n")
        keys = [l.split(":")[0] for l in lines if ":" in l]
        assert keys == ["z_key", "a_key", "m_key"]


# ── ReadFrontmatter tool ──────────────────────────────────────────


class TestReadFrontmatter:
    @pytest.mark.asyncio
    async def test_read_frontmatter(self, sample_file, vault_dir):
        result = await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        assert result["frontmatter"]["title"] == "Test Doc"
        assert result["frontmatter"]["tags"] == ["test"]
        assert result["has_body"] is True
        assert result["path"] == "wiki/documents/test-doc.md"

    @pytest.mark.asyncio
    async def test_read_frontmatter_no_body(self, vault_dir):
        f = vault_dir / "wiki" / "documents" / "meta-only.md"
        f.write_text("---\ntitle: Meta Only\n---\n", encoding="utf-8")
        result = await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/meta-only.md"})
        assert result["frontmatter"]["title"] == "Meta Only"
        assert result["has_body"] is False

    @pytest.mark.asyncio
    async def test_read_frontmatter_no_yaml(self, vault_dir):
        f = vault_dir / "wiki" / "documents" / "plain.md"
        f.write_text("No frontmatter here, just text.", encoding="utf-8")
        result = await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/plain.md"})
        assert result["frontmatter"] == {}
        assert result["has_body"] is True

    @pytest.mark.asyncio
    async def test_read_frontmatter_empty_file(self, vault_dir):
        f = vault_dir / "wiki" / "documents" / "empty.md"
        f.write_text("", encoding="utf-8")
        result = await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/empty.md"})
        assert result["frontmatter"] == {}
        assert result["has_body"] is False

    @pytest.mark.asyncio
    async def test_read_frontmatter_records_read_state(self, sample_file, vault_dir):
        _read_state.clear(str(sample_file))
        assert not _read_state.was_read(str(sample_file))
        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        assert _read_state.was_read(str(sample_file))

    @pytest.mark.asyncio
    async def test_read_frontmatter_nonexistent(self, vault_dir):
        with pytest.raises(Exception, match="not found"):
            await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/nope.md"})

    @pytest.mark.asyncio
    async def test_read_frontmatter_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await ReadFrontmatter.ainvoke({"file_path": "../../etc/passwd"})


# ── WriteFrontmatter tool ─────────────────────────────────────────


class TestWriteFrontmatter:
    @pytest.mark.asyncio
    async def test_write_new_file(self, vault_dir):
        fm = {"paperless_id": 42, "title": "New Doc", "tags": ["invoice"]}
        result = await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/new-doc.md",
            "frontmatter": fm,
        })
        assert result["success"] is True
        assert result["type"] == "create"

        content = (vault_dir / "wiki" / "documents" / "new-doc.md").read_text()
        assert "paperless_id: 42" in content
        assert "title: New Doc" in content

    @pytest.mark.asyncio
    async def test_write_creates_parent_dirs(self, vault_dir):
        result = await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/sub/nested.md",
            "frontmatter": {"title": "Nested"},
        })
        assert result["success"] is True
        assert (vault_dir / "wiki" / "documents" / "sub" / "nested.md").exists()

    @pytest.mark.asyncio
    async def test_write_preserves_body(self, sample_file, vault_dir):
        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        result = await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/test-doc.md",
            "frontmatter": {"title": "Updated Title", "new_key": "added"},
        })
        assert result["success"] is True
        assert result["type"] == "update"

        content = sample_file.read_text()
        assert "title: Updated Title" in content
        assert "new_key: added" in content
        assert "Line 1" in content
        assert "Line 5" in content

    @pytest.mark.asyncio
    async def test_write_replaces_frontmatter_completely(self, sample_file, vault_dir):
        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/test-doc.md",
            "frontmatter": {"only_key": "value"},
        })
        content = sample_file.read_text()
        assert "title:" not in content
        assert "tags:" not in content
        assert "only_key: value" in content

    @pytest.mark.asyncio
    async def test_write_existing_requires_read_first(self, sample_file, vault_dir):
        _read_state.clear(str(sample_file))
        with pytest.raises(Exception, match="not been read"):
            await WriteFrontmatter.ainvoke({
                "file_path": "wiki/documents/test-doc.md",
                "frontmatter": {"title": "Bad Write"},
            })

    @pytest.mark.asyncio
    async def test_write_stale_rejected(self, sample_file, vault_dir):
        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        time.sleep(0.05)
        sample_file.write_text("externally modified", encoding="utf-8")
        with pytest.raises(Exception, match="modified since last read"):
            await WriteFrontmatter.ainvoke({
                "file_path": "wiki/documents/test-doc.md",
                "frontmatter": {"title": "Stale"},
            })

    @pytest.mark.asyncio
    async def test_write_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await WriteFrontmatter.ainvoke({
                "file_path": "../../outside.md",
                "frontmatter": {"bad": True},
            })

    @pytest.mark.asyncio
    async def test_write_adds_frontmatter_to_plain_file(self, vault_dir):
        f = vault_dir / "wiki" / "documents" / "plain.md"
        f.write_text("Just body text, no frontmatter.", encoding="utf-8")
        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/plain.md"})
        result = await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/plain.md",
            "frontmatter": {"title": "Now Has Meta"},
        })
        assert result["success"] is True
        content = f.read_text()
        assert content.startswith("---\n")
        assert "title: Now Has Meta" in content
        assert "Just body text" in content


# ── Round-trip integration ─────────────────────────────────────────


class TestRoundTrip:
    @pytest.mark.asyncio
    async def test_write_then_read(self, vault_dir):
        fm = {
            "paperless_id": 99,
            "entity": "Jane Doe",
            "doc_type": "invoice",
            "tags": ["finance", "2026"],
            "summary": "Invoice from ACME Corp for $500",
        }
        await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/invoice-acme.md",
            "frontmatter": fm,
        })
        result = await ReadFrontmatter.ainvoke({
            "file_path": "wiki/documents/invoice-acme.md",
        })
        assert result["frontmatter"] == fm

    @pytest.mark.asyncio
    async def test_multiple_updates_preserve_body(self, vault_dir):
        f = vault_dir / "wiki" / "documents" / "evolving.md"
        f.write_text("---\nv: 1\n---\n\nOriginal body.", encoding="utf-8")

        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/evolving.md"})
        await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/evolving.md",
            "frontmatter": {"v": 2, "added": "yes"},
        })

        await ReadFrontmatter.ainvoke({"file_path": "wiki/documents/evolving.md"})
        await WriteFrontmatter.ainvoke({
            "file_path": "wiki/documents/evolving.md",
            "frontmatter": {"v": 3},
        })

        content = f.read_text()
        assert "v: 3" in content
        assert "added" not in content
        assert "Original body." in content
