# Potential Issues — Long Document Retrieval (30+ pages)

## Expected Agent Path

```
search_agent → download_and_extract_document (classify → extract → OCR → vision → section → embed → store)
    → tier1_routing (pick doc by metadata + summary)
    → tier2_navigation (pick sections by summary)
    → tier3_extraction (load full pages for selected sections → synthesize answer)
```

---

## Issue 1: Answer Spanning Pages in Different Sections

**Scenario:** User asks "What are the dimensions and weight?" — dimensions are on page 12 (section 3) but weight is in a comparison table on page 22 (section 5).

**What happens:** Tier 2 picks section 3 based on summaries. It never sees section 5's weight data because section 5's summary says "Maintenance procedures" — the weight table was just one row buried in a larger table.

**Root cause:** Fixed-group summaries use only the first 1000 chars of each group (`sectioner.py:_summarize_group` → `group_text[:1000]`). Relevant data deeper in the section is invisible to the summary and therefore to Tier 2.

**Affected files:** `sectioner.py` (summary truncation), `tier2_navigation.py` (section selection)

---

## Issue 2: LLM Boundary Detection Uses Shallow Page Previews

**What happens:** `detect_boundaries_llm` sends the first 200 chars of each page to the LLM. For a 35-page doc, this produces ~7K chars of previews — reasonable size, but 200 chars often captures only headers/footers/boilerplate and misses the actual topic of the page.

**Impact:** The LLM produces poor section boundaries because it can't see what each page is actually about. Falls through to fixed groups (every 5 pages) which are arbitrary and topic-unaware.

**Affected files:** `sectioner.py:detect_boundaries_llm` (preview length), `sectioner.py:fixed_group_sections` (fallback quality)

---

## Issue 3: Image Descriptions Lost for Non-Diagram Pages

**What happens:** For scanned pages, `_is_diagram_page` uses a grayscale std-dev heuristic (threshold: 60.0). Only pages above this threshold get sent to the vision LLM for descriptions. Photos of product labels, tables rendered as images, or low-contrast diagrams score below 60 and get NO description — the image bytes are stored but never described.

**For digital pages (in `_extract_mixed_pdf`):** Images are extracted and described regardless of the diagram heuristic — this is correct.

**Impact:** Tier 3 sees `[Figure N: ]` with empty descriptions for non-diagram scanned pages. Queries about content visible only in those images get no answer.

**Affected files:** `scanned.py:_is_diagram_page`, `paperless_tools.py:download_and_extract_document` (the `if p.is_diagram` gate)

---

## Issue 4: Tier 3 Context Window Overflow

**What happens:** If Tier 2 selects 2-3 sections (10-15 pages), the concatenated `page_content` sent to Tier 3 can be 30-50K+ tokens of full text + image descriptions. If the local Ollama model (`gpt-oss:20b`) has a limited context window, the prompt gets truncated silently.

**Impact:** Answer loses data from later pages in the context. The LLM may produce a partial answer or hallucinate based on the truncated input without indicating it missed content.

**Affected files:** `tier3_extraction.py` (no context size check or chunking)

---

## Issue 5: No Cross-Section Awareness in Tier 2

**What happens:** Tier 2 sees section summaries and picks the best 2-4 sections. It has no mechanism to say "I need info from multiple non-adjacent sections" or to iteratively broaden its selection if initial picks are insufficient.

**Scenario:** A query requires synthesizing data from sections 2, 5, and 7 (e.g., "Compare the specs on page 8 with the warranty exclusions on page 28"). Tier 2 picks sections 2 and 5 based on keyword relevance but misses section 7 entirely.

**Impact:** Tier 3 gets incomplete context and either gives a partial answer or says "the provided content does not contain enough information."

**Affected files:** `tier2_navigation.py` (single-pass selection, no feedback loop)

---

## Potential Fixes (Not Yet Implemented)

| Issue | Fix | Complexity |
|-------|-----|------------|
| 1. Shallow section summaries | Increase summary context beyond 1000 chars, or summarize each page individually before grouping | Medium |
| 2. Poor boundary detection | Increase preview to 400-500 chars, or use embeddings-based clustering for section detection | Medium |
| 3. Missing image descriptions | Remove the `is_diagram` gate — describe ALL extracted images (trades API cost for completeness) | Low |
| 4. Context overflow | Add token counting before Tier 3 LLM call; truncate lowest-priority sections or chunk into multiple LLM calls and merge answers | Medium-High |
| 5. No cross-section awareness | Allow Tier 2 to do a second pass if Tier 3 reports insufficient content, or use embedding similarity to find additional relevant pages beyond section boundaries | High |
