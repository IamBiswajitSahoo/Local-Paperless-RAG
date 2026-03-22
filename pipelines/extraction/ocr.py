"""PaddleOCR service — adapted from LocalRAG PaddleOCRService.

Instantiate once at startup (model loading is ~2GB).
Handles GPU/CPU auto-detection via paddle.device.
"""

import asyncio
import logging
from typing import Any, Literal

from markdownify import markdownify as md

logger = logging.getLogger(__name__)


class PaddleOCRFormatter:
    """Formats PaddleOCR PPStructureV3 output into different representations."""

    @staticmethod
    def to_markdown(ocr_result: list[dict[str, Any]]) -> str:
        if not ocr_result:
            return ""

        result = ocr_result[0]
        md_lines = []

        # Tables (HTML -> Markdown)
        for table in result.get("table_res_list", []):
            html = table.get("pred_html")
            if html:
                md_lines.append(md(html, strip=["html", "body"]))

        # Parsing results (already markdown)
        for parsing in result.get("parsing_res_list", []):
            content = parsing.get("content") if isinstance(parsing, dict) else getattr(parsing, "content", None)
            if content:
                md_lines.append(content)

        # Fallback: plain OCR text
        if not md_lines:
            texts = result.get("overall_ocr_res", {}).get("rec_texts", [])
            if texts:
                md_lines.append("\n".join(texts))

        return "\n\n".join(md_lines)

    @staticmethod
    def extract_texts(ocr_result: list[dict[str, Any]]) -> list[str]:
        if not ocr_result:
            return []
        return ocr_result[0].get("overall_ocr_res", {}).get("rec_texts", [])


class PaddleOCRService:
    """
    PaddleOCR service using PPStructureV3 for structured document extraction.

    Instantiate ONCE at startup — model loading is expensive (~2GB, several seconds).
    """

    def __init__(self, lang: str = "en"):
        import paddle
        from paddleocr import PPStructureV3

        use_gpu = paddle.device.is_compiled_with_cuda() and paddle.device.get_device().startswith("gpu")

        self.ocr = PPStructureV3(
            use_doc_unwarping=False,
            use_doc_orientation_classify=False,
            device="gpu" if use_gpu else "cpu",
            lang=lang,
        )
        logger.info("PaddleOCR initialized — GPU: %s, Lang: %s, Device: %s", use_gpu, lang, paddle.device.get_device())

    def extract_sync(
        self,
        image_path: str,
        output: Literal["markdown", "texts"] = "markdown",
    ) -> str | list[str]:
        """Run OCR on an image file (synchronous — run in executor for async)."""
        result = self.ocr.predict(input=image_path)

        if output == "markdown":
            return PaddleOCRFormatter.to_markdown(result)
        if output == "texts":
            return PaddleOCRFormatter.extract_texts(result)

        raise ValueError(f"Unsupported output type: {output}")

    async def extract(
        self,
        image_path: str,
        output: Literal["markdown", "texts"] = "markdown",
    ) -> str | list[str]:
        """Async wrapper — runs OCR in a thread executor."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.extract_sync, image_path, output)


# Module-level singleton — set at startup via init_ocr()
_ocr_instance: PaddleOCRService | None = None


def init_ocr(lang: str = "en") -> PaddleOCRService:
    """Initialize the global PaddleOCR singleton. Call once at startup."""
    global _ocr_instance
    _ocr_instance = PaddleOCRService(lang=lang)
    return _ocr_instance


def get_ocr() -> PaddleOCRService:
    """Get the global PaddleOCR instance."""
    if _ocr_instance is None:
        raise RuntimeError("PaddleOCR not initialized. Call init_ocr() at startup.")
    return _ocr_instance
