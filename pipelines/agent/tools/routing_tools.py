"""Routing tools — thin intent signals that trigger subgraph transitions.

These tools don't do real work. They return a confirmation string to the LLM
and their presence in the tool call history is detected by the graph's
conditional edge to route into the appropriate subgraph.
"""

from langchain_core.tools import tool


@tool
async def RequestIngest(paperless_id: int, reason: str = "") -> str:
    """Request ingestion of a document from paperless-ngx into the vault.

    Call this when:
    - SearchIndex found no vault entry for a document the user asked about
    - The user explicitly asks to download/ingest a document

    This hands off to the ingestion pipeline which will download, extract,
    and ingest the document. You will regain control after ingestion completes.

    Args:
        paperless_id: Paperless-ngx document ID to ingest.
        reason: Why ingestion is needed (e.g. "not in vault", "user requested").
    """
    return (
        f"Routing to ingestion pipeline for document {paperless_id}. "
        f"Reason: {reason or 'not specified'}. "
        "The document will be downloaded, extracted, and ingested into the vault."
    )


@tool
async def RequestWebSearch(query: str, reason: str = "") -> str:
    """Request an external web search to answer a query.

    Call this when the user's question cannot be answered from the vault
    and requires external information (e.g. general knowledge, current events).

    This hands off to the web search pipeline. You will regain control
    after the search completes.

    Args:
        query: The search query to run.
        reason: Why web search is needed (e.g. "not in vault", "general knowledge").
    """
    return (
        f"Routing to web search for: {query}. "
        f"Reason: {reason or 'not specified'}. "
        "Results will be fetched and summarized."
    )
