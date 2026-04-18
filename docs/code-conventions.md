# Code Conventions

- All async — `async/await` throughout, `AsyncSession` for DB, `httpx.AsyncClient` for HTTP
- Pydantic v2 syntax (`model_config`, no `class Config`)
- LangGraph state updates return partial dicts — never mutate state in place
- Shared LLM factory in `agent/llm.py` — never construct ChatOllama directly in nodes
- SSE streaming format: `data: {"choices":[{"delta":{"content":"token"}}]}\n\n`
- Vault files use YAML frontmatter + markdown body + `[[wikilink]]` syntax
