# -- Base image with system deps for OpenCV + PaddleOCR --
FROM ghcr.io/astral-sh/uv:python3.12-trixie

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 libglib2.0-0 libsm6 libxext6 libxrender-dev libgl1 && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# -- Dependency layer (cached unless pyproject.toml or uv.lock change) --
COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev

# -- Override CPU paddlepaddle with GPU variant for CUDA 12.6 --
RUN uv pip install paddlepaddle-gpu \
    --index-url https://www.paddlepaddle.org.cn/packages/stable/cu126/

# -- App layer --
COPY server.py .

ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

EXPOSE 8829

CMD ["uv", "run", "python3", "server.py"]
