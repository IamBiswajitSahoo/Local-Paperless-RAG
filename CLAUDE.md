# CLAUDE.md — Project Context for Claude Code

## Project Overview

Local RAG agent for **paperless-ngx** with document search, extraction, and Q&A. Documents are stored in an **Obsidian-style 3-layer vault** (`raw/` immutable PDFs, `wiki/` LLM-generated markdown with wikilinks, `schema.md` governing workflows). Orchestrated via **LangGraph** (ReAct loop), thin presence index in **Postgres**, inference via **Ollama** on TrueNAS. Exposed to **Open WebUI** as a selectable model via OpenAI-compatible Pipelines API.

## Current Status — v2 Rewrite

**Plan:** `.claude/v2_plan.md` — follow it. **Tracker:** `.claude/v2_progress_tracker.md` — update it as work completes (check items, add commit hashes). When a change makes any doc in the index below stale, update that doc too.

**Completed:** Phases 1–5 (all tools), 7A–7E (tool-driven routing graph rewrite)
**In progress:** Phase 7F (integration testing), Phase 8 (end-to-end validation)
**Architecture:** `.claude/v2_architecture.md` — graph topology, tool distribution, request flows

## Docs Index

Read these on demand — not everything is needed for every task.

| Topic | File |
|-------|------|
| Architecture (v2) | `.claude/v2_architecture.md` |
| Architecture decisions | `docs/architecture-decisions.md` |
| Code conventions | `docs/code-conventions.md` |
| Known bugs & patterns | `docs/known-bugs.md` |
| Package management (uv) | `docs/package-management.md` |
| PaddleOCR service contract | `docs/paddleocr-service.md` |
| Tool implementation patterns | `docs/tool-patterns.md` |
| LiteParse docs cache | `docs/liteparse/liteparse.md` |
| Running locally / Docker | `.claude/run_instructions.md` |

## LiteParse docs

Local cache at `docs/liteparse/liteparse.md`. Lookup rule:

1. Grep `docs/liteparse/liteparse.md` for the topic first
2. If absent, `WebFetch` from <https://developers.llamaindex.ai/llamaparse/>, extract the relevant section + one level of adjacent context, append under the matching `##` heading
3. Cite the source anchor in the appended block

Never overwrite existing sections — only append new content.

## Git

- Remote uses SSH alias: `git@github-personal:IamBiswajitSahoo/Local-Paperless-RAG.git`
- Do NOT add Co-Authored-By lines in commits
