"""Tests for signed preview links and fail-closed chat authentication."""

from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlsplit

import fitz
import pytest
from fastapi.testclient import TestClient

import main
import paperless.client
from agent.tools.paperless_tools import PreviewDocument
from preview_auth import sign_preview, verify_preview


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv("PREVIEW_SECRET", "test-secret")


@pytest.fixture
def client():
    # Not used as a context manager, so the startup hook (Postgres) never runs.
    return TestClient(main.app)


@pytest.fixture
def paperless_mock(monkeypatch):
    """Serve a two-page PDF in place of a real Paperless download."""
    doc = fitz.open()
    doc.new_page()
    doc.new_page()
    mock = MagicMock()
    mock.download_document = AsyncMock(return_value=doc.tobytes())
    mock.close = AsyncMock()
    monkeypatch.setattr(paperless.client, "PaperlessClient", lambda **_: mock)
    return mock


class TestPreviewRoute:
    def test_valid_link(self, client, paperless_mock):
        r = client.get(f"/preview/7/1?{sign_preview(7, 1)}")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"

    @pytest.mark.parametrize("path", ["/preview/7/0", "/preview/8/1"])
    def test_link_for_another_page_or_document(self, client, paperless_mock, path):
        assert client.get(f"{path}?{sign_preview(7, 1)}").status_code == 403
        paperless_mock.download_document.assert_not_called()

    def test_expired_link(self, client, paperless_mock):
        assert client.get(f"/preview/7/1?{sign_preview(7, 1, ttl=-10)}").status_code == 403
        paperless_mock.download_document.assert_not_called()

    def test_extended_expiry(self, client, paperless_mock):
        q = parse_qs(sign_preview(7, 1))
        later = int(q["expires"][0]) + 9999
        r = client.get(f"/preview/7/1?expires={later}&sig={q['sig'][0]}")
        assert r.status_code == 403

    def test_missing_signature(self, client, paperless_mock):
        expires = parse_qs(sign_preview(7, 1))["expires"][0]
        assert client.get("/preview/7/1").status_code == 403
        assert client.get(f"/preview/7/1?expires={expires}").status_code == 403
        paperless_mock.download_document.assert_not_called()


@pytest.mark.parametrize("value", [None, ""])
def test_unset_secret_is_an_error(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("PREVIEW_SECRET")
    else:
        monkeypatch.setenv("PREVIEW_SECRET", value)
    with pytest.raises(RuntimeError):
        sign_preview(7, 1)
    with pytest.raises(RuntimeError):
        verify_preview(7, 1, 2**40, "x")


@pytest.mark.asyncio
async def test_preview_tool_returns_a_link_the_route_accepts(client, paperless_mock):
    result = await PreviewDocument.ainvoke({"doc_id": 7, "page_num": 1})
    assert result["url"] in result["markdown"]
    parts = urlsplit(result["url"])
    assert client.get(f"{parts.path}?{parts.query}").status_code == 200


class TestChatAuth:
    @pytest.mark.parametrize(
        ("key", "header"),
        [("", ""), ("", "Bearer "), ("right", ""), ("right", "Bearer wrong")],
    )
    def test_rejected(self, client, monkeypatch, key, header):
        monkeypatch.setenv("PIPELINES_API_KEY", key)
        r = client.post("/v1/chat/completions", json={}, headers={"Authorization": header})
        assert r.status_code == 401

    def test_accepted(self, client, monkeypatch):
        async def pipe(_body):
            yield "data: [DONE]\n\n"

        monkeypatch.setenv("PIPELINES_API_KEY", "right")
        monkeypatch.setattr(main, "pipeline", MagicMock(pipe=pipe))
        r = client.post(
            "/v1/chat/completions", json={}, headers={"Authorization": "Bearer right"}
        )
        assert r.status_code == 200
