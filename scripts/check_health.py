"""Verify all external services are reachable before starting the agent.

Usage: uv run python scripts/check_health.py
"""

import asyncio
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()

SERVICES = {
    "Ollama": {
        "url": os.getenv("OLLAMA_URL", "http://localhost:11434"),
        "endpoint": "/api/tags",
    },
    "Paperless-ngx": {
        "url": os.getenv("PAPERLESS_URL", "http://localhost:8000"),
        "endpoint": "/api/",
        "headers": {"Authorization": f"Token {os.getenv('PAPERLESS_TOKEN', '')}"},
    },
    "Postgres": {
        "dsn": os.getenv("POSTGRES_DSN", "postgresql+asyncpg://rag:secret@localhost:5432/ragdb"),
    },
}


async def check_http(name: str, config: dict) -> bool:
    url = config["url"].rstrip("/") + config["endpoint"]
    headers = config.get("headers", {})
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code < 400:
                print(f"  [OK]   {name} — {url}")
                return True
            else:
                print(f"  [FAIL] {name} — {url} (HTTP {resp.status_code})")
                return False
    except Exception as e:
        print(f"  [FAIL] {name} — {url} ({e})")
        return False


async def check_postgres(name: str, config: dict) -> bool:
    dsn = config["dsn"]
    # Convert asyncpg DSN to raw postgres format for connection test
    raw_dsn = dsn.replace("postgresql+asyncpg://", "postgresql://")
    try:
        import asyncpg

        conn = await asyncpg.connect(raw_dsn, timeout=10)
        version = await conn.fetchval("SELECT version()")
        await conn.close()
        print(f"  [OK]   {name} — {version[:50]}...")
        return True
    except Exception as e:
        print(f"  [FAIL] {name} — {raw_dsn} ({e})")
        return False


async def check_ollama_models() -> None:
    """Check that required models are available in Ollama."""
    url = os.getenv("OLLAMA_URL", "http://localhost:11434")
    required_models = [
        os.getenv("LLM_MODEL", "gpt-oss:20b"),
        os.getenv("EMBED_MODEL", "nomic-embed-text"),
    ]
    vision_model = os.getenv("VISION_MODEL", "llava:13b")
    if os.getenv("VISION_LLM_ENABLED", "true").lower() == "true":
        required_models.append(vision_model)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{url}/api/tags")
            resp.raise_for_status()
            available = {m["name"] for m in resp.json().get("models", [])}

        for model in required_models:
            if model in available:
                print(f"  [OK]   Model: {model}")
            else:
                print(f"  [WARN] Model: {model} — not found (run: ollama pull {model})")
    except Exception:
        print("  [SKIP] Could not check Ollama models")


async def main() -> None:
    print("Checking service health...\n")
    results = []

    for name, config in SERVICES.items():
        if "dsn" in config:
            ok = await check_postgres(name, config)
        else:
            ok = await check_http(name, config)
        results.append(ok)

    print()
    await check_ollama_models()

    print()
    if all(results):
        print("All services reachable.")
    else:
        print("Some services are unreachable. Check your .env configuration.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
