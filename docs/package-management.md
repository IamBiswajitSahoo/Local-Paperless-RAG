# Package Management

- Uses **uv** with workspace members — run `uv add <pkg>`, `uv sync` to install
- All deps in `pyproject.toml`, lockfile in `uv.lock`
- Python 3.12, root venv at `.venv/`
- Service venvs: `services/<name>/.venv/` (use `uv sync --active` or `--package <name>`)
- **Do NOT create a `requirements.txt`** — Dockerfiles use `uv sync --frozen`
