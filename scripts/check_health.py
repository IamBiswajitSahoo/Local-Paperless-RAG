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
    "LiteParse": {
        "url": os.getenv("LITEPARSE_URL", "http://localhost:8200"),
        "endpoint": "/health",
    },
    "Crawl4AI": {
        "url": os.getenv("CRAWL4AI_URL", "http://localhost:11235"),
        "endpoint": "/health",
        "optional": True,
    },
    "Postgres": {
        "dsn": os.getenv("POSTGRES_DSN", "postgresql+asyncpg://rag:secret@localhost:5432/ragdb"),
    },
}


async def check_http(name: str, config: dict) -> bool:
    url = config["url"].rstrip("/") + config["endpoint"]
    headers = config.get("headers", {})
    optional = config.get("optional", False)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code < 400:
                print(f"  [OK]   {name} — {url}")
                return True
            else:
                label = "WARN" if optional else "FAIL"
                print(f"  [{label}] {name} — {url} (HTTP {resp.status_code})")
                return optional
    except Exception as e:
        label = "WARN" if optional else "FAIL"
        print(f"  [{label}] {name} — {url} ({e})")
        return optional


async def check_postgres(name: str, config: dict) -> bool:
    dsn = config["dsn"]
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


async def check_ollama_model() -> None:
    url = os.getenv("OLLAMA_URL", "http://localhost:11434")
    model = os.getenv("LLM_MODEL", "gpt-oss:20b")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{url}/api/tags")
            resp.raise_for_status()
            available = {m["name"] for m in resp.json().get("models", [])}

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
    await check_ollama_model()

    print()
    if all(results):
        print("All services reachable.")
    else:
        print("Some services are unreachable. Check your .env configuration.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
