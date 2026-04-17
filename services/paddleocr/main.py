import asyncio
import logging
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, UploadFile
from paddleocr import PPStructureV3

logger = logging.getLogger(__name__)
ocr_engine: PPStructureV3 | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global ocr_engine
    import paddle

    use_gpu = paddle.device.is_compiled_with_cuda()
    device = "gpu" if use_gpu else "cpu"

    ocr_engine = PPStructureV3(
        use_doc_unwarping=False, use_doc_orientation_classify=False, device=device
    )

    logger.info("PaddleOCR Initialized - device: %s", device)

    yield
    ocr_engine = None


# Initialize the FastAPI servcie with the lifespan
app = FastAPI(title="PaddleOCR Service", lifespan=lifespan)


# Helper methods
def _format_markdown(ocr_result: list[dict]) -> str:
    if not ocr_result:
        return ""

    from markdownify import markdownify as md

    result = ocr_result[0]
    lines = []

    # 1. Check for any tabular contents
    for table in result.get("table_res_list", []):
        html = table.get("pred_html")
        if html:
            lines.append(md(html, strip=["html", "body"]))

    # 2. Check for texts, paragraphs, contents
    for parsing in result.get("parsing_res_list", []):
        content = (
            parsing.get("content")
            if isinstance(parsing, dict)
            else getattr(parsing, "content", None)
        )
        if content:
            lines.append(content)

    if not lines:
        texts = result.get("overall_ocr_res", {}).get("rec_texts", [])
        if texts:
            lines.append("\n".join(texts))

    return "\n\n".join(lines)


# Endpoints
@app.get("/health")
async def health():
    return {"status": "ok", "engine_loaded": ocr_engine is not None}


@app.post("/ocr")
async def ocr(file: UploadFile = File(...)):
    if ocr_engine is None:
        return {"error": "OCR engine not loaded"}, 503

    suffix = Path(file.filename or "image.png").suffix
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(await file.read())
        tmp.flush()

        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, ocr_engine.predict, tmp.name)

    markdown = _format_markdown(result)
    texts = result[0].get("overall_ocr_res", {}).get("rec_texts", []) if result else []

    return {"text": markdown, "texts": texts}
