# -- Base image with CUDA 12.6 for RTX 3060 on TrueNAS --
FROM python:3.12-slim AS base

# OpenCV and PaddleOCR require these system libraries
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 && \
    rm -rf /var/lib/apt/lists/*

# Install uv for fast dependency resolution
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# -- Dependency layer (cached unless pyproject.toml or uv.lock change) --
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Override CPU paddlepaddle with GPU variant for CUDA 12.6
RUN uv pip install paddlepaddle-gpu \
    --index-url https://www.paddlepaddle.org.cn/packages/stable/cu126/

# -- App layer (only rebuilds when main.py changes) --
COPY main.py .

# Skip slow model-hoster connectivity check on startup
ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

EXPOSE 8100

# Run the FastAPI server
CMD ["uv", "run", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8100"]
