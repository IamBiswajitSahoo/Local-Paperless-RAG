FROM ghcr.io/astral-sh/uv:python3.12-trixie

# -- Node.js 22 LTS (required by @llamaindex/liteparse) --
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates && \
    curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && \
    apt-get install -y --no-install-recommends nodejs && \
    rm -rf /var/lib/apt/lists/*

# -- Install LiteParse Node CLI globally --
RUN npm install -g @llamaindex/liteparse

WORKDIR /app

# -- Python dependency layer (cached unless pyproject.toml changes) --
COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev

# -- App layer --
COPY server.py .

EXPOSE 8200

CMD ["uv", "run", "python3", "server.py"]
