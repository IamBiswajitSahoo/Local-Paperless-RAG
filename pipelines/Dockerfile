FROM python:3.12-slim

# System deps for pdf2image (poppler) and PaddleOCR
RUN apt-get update && apt-get install -y --no-install-recommends \
    poppler-utils \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Copy dependency files from repo root and install
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Copy application code
COPY pipelines/ .

EXPOSE 9099

CMD ["uv", "run", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "9099"]
