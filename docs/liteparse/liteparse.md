<!-- Cache of LiteParse documentation. Grow lazily — fetch on miss, append section, never overwrite. -->

# LiteParse Documentation Cache

## Installation

- Local-first, no API key needed. Requires Node 18+.
- Repo: `github.com/run-llama/liteparse`
- Source: <https://developers.llamaindex.ai/llamaparse/>

### NPM (global — required even for Python usage)

```bash
npm i -g @llamaindex/liteparse
```

### Homebrew (macOS/Linux)

```bash
brew tap run-llama/liteparse
brew install llamaindex-liteparse
```

### Python package (wraps the Node CLI)

```bash
pip install liteparse
```

Both the Node CLI and the Python package are needed. The Python package shells out to the `lit` binary.

- Source: <https://developers.llamaindex.ai/liteparse/getting_started/>

## CLI usage

```bash
# Basic parse — outputs text to terminal
lit parse document.pdf

# Save to file
lit parse document.pdf -o output.txt

# JSON output with spatial/bbox data
lit parse document.pdf --format json -o output.json

# Batch processing
lit batch-parse ./pdfs ./outputs

# Page screenshots
lit screenshot document.pdf -o ./screenshots

# With custom OCR server
lit parse document.pdf --ocr-server-url http://localhost:8829/ocr

# Specific OCR language (ISO 639-3)
lit parse document.pdf --ocr-language fra

# Disable OCR for digital-only PDFs
lit parse document.pdf --no-ocr

# Control parallel OCR workers
lit parse document.pdf --num-workers 4

# Target specific pages
lit parse document.pdf --target-pages 1-10

# Password-protected PDF
lit parse document.pdf --password secret
```

- Source: <https://developers.llamaindex.ai/liteparse/getting_started/>

## Python API

```python
from liteparse import LiteParse

# Basic parsing
parser = LiteParse()
result = parser.parse("document.pdf")
print(result.text)           # full markdown
for page in result.pages:
    print(f"Page {page.pageNum}: {len(page.textItems)} text items")

# With configuration
result = parser.parse(
    "document.pdf",
    ocr_enabled=True,
    ocr_server_url="http://localhost:8829/ocr",
    ocr_language="fra",
    dpi=300,
    target_pages="1-5",
    password="secret",
)

# Batch processing
result = parser.batch_parse(
    input_dir="./documents",
    output_dir="./output",
    recursive=True,
    extension_filter=".pdf",
)
```

- Source: <https://developers.llamaindex.ai/liteparse/guides/library-usage/>

## TypeScript API

```typescript
import { LiteParse } from "@llamaindex/liteparse";

const parser = new LiteParse({
  ocrEnabled: true,
  ocrServerUrl: "http://localhost:8828/ocr",
  ocrLanguage: "fra",
  dpi: 300,
  outputFormat: "json",   // "text" | "json"
  targetPages: "1-10",
  password: "secret",
});

const result = await parser.parse("document.pdf");
console.log(result.text);

// JSON mode: per-page bounding boxes
for (const page of result.json?.pages || []) {
  for (const item of page.textItems) {
    console.log(`[${item.x}, ${item.y}] → [${item.x + item.width}, ${item.y + item.height}] ${item.text}`);
  }
}

// Screenshots
const screenshots = await parser.screenshot("document.pdf");
for (const shot of screenshots) {
  console.log(`Page ${shot.pageNum}: ${shot.width}x${shot.height}`);
}
```

- Source: <https://developers.llamaindex.ai/liteparse/guides/library-usage/>

## Parse API

- LlamaParse (cloud) offers Parse, Extract, Classify, Split, Sheets, Index products.
- LiteParse (local) targets fast parsing of text-dense PDFs/docs.
- Output: clean LLM-ready markdown. Extract product can output structured JSON via custom schemas.
- `expand=["markdown"]` for markdown output from Parse.

## OCR backend config

- **Auto-detection built in:** LiteParse applies OCR selectively — only on embedded images or pages where native text extraction finds no text. No manual classify step needed.
- **Default:** Tesseract.js (bundled, auto-downloads models on first use).
- Three backends: Tesseract.js (built-in, zero setup), EasyOCR (`ocr/easyocr/`), PaddleOCR (`ocr/paddleocr/`).
- Pre-built OCR servers ship in the repo under `ocr/`. Clone and run.
- CLI flag: `--ocr-server-url http://localhost:8829/ocr`
- Python: `parser.parse("doc.pdf", ocr_server_url="http://localhost:8829/ocr")`
- TypeScript: `new LiteParse({ ocrServerUrl: 'http://localhost:8829/ocr', ocrLanguage: 'en' })`
- Any server implementing the OCR API contract works as a custom backend.
- Disable OCR: `--no-ocr` flag or `ocr_enabled=False` in Python.
- Language: ISO 639-3 codes (`fra`, `deu`, `jpn`). CLI: `--ocr-language fra`.
- Parallel workers: `--num-workers N` to match OCR server capacity.
- PaddleOCR server port: 8829. EasyOCR port: 8828.
- No pre-built Docker images — clone repo, run with uv.

### OCR API contract

Custom OCR servers must implement:

- **Endpoint:** `POST /ocr`
- **Input:** multipart form data — `file` (binary image) + optional `language` (ISO 639-1)
- **Response:** `{ "results": [{ "text": str, "bbox": [x1, y1, x2, y2], "confidence": float }] }`

Our `services/liteparse-paddleocr/` service implements this contract.

- Source: <https://developers.llamaindex.ai/liteparse/guides/ocr/>

## Output schema

- Primary output is markdown — layout-aware, preserves headings, tables, charts.
- `result.text` — full document markdown.
- `result.pages` — per-page list with `pageNum` and `textItems`.
- JSON mode (`outputFormat: "json"`) adds bounding boxes: `textItems[].{x, y, width, height, text}`.
- Extract product can match custom JSON schemas.

## Image handling

- Charts, tables, embedded visuals are processed.
- Specific inline image representation (base64 vs extracted files) not documented on quickstart page.

## Errors & limits

- No size/page limits documented on quickstart page.
- OCR timeout per image depends on backend and hardware.
