# PaddleOCR HTTP Service Contract

## Overview

Standalone FastAPI service wrapping PaddleOCR PPStructureV3 for structured document OCR.
Runs on TrueNAS (RTX 3060) as a GPU-accelerated Docker container. The main RAG pipeline
calls this service when processing scanned or mixed PDFs.

## Endpoints

### `GET /health`

Returns service status and whether the OCR engine is loaded.

**Response:**

```json
{ "status": "ok", "engine_loaded": true }
```

### `POST /ocr`

Accepts an image file, returns structured text extraction.

**Request:** `multipart/form-data` with `file` field (PNG, JPG, or TIFF).

**Response:**

```json
{
  "text": "# Heading\n\nParagraph content...\n\n| Col1 | Col2 |\n|---|---|\n| a | b |",
  "texts": ["Heading", "Paragraph content...", "Col1", "Col2", "a", "b"]
}
```

- `text` — structured markdown (tables converted from HTML, paragraphs preserved)
- `texts` — flat list of raw OCR strings

**Timeout:** 60s per image. Large scanned pages may take 10-20s on GPU.

## Connection

| Setting | Dev (Mac) | Production (TrueNAS) |
|---|---|---|
| URL | `http://localhost:8100` | `http://<truenas-ip>:8100` |
| GPU | CPU fallback | RTX 3060 (CUDA 12.6) |
| Memory | ~2GB model load | ~2GB VRAM |

**Env var:** `PADDLEOCR_URL` in the main project's `.env`.

## Deployment

```bash
# Build
docker build -t paddleocr-service services/paddleocr/

# Run on TrueNAS with GPU
docker run --gpus all -p 8100:8100 paddleocr-service

# Local dev (CPU)
cd services/paddleocr && make run
```
