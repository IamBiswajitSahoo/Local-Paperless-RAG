# LiteParse Service

FastAPI HTTP service wrapping LiteParse for PDF-to-markdown extraction.

## Service Contract

### `POST /parse`

Multipart form upload. Parses a PDF and returns structured markdown.

**Form fields:**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `file` | binary | required | PDF file upload |
| `ocr_enabled` | bool | `true` | Enable OCR for scanned pages |
| `ocr_language` | string | `eng` | OCR language (ISO 639-3) |
| `dpi` | int | `200` | DPI for page rendering |
| `target_pages` | string | all | Page range (e.g. `"1-5"`) |

**Response:**

```json
{
  "text": "# Full document markdown...",
  "pages": [
    {"page_num": 1, "text": "Page 1 content..."},
    {"page_num": 2, "text": "Page 2 content..."}
  ],
  "page_count": 2,
  "method": "liteparse+paddleocr"
}
```

### `GET /health`

```json
{
  "status": "healthy",
  "parse_backend": "liteparse",
  "ocr_url": "http://192.168.29.3:8100/ocr"
}
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `PADDLEOCR_URL` | (empty) | PaddleOCR service URL for scanned page OCR |
| `LITEPARSE_PORT` | `8200` | Port to listen on |
| `LITEPARSE_DPI` | `200` | Default DPI for page rendering |
| `LITEPARSE_LANGUAGE` | `eng` | Default OCR language |

## Run locally

```bash
# Install Node CLI (required — Python package wraps it)
npm install -g @llamaindex/liteparse

# Install Python deps
uv sync

# Start service
PADDLEOCR_URL=http://192.168.29.3:8100/ocr uv run python server.py
```

## Run with Docker

```bash
docker build -t liteparse-service .
docker run -p 8200:8200 \
  -e PADDLEOCR_URL=http://192.168.29.3:8100/ocr \
  liteparse-service
```

## Test

```bash
curl -F "file=@document.pdf" http://localhost:8200/parse
curl http://localhost:8200/health
```
