# Known Bugs & Patterns

Bugs fixed during development — keep these patterns to avoid regressions.

- **asyncpg can't execute multiple SQL statements** — migration runner splits on `;` after stripping comments
- **pg_insert with ORM class silently fails** — always use `Model.__table__` for Core inserts with `on_conflict_do_update`
- **ReAct loop max iterations** — `MAIN_MAX_ITERATIONS = 10` in `agent/graph.py`, scoped to main agent tool calls only (subgraph calls don't count)
- **uv workspace name collision** — service project names must differ from their dependencies (e.g., `paddleocr-service` not `paddleocr`)
- **uv targets wrong venv** — use `--active` flag when running from a service directory with its own venv
- **datetime.utcnow deprecated** — use `datetime.now(UTC)` from `datetime` module
