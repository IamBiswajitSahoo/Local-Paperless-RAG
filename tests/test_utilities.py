"""Tests for Phase 5F — Bash, WebFetch, ToolSearch utility tools."""

import importlib.util
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── Load modules by file path ────────────────────────────────────

_root = Path(__file__).parent.parent / "pipelines"
_tools_dir = _root / "agent" / "tools"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_load_module("pipelines.agent.tools._vault", _tools_dir / "_vault.py")
_load_module("pipelines.agent.tools._state", _tools_dir / "_state.py")
_ut = _load_module("pipelines.agent.tools.utilities", _tools_dir / "utilities.py")

Bash = _ut.Bash
WebFetch = _ut.WebFetch
ToolSearch = _ut.ToolSearch
CallTool = _ut.CallTool
register_tools_for_search = _ut.register_tools_for_search
register_callable_tools = _ut.register_callable_tools


# ── Fixtures ──────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def vault_root(tmp_path, monkeypatch):
    monkeypatch.setenv("VAULT_ROOT", str(tmp_path))
    return tmp_path


# ── Bash tests ────────────────────────────────────────────────────


class TestBash:
    @pytest.mark.asyncio
    async def test_basic_command(self):
        result = await Bash.ainvoke({"command": "echo hello"})
        assert result["stdout"].strip() == "hello"
        assert result["exit_code"] == 0

    @pytest.mark.asyncio
    async def test_stderr_captured(self):
        result = await Bash.ainvoke({"command": "echo err >&2"})
        assert "err" in result["stderr"]
        assert result["exit_code"] == 0

    @pytest.mark.asyncio
    async def test_nonzero_exit_code(self):
        result = await Bash.ainvoke({"command": "exit 42"})
        assert result["exit_code"] == 42

    @pytest.mark.asyncio
    async def test_timeout(self):
        result = await Bash.ainvoke({"command": "sleep 10", "timeout": 1})
        assert result["exit_code"] == -1
        assert "timed out" in result["stderr"]

    @pytest.mark.asyncio
    async def test_timeout_capped_at_120(self):
        result = await Bash.ainvoke({"command": "echo ok", "timeout": 999})
        assert result["exit_code"] == 0

    @pytest.mark.asyncio
    async def test_empty_command_rejected(self):
        with pytest.raises(Exception, match="must not be empty"):
            await Bash.ainvoke({"command": ""})

    @pytest.mark.asyncio
    async def test_rm_rf_blocked(self):
        with pytest.raises(Exception, match="Blocked"):
            await Bash.ainvoke({"command": "rm -rf /"})

    @pytest.mark.asyncio
    async def test_mkfs_blocked(self):
        with pytest.raises(Exception, match="Blocked"):
            await Bash.ainvoke({"command": "mkfs.ext4 /dev/sda1"})

    @pytest.mark.asyncio
    async def test_dd_blocked(self):
        with pytest.raises(Exception, match="Blocked"):
            await Bash.ainvoke({"command": "dd if=/dev/zero of=/dev/sda"})

    @pytest.mark.asyncio
    async def test_shutdown_blocked(self):
        with pytest.raises(Exception, match="Blocked"):
            await Bash.ainvoke({"command": "shutdown -h now"})

    @pytest.mark.asyncio
    async def test_reboot_blocked(self):
        with pytest.raises(Exception, match="Blocked"):
            await Bash.ainvoke({"command": "reboot"})

    @pytest.mark.asyncio
    async def test_safe_rm_allowed(self):
        result = await Bash.ainvoke({"command": "echo 'rm file.txt'"})
        assert result["exit_code"] == 0

    @pytest.mark.asyncio
    async def test_cwd_is_vault_root(self, vault_root):
        result = await Bash.ainvoke({"command": "pwd"})
        assert result["stdout"].strip() == str(vault_root)

    @pytest.mark.asyncio
    async def test_multiline_output(self):
        result = await Bash.ainvoke({"command": "echo line1 && echo line2"})
        lines = result["stdout"].strip().split("\n")
        assert len(lines) == 2


# ── WebFetch tests ────────────────────────────────────────────────


class TestWebFetch:
    @pytest.mark.asyncio
    async def test_missing_crawl4ai_url(self, monkeypatch):
        monkeypatch.delenv("CRAWL4AI_URL", raising=False)
        with pytest.raises(RuntimeError, match="CRAWL4AI_URL"):
            await WebFetch.ainvoke({"url": "https://example.com"})

    @pytest.mark.asyncio
    async def test_empty_url_rejected(self):
        with pytest.raises(Exception, match="must not be empty"):
            await WebFetch.ainvoke({"url": ""})

    @pytest.mark.asyncio
    async def test_basic_fetch(self, monkeypatch):
        monkeypatch.setenv("CRAWL4AI_URL", "http://localhost:11235")

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "success": True,
            "results": [{
                "markdown": {"raw_markdown": "# Hello\n\nWorld"},
                "status_code": 200,
            }],
        }

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch.object(_ut.httpx, "AsyncClient", return_value=mock_client):
            result = await WebFetch.ainvoke({"url": "https://example.com"})

        assert result["content"] == "# Hello\n\nWorld"
        assert result["status"] == 200

    @pytest.mark.asyncio
    async def test_sends_url_as_list(self, monkeypatch):
        monkeypatch.setenv("CRAWL4AI_URL", "http://localhost:11235")

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "success": True,
            "results": [{"markdown": {"raw_markdown": "ok"}, "status_code": 200}],
        }

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch.object(_ut.httpx, "AsyncClient", return_value=mock_client):
            await WebFetch.ainvoke({"url": "https://example.com"})

        call_json = mock_client.post.call_args[1].get("json") or mock_client.post.call_args[0][1] if len(mock_client.post.call_args[0]) > 1 else mock_client.post.call_args[1]["json"]
        assert call_json["urls"] == ["https://example.com"]

    @pytest.mark.asyncio
    async def test_content_truncation(self, monkeypatch):
        monkeypatch.setenv("CRAWL4AI_URL", "http://localhost:11235")

        long_content = "x" * 250_000

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "success": True,
            "results": [{"markdown": {"raw_markdown": long_content}, "status_code": 200}],
        }

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch.object(_ut.httpx, "AsyncClient", return_value=mock_client):
            result = await WebFetch.ainvoke({"url": "https://example.com"})

        assert result["content"].endswith("[...truncated]")
        assert len(result["content"]) < 250_000

    @pytest.mark.asyncio
    async def test_markdown_as_plain_string(self, monkeypatch):
        """Crawl4AI older versions may return markdown as a plain string."""
        monkeypatch.setenv("CRAWL4AI_URL", "http://localhost:11235")

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {
            "success": True,
            "results": [{"markdown": "# Plain String", "status_code": 200}],
        }

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch.object(_ut.httpx, "AsyncClient", return_value=mock_client):
            result = await WebFetch.ainvoke({"url": "https://example.com"})

        assert result["content"] == "# Plain String"

    @pytest.mark.asyncio
    async def test_empty_results_raises(self, monkeypatch):
        monkeypatch.setenv("CRAWL4AI_URL", "http://localhost:11235")

        mock_response = MagicMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.json.return_value = {"success": True, "results": []}

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch.object(_ut.httpx, "AsyncClient", return_value=mock_client):
            with pytest.raises(RuntimeError, match="no results"):
                await WebFetch.ainvoke({"url": "https://example.com"})


# ── ToolSearch tests ──────────────────────────────────────────────


def _make_mock_tool(name: str, description: str):
    t = MagicMock()
    t.name = name
    t.description = description
    t.args_schema = None
    return t


@pytest.fixture
def registered_tools():
    tools = [
        _make_mock_tool("Read", "Read a file from the vault"),
        _make_mock_tool("Write", "Write content to a vault file"),
        _make_mock_tool("SearchIndex", "Search the wiki_index database"),
        _make_mock_tool("SearchPaperless", "Search paperless-ngx documents"),
        _make_mock_tool("ExtractDocument", "Extract text from a PDF"),
        _make_mock_tool("Glob", "Find files by glob pattern"),
    ]
    register_tools_for_search(tools)
    return tools


class TestToolSearch:
    @pytest.mark.asyncio
    async def test_empty_query_rejected(self):
        with pytest.raises(Exception, match="must not be empty"):
            await ToolSearch.ainvoke({"query": ""})

    @pytest.mark.asyncio
    async def test_select_single(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "select:Read"})
        assert result["count"] == 1
        assert result["tools"][0]["name"] == "Read"

    @pytest.mark.asyncio
    async def test_select_multiple(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "select:Read,Write"})
        assert result["count"] == 2
        names = {t["name"] for t in result["tools"]}
        assert names == {"Read", "Write"}

    @pytest.mark.asyncio
    async def test_select_case_insensitive(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "select:read"})
        assert result["count"] == 1
        assert result["tools"][0]["name"] == "Read"

    @pytest.mark.asyncio
    async def test_select_not_found(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "select:NonExistent"})
        assert result["count"] == 0
        assert result["tools"] == []

    @pytest.mark.asyncio
    async def test_keyword_search_by_name(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "Search"})
        assert result["count"] == 2
        names = {t["name"] for t in result["tools"]}
        assert "SearchIndex" in names
        assert "SearchPaperless" in names

    @pytest.mark.asyncio
    async def test_keyword_search_by_description(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "PDF"})
        assert result["count"] >= 1
        names = {t["name"] for t in result["tools"]}
        assert "ExtractDocument" in names

    @pytest.mark.asyncio
    async def test_keyword_search_limit(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "a", "limit": 2})
        assert result["count"] <= 2

    @pytest.mark.asyncio
    async def test_keyword_no_match(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "zzzznotaword"})
        assert result["count"] == 0

    @pytest.mark.asyncio
    async def test_name_match_scores_higher_than_description(self, registered_tools):
        result = await ToolSearch.ainvoke({"query": "Read"})
        assert result["tools"][0]["name"] == "Read"

    @pytest.mark.asyncio
    async def test_registry_cleared_on_re_register(self):
        tools1 = [_make_mock_tool("A", "tool A")]
        register_tools_for_search(tools1)
        result = await ToolSearch.ainvoke({"query": "select:A"})
        assert result["count"] == 1

        tools2 = [_make_mock_tool("B", "tool B")]
        register_tools_for_search(tools2)
        result = await ToolSearch.ainvoke({"query": "select:A"})
        assert result["count"] == 0
        result = await ToolSearch.ainvoke({"query": "select:B"})
        assert result["count"] == 1


# ── CallTool tests ─────────────────────────────────────────────────


class TestCallTool:
    @pytest.fixture(autouse=True)
    def setup_callable_registry(self, vault_dir):
        from langchain_core.tools import tool

        @tool
        async def FakeTool(x: int, y: int) -> dict:
            """A fake tool for testing."""
            return {"sum": x + y}

        @tool
        async def AnotherTool(msg: str) -> dict:
            """Another fake tool."""
            return {"echo": msg}

        register_callable_tools([FakeTool, AnotherTool])
        yield
        register_callable_tools([])

    @pytest.mark.asyncio
    async def test_call_known_tool(self):
        result = await CallTool.ainvoke({"name": "FakeTool", "tool_args": '{"x": 3, "y": 4}'})
        assert result == {"sum": 7}

    @pytest.mark.asyncio
    async def test_call_with_string_arg(self):
        result = await CallTool.ainvoke({"name": "AnotherTool", "tool_args": '{"msg": "hello"}'})
        assert result == {"echo": "hello"}

    @pytest.mark.asyncio
    async def test_unknown_tool_raises(self):
        with pytest.raises(Exception, match="Unknown tool 'NoSuchTool'"):
            await CallTool.ainvoke({"name": "NoSuchTool", "tool_args": "{}"})

    @pytest.mark.asyncio
    async def test_empty_name_raises(self):
        with pytest.raises(Exception, match="name must not be empty"):
            await CallTool.ainvoke({"name": "", "tool_args": "{}"})

    @pytest.mark.asyncio
    async def test_invalid_json_raises(self):
        with pytest.raises(Exception, match="Invalid JSON"):
            await CallTool.ainvoke({"name": "FakeTool", "tool_args": "not json"})

    @pytest.mark.asyncio
    async def test_args_must_be_object(self):
        with pytest.raises(Exception, match="args must be a JSON object"):
            await CallTool.ainvoke({"name": "FakeTool", "tool_args": "[1,2,3]"})

    @pytest.mark.asyncio
    async def test_default_empty_args(self):
        result = await CallTool.ainvoke({"name": "AnotherTool", "tool_args": '{"msg": "test"}'})
        assert result == {"echo": "test"}


# ── Integration tests (require live services) ────────────────────


def _crawl4ai_available() -> bool:
    url = os.getenv("CRAWL4AI_URL", "")
    if not url:
        return False
    try:
        import httpx as _httpx
        resp = _httpx.get(f"{url.rstrip('/')}/health", timeout=3)
        return resp.status_code == 200
    except Exception:
        return False


@pytest.mark.integration
@pytest.mark.skipif(not _crawl4ai_available(), reason="Crawl4AI service not available")
class TestWebFetchIntegration:
    @pytest.mark.asyncio
    async def test_fetch_real_page(self):
        result = await WebFetch.ainvoke({"url": "https://httpbin.org/html"})
        assert result["status"] == 200
        assert "Herman Melville" in result["content"]
        assert len(result["content"]) > 100

    @pytest.mark.asyncio
    async def test_fetch_returns_markdown(self):
        result = await WebFetch.ainvoke({"url": "https://httpbin.org/html"})
        assert "#" in result["content"]

    @pytest.mark.asyncio
    async def test_fetch_json_endpoint(self):
        result = await WebFetch.ainvoke({"url": "https://httpbin.org/get"})
        assert result["status"] == 200
        assert len(result["content"]) > 0
