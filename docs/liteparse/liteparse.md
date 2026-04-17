<!-- Cache of LiteParse documentation. Grow lazily — fetch on miss, append section, never overwrite. -->

# LiteParse Documentation Cache

## Installation

- Local-first, no API key needed. Requires Node 18+.
- Repo: `github.com/run-llama/liteparse`
- CLI: `lit parse document.pdf`
- Source: <https://developers.llamaindex.ai/llamaparse/>

## Parse API

- LlamaParse (cloud) offers Parse, Extract, Classify, Split, Sheets, Index products.
- LiteParse (local) targets fast parsing of text-dense PDFs/docs.
- Output: clean LLM-ready markdown. Extract product can output structured JSON via custom schemas.
- `expand=["markdown"]` for markdown output from Parse.

## OCR backend config

- Three backends: Tesseract.js (built-in, zero setup), EasyOCR (`ocr/easyocr/`), PaddleOCR (`ocr/paddleocr/`).
- Pre-built OCR servers ship in the repo under `ocr/`. Clone and run.
- CLI flag: `--ocr-server-url http://localhost:8829/ocr`
- Code: `new LiteParse({ ocrServerUrl: 'http://localhost:8829/ocr', ocrLanguage: 'en' })`
- Any server implementing the OCR API contract works as a custom backend.
- OCR API contract: `POST /ocr`, multipart `file` (binary) + optional `language` (ISO 639-1). Response: `{ results: [{ text, bbox: [x1,y1,x2,y2], confidence }] }`.
- PaddleOCR server port: 8829. EasyOCR port: 8828.
- No pre-built Docker images — clone repo, run with uv.
- Source: <https://developers.llamaindex.ai/liteparse/guides/ocr/>

## Output schema

- Primary output is markdown — layout-aware, preserves headings, tables, charts.
- Extract product can match custom JSON schemas.
- Described as "clean LLM-ready text."

## Image handling

- Charts, tables, embedded visuals are processed.
- Specific inline image representation (base64 vs extracted files) not documented on quickstart page.

## Errors & limits

- No size/page limits documented on quickstart page.
- OCR timeout per image depends on backend and hardware.
