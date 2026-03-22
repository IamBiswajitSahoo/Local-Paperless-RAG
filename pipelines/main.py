"""Uvicorn entrypoint — OpenAI-compatible API server for Open WebUI Pipelines."""

import logging
import os

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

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

    return StreamingResponse(
        pipeline.pipe(body),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/health")
async def health():
    return {"status": "ok"}
