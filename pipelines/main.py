"""Uvicorn entrypoint — OpenAI-compatible API server for Open WebUI Pipelines."""

import logging
import os

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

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
    # Auth check
    expected_key = os.getenv("PIPELINES_API_KEY", "")
    if expected_key:
        token = authorization.replace("Bearer ", "")
        if token != expected_key:
            raise HTTPException(status_code=401, detail="Invalid API key")

    body = await request.json()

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
async def preview_page(doc_id: int, page_num: int):
    """Render a single page of a document as a PNG image.

    Fetches the PDF from paperless-ngx on demand and renders the requested
    page. Used by the agent to show inline previews in Open WebUI when
    text extraction produces poor results.
    """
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


@app.get("/health")
async def health():
    return {"status": "ok"}
