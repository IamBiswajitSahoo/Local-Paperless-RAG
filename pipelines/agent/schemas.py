"""Pydantic schemas for structured LLM output (Tier 1 and Tier 2)."""

from typing import Literal

from pydantic import BaseModel


# ── Tier 1: Document Routing ────────────────────────────────


class SelectedDoc(BaseModel):
    doc_id: str
    confidence: Literal["high", "medium", "low"]
    reason: str


class Tier1Output(BaseModel):
    reasoning: str
    selected_docs: list[SelectedDoc]


# ── Tier 2: Section Navigation ──────────────────────────────


class SelectedSection(BaseModel):
    section_id: str
    label: str
    priority: int  # 1 = most likely to contain answer
    reason: str


class Tier2Output(BaseModel):
    reasoning: str
    selected_sections: list[SelectedSection]
    skipped_sections: list[str]
    skip_reason: str
