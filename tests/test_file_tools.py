"""Tests for Phase 5A file tools — Read, Write, Edit, Glob, Grep."""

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
_edit = _load_module("agent.tools._edit", _tools_dir / "_edit.py")
_state = _load_module("agent.tools._state", _tools_dir / "_state.py")
_ft = _load_module("agent.tools.file_tools", _tools_dir / "file_tools.py")

validate_vault_path = _vault.validate_vault_path
get_vault_root = _vault.get_vault_root
to_vault_relative = _vault.to_vault_relative

apply_edit = _edit.apply_edit
find_actual_string = _edit.find_actual_string
count_matches = _edit.count_matches

ReadState = _state.ReadState

Read = _ft.Read
Write = _ft.Write
Edit = _ft.Edit
Glob = _ft.Glob
Grep = _ft.Grep
_read_state = _ft._read_state


# ── Vault path utilities ────────────────────────────────────────


class TestValidateVaultPath:
    def test_relative_path(self, vault_dir):
        result = validate_vault_path("wiki/documents/test.md")
        assert result == vault_dir / "wiki" / "documents" / "test.md"

    def test_absolute_path_inside_vault(self, vault_dir):
        abs_path = str(vault_dir / "wiki" / "test.md")
        result = validate_vault_path(abs_path)
        assert result == vault_dir / "wiki" / "test.md"

    def test_escape_rejected(self, vault_dir):
        with pytest.raises(ValueError, match="escapes vault"):
            validate_vault_path("../../etc/passwd")

    def test_absolute_outside_rejected(self, vault_dir):
        with pytest.raises(ValueError, match="escapes vault"):
            validate_vault_path("/etc/passwd")

    def test_dot_dot_in_middle_rejected(self, vault_dir):
        with pytest.raises(ValueError, match="escapes vault"):
            validate_vault_path("wiki/../../outside")

    def test_vault_root_not_set(self):
        os.environ.pop("VAULT_ROOT", None)
        with pytest.raises(RuntimeError, match="VAULT_ROOT"):
            get_vault_root()

    def test_to_vault_relative(self, vault_dir):
        abs_path = vault_dir / "wiki" / "documents" / "test.md"
        assert to_vault_relative(abs_path) == "wiki/documents/test.md"


# ── Edit helpers ────────────────────────────────────────────────


class TestEditHelpers:
    def test_find_actual_string_exact(self):
        assert find_actual_string("hello world", "world") == "world"

    def test_find_actual_string_missing(self):
        assert find_actual_string("hello world", "xyz") is None

    def test_apply_edit_single(self):
        result = apply_edit("aaa bbb aaa", "aaa", "ccc", replace_all=False)
        assert result == "ccc bbb aaa"

    def test_apply_edit_all(self):
        result = apply_edit("aaa bbb aaa", "aaa", "ccc", replace_all=True)
        assert result == "ccc bbb ccc"

    def test_apply_edit_delete_strips_trailing_newline(self):
        result = apply_edit("keep\ndelete\nkeep\n", "delete", "")
        assert result == "keep\nkeep\n"

    def test_count_matches(self):
        assert count_matches("aaa bbb aaa ccc aaa", "aaa") == 3


# ── ReadState ───────────────────────────────────────────────────


class TestReadState:
    def test_record_and_get(self):
        state = ReadState()
        state.record("/tmp/test", 100.0, offset=1, limit=50)
        entry = state.get("/tmp/test")
        assert entry is not None
        assert entry.mtime == 100.0
        assert entry.offset == 1
        assert entry.limit == 50

    def test_was_read(self):
        state = ReadState()
        assert not state.was_read("/tmp/test")
        state.record("/tmp/test", 100.0)
        assert state.was_read("/tmp/test")

    def test_clear(self):
        state = ReadState()
        state.record("/tmp/test", 100.0)
        state.clear("/tmp/test")
        assert not state.was_read("/tmp/test")


# ── Read tool ───────────────────────────────────────────────────


class TestReadTool:
    @pytest.mark.asyncio
    async def test_read_full(self, sample_file, vault_dir):
        result = await Read.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        assert result["total_lines"] > 0
        assert result["start_line"] == 1
        assert "Line 1" in result["content"]

    @pytest.mark.asyncio
    async def test_read_with_offset_limit(self, sample_file, vault_dir):
        result = await Read.ainvoke({"file_path": "wiki/documents/test-doc.md", "offset": 5, "limit": 2})
        assert result["start_line"] == 5
        assert result["line_count"] == 2

    @pytest.mark.asyncio
    async def test_read_nonexistent(self, vault_dir):
        with pytest.raises(Exception, match="not found"):
            await Read.ainvoke({"file_path": "nonexistent.md"})

    @pytest.mark.asyncio
    async def test_read_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await Read.ainvoke({"file_path": "../../etc/passwd"})


# ── Write tool ──────────────────────────────────────────────────


class TestWriteTool:
    @pytest.mark.asyncio
    async def test_write_new_file(self, vault_dir):
        result = await Write.ainvoke({"file_path": "wiki/new-file.md", "content": "hello"})
        assert result["success"] is True
        assert result["type"] == "create"
        assert (vault_dir / "wiki" / "new-file.md").read_text() == "hello"

    @pytest.mark.asyncio
    async def test_write_creates_parent_dirs(self, vault_dir):
        result = await Write.ainvoke({"file_path": "wiki/sub/deep/file.md", "content": "nested"})
        assert result["success"] is True
        assert (vault_dir / "wiki" / "sub" / "deep" / "file.md").read_text() == "nested"

    @pytest.mark.asyncio
    async def test_write_existing_requires_read_first(self, sample_file, vault_dir):
        _read_state.clear(str(sample_file))
        with pytest.raises(Exception, match="not been read"):
            await Write.ainvoke({"file_path": "wiki/documents/test-doc.md", "content": "overwrite"})

    @pytest.mark.asyncio
    async def test_write_after_read(self, sample_file, vault_dir):
        await Read.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        result = await Write.ainvoke({"file_path": "wiki/documents/test-doc.md", "content": "updated"})
        assert result["success"] is True
        assert result["type"] == "update"

    @pytest.mark.asyncio
    async def test_write_stale_rejected(self, sample_file, vault_dir):
        await Read.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        time.sleep(0.05)
        sample_file.write_text("externally modified", encoding="utf-8")
        with pytest.raises(Exception, match="modified since last read"):
            await Write.ainvoke({"file_path": "wiki/documents/test-doc.md", "content": "stale write"})

    @pytest.mark.asyncio
    async def test_write_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await Write.ainvoke({"file_path": "../../outside.md", "content": "bad"})


# ── Edit tool ───────────────────────────────────────────────────


class TestEditTool:
    @pytest.mark.asyncio
    async def test_edit_replace(self, sample_file, vault_dir):
        await Read.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        result = await Edit.ainvoke({
            "file_path": "wiki/documents/test-doc.md",
            "old_string": "Line 1",
            "new_string": "Modified Line 1",
        })
        assert result["success"] is True
        assert "Modified Line 1" in sample_file.read_text()

    @pytest.mark.asyncio
    async def test_edit_no_match(self, sample_file, vault_dir):
        await Read.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        with pytest.raises(Exception, match="not found"):
            await Edit.ainvoke({
                "file_path": "wiki/documents/test-doc.md",
                "old_string": "nonexistent text",
                "new_string": "replacement",
            })

    @pytest.mark.asyncio
    async def test_edit_same_string_rejected(self, sample_file, vault_dir):
        await Read.ainvoke({"file_path": "wiki/documents/test-doc.md"})
        with pytest.raises(Exception, match="identical"):
            await Edit.ainvoke({
                "file_path": "wiki/documents/test-doc.md",
                "old_string": "Line 1",
                "new_string": "Line 1",
            })

    @pytest.mark.asyncio
    async def test_edit_multiple_matches_rejected_without_replace_all(self, vault_dir):
        f = vault_dir / "wiki" / "dup.md"
        f.write_text("aaa bbb aaa", encoding="utf-8")
        await Read.ainvoke({"file_path": "wiki/dup.md"})
        with pytest.raises(Exception, match="occurrences"):
            await Edit.ainvoke({
                "file_path": "wiki/dup.md",
                "old_string": "aaa",
                "new_string": "ccc",
            })

    @pytest.mark.asyncio
    async def test_edit_replace_all(self, vault_dir):
        f = vault_dir / "wiki" / "dup.md"
        f.write_text("aaa bbb aaa", encoding="utf-8")
        await Read.ainvoke({"file_path": "wiki/dup.md"})
        result = await Edit.ainvoke({
            "file_path": "wiki/dup.md",
            "old_string": "aaa",
            "new_string": "ccc",
            "replace_all": True,
        })
        assert result["success"] is True
        assert f.read_text() == "ccc bbb ccc"

    @pytest.mark.asyncio
    async def test_edit_requires_read(self, sample_file, vault_dir):
        _read_state.clear(str(sample_file))
        with pytest.raises(Exception, match="not been read"):
            await Edit.ainvoke({
                "file_path": "wiki/documents/test-doc.md",
                "old_string": "Line 1",
                "new_string": "New",
            })

    @pytest.mark.asyncio
    async def test_edit_create_new_file(self, vault_dir):
        result = await Edit.ainvoke({
            "file_path": "wiki/brand-new.md",
            "old_string": "",
            "new_string": "fresh content",
        })
        assert result["success"] is True
        assert (vault_dir / "wiki" / "brand-new.md").read_text() == "fresh content"

    @pytest.mark.asyncio
    async def test_edit_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await Edit.ainvoke({
                "file_path": "../../etc/passwd",
                "old_string": "root",
                "new_string": "hacked",
            })


# ── Glob tool ───────────────────────────────────────────────────


class TestGlobTool:
    @pytest.mark.asyncio
    async def test_glob_finds_files(self, sample_file, vault_dir):
        result = await Glob.ainvoke({"pattern": "**/*.md"})
        assert result["num_files"] >= 1
        assert any("test-doc.md" in f for f in result["filenames"])

    @pytest.mark.asyncio
    async def test_glob_subdir(self, sample_file, vault_dir):
        result = await Glob.ainvoke({"pattern": "*.md", "path": "wiki/documents"})
        assert result["num_files"] >= 1

    @pytest.mark.asyncio
    async def test_glob_no_matches(self, vault_dir):
        result = await Glob.ainvoke({"pattern": "**/*.xyz"})
        assert result["num_files"] == 0
        assert result["filenames"] == []

    @pytest.mark.asyncio
    async def test_glob_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await Glob.ainvoke({"pattern": "*.md", "path": "../../"})


# ── Grep tool ───────────────────────────────────────────────────


class TestGrepTool:
    @pytest.mark.asyncio
    async def test_grep_files_with_matches(self, sample_file, vault_dir):
        result = await Grep.ainvoke({"pattern": "Line 1"})
        assert result["num_files"] >= 1
        assert any("test-doc.md" in f for f in result["filenames"])

    @pytest.mark.asyncio
    async def test_grep_content_mode(self, sample_file, vault_dir):
        result = await Grep.ainvoke({"pattern": "Line 1", "output_mode": "content"})
        assert "Line 1" in result["content"]
        assert result["num_lines"] >= 1

    @pytest.mark.asyncio
    async def test_grep_count_mode(self, sample_file, vault_dir):
        result = await Grep.ainvoke({"pattern": "Line", "output_mode": "count"})
        assert result["num_matches"] >= 5

    @pytest.mark.asyncio
    async def test_grep_no_matches(self, sample_file, vault_dir):
        result = await Grep.ainvoke({"pattern": "zzzznonexistent"})
        assert result["num_files"] == 0

    @pytest.mark.asyncio
    async def test_grep_with_glob_filter(self, sample_file, vault_dir):
        result = await Grep.ainvoke({"pattern": "Line", "glob": "*.md"})
        assert result["num_files"] >= 1

    @pytest.mark.asyncio
    async def test_grep_case_insensitive(self, sample_file, vault_dir):
        result = await Grep.ainvoke({"pattern": "line 1", "case_insensitive": True})
        assert result["num_files"] >= 1

    @pytest.mark.asyncio
    async def test_grep_path_escape(self, vault_dir):
        with pytest.raises(Exception, match="escapes vault"):
            await Grep.ainvoke({"pattern": "test", "path": "../../"})
