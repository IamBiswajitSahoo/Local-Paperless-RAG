"""Vision LLM image descriptions via Ollama (LLaVA / qwen2-vl)."""

import base64
import logging
import os

import httpx

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
VISION_MODEL = os.getenv("VISION_MODEL", "llava:13b")
VISION_LLM_ENABLED = os.getenv("VISION_LLM_ENABLED", "true").lower() == "true"

VISION_PROMPT = (
    "Describe this image in detail for document retrieval purposes. "
    "Focus on: labels, part numbers, measurements, warning symbols, "
    "text visible in the image, table contents, diagram elements, "
    "and any other information that would help answer questions about this document. "
    "Be concise but thorough."
)


async def describe_image(image_bytes: bytes) -> str:
    """Send an image to the vision LLM and get a text description.

    Args:
        image_bytes: PNG image bytes.

    Returns:
        Text description of the image, or empty string if vision is disabled.
    """
    if not VISION_LLM_ENABLED:
        return ""

    b64_image = base64.b64encode(image_bytes).decode("utf-8")

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model": VISION_MODEL,
                "prompt": VISION_PROMPT,
                "images": [b64_image],
                "stream": False,
            },
        )
        resp.raise_for_status()
        return resp.json().get("response", "")


async def describe_images(images: list[bytes]) -> list[str]:
    """Describe multiple images sequentially (vision models are typically single-request)."""
    descriptions = []
    for i, img_bytes in enumerate(images):
        try:
            desc = await describe_image(img_bytes)
            descriptions.append(desc)
        except Exception:
            logger.warning("Failed to describe image %d", i)
            descriptions.append("")
    return descriptions
