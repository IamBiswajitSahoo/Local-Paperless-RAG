"""Uvicorn entrypoint — OpenAI-compatible API server for Open WebUI Pipelines."""

import hmac
import logging
import os
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse

from agent.context import set_preview_base_url
from preview_auth import verify_preview

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PREVIEW_DPI = int(os.getenv("PREVIEW_DPI", "150"))

app = FastAPI(title="Paperless RAG Pipeline")
pipeline = None


@app.on_event("startup")
async def startup():
    global pipeline
    from pipelines.paperless_rag_pipeline import Pipeline

    pipeline = Pipeline()
    await pipeline.on_startup()
    logger.info("Pipeline server ready on port 9099")


@app.on_event("shutdown")
async def shutdown():
    if pipeline:
        await pipeline.on_shutdown()


@app.get("/v1/models")
async def list_models():
    """Model discovery endpoint — Open WebUI calls this to find available models."""
    return {
        "data": [
            {
                "id": "paperless-rag",
                "name": "Paperless RAG",
                "object": "model",
                "owned_by": "local",
            }
        ]
    }


@app.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    authorization: str = Header(default=""),
):
    """OpenAI-compatible chat completions endpoint with SSE streaming."""
    # Auth check — an unset key rejects every request rather than disabling auth
    expected_key = os.getenv("PIPELINES_API_KEY", "")
    token = authorization.removeprefix("Bearer ")
    if not expected_key or not hmac.compare_digest(token.encode(), expected_key.encode()):
        raise HTTPException(status_code=401, detail="Invalid API key")

    body = await request.json()

    # Derive the externally-reachable base URL for preview images so they
    # resolve correctly regardless of whether the user is on LAN or WAN.
    _set_preview_url_from_request(request)

    # Inject chat_id from Open WebUI header (requires ENABLE_FORWARD_USER_INFO_HEADERS=true)
    if not body.get("chat_id"):
        header_chat_id = request.headers.get("X-OpenWebUI-Chat-Id")
        if header_chat_id:
            body["chat_id"] = header_chat_id

    return StreamingResponse(
        pipeline.pipe(body),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/preview/{doc_id}/{page_num}")
async def preview_page(doc_id: int, page_num: int, expires: int = 0, sig: str = ""):
    """Render a single page of a document as a PNG image.

    Fetches the PDF from paperless-ngx on demand and renders the requested
    page. Used by the agent to show inline previews in Open WebUI when
    text extraction produces poor results. Requires a signed, unexpired URL
    (see preview_auth).
    """
    if not verify_preview(doc_id, page_num, expires, sig):
        raise HTTPException(status_code=403, detail="Invalid or expired preview link")

    import fitz  # PyMuPDF
    from paperless.client import PaperlessClient, PaperlessClientError

    client = PaperlessClient(
        base_url=os.getenv("PAPERLESS_URL", ""),
        api_token=os.getenv("PAPERLESS_TOKEN", ""),
    )
    try:
        pdf_bytes = await client.download_document(doc_id, original=True)
    except PaperlessClientError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))
    finally:
        await client.close()

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    if page_num < 0 or page_num >= len(doc):
        doc.close()
        raise HTTPException(status_code=404, detail=f"Page {page_num} not found (document has {len(doc)} pages)")

    page = doc[page_num]
    pix = page.get_pixmap(dpi=PREVIEW_DPI)
    png_bytes = pix.tobytes(output="png")
    doc.close()

    return Response(content=png_bytes, media_type="image/png")


_STATIC_DIR = Path(__file__).parent / "static"


@app.get("/", response_class=HTMLResponse)
async def root():
    """Landing page for the pipelines server."""
    return (_STATIC_DIR / "index.html").read_text()


@app.get("/health")
async def health():
    return {"status": "ok"}


def _set_preview_url_from_request(request: Request) -> None:
    """Derive the preview base URL from the incoming request headers.

    When the pipelines server is directly behind a reverse proxy, the proxy
    sets X-Forwarded-Proto/Host headers reflecting the user's actual URL.
    This lets preview image URLs resolve correctly on both LAN and WAN.

    When Open WebUI is the intermediary (not behind a reverse proxy), these
    headers won't carry the user's browser origin — in that case, set
    PIPELINES_URL to the externally reachable URL of the pipelines server.
    """
    # Reverse-proxy headers (useful when pipelines is directly behind a proxy)
    fwd_proto = request.headers.get("x-forwarded-proto")
    fwd_host = request.headers.get("x-forwarded-host")
    if fwd_proto and fwd_host:
        set_preview_base_url(f"{fwd_proto}://{fwd_host}")
        return

    # Otherwise fall through to PIPELINES_URL env var (handled by get_preview_base_url)
