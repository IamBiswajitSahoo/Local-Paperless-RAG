"""Paperless-ngx HTTP client — adapted from LocalRAG shared client."""

import logging
from typing import Any

import httpx

from .models import (
    PaginatedPaperlessDocuments,
    PaperlessCorrespondent,
    PaperlessDocument,
    PaperlessDocumentType,
    PaperlessTag,
)

logger = logging.getLogger(__name__)


class PaperlessClientError(Exception):
    """Raised when a Paperless-ngx API call fails."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class PaperlessClient:
    """
    Async HTTP client for the Paperless-ngx REST API.

    Framework-agnostic — raises PaperlessClientError instead of HTTPException.
    """

    ENDPOINT_DOCUMENTS = "/api/documents/"
    ENDPOINT_DOCUMENT = "/api/documents/{doc_id}/"
    ENDPOINT_DOCUMENT_DOWNLOAD = "/api/documents/{doc_id}/download/"
    ENDPOINT_DOCUMENT_PREVIEW = "/api/documents/{doc_id}/preview/"
    ENDPOINT_DOCUMENT_THUMB = "/api/documents/{doc_id}/thumb/"
    ENDPOINT_TAGS = "/api/tags/"
    ENDPOINT_TAGS_ID = "/api/tags/{tag_id}/"
    ENDPOINT_CORRESPONDENTS = "/api/correspondents/"
    ENDPOINT_CORRESPONDENTS_ID = "/api/correspondents/{correspondent_id}/"
    ENDPOINT_DOCUMENT_TYPES = "/api/document_types/"
    ENDPOINT_DOCUMENT_TYPES_ID = "/api/document_types/{document_type_id}/"

    def __init__(self, base_url: str, api_token: str, timeout: float = 30.0):
        self._base_url = base_url.rstrip("/")
        self._api_token = api_token
        self._client = httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "PaperlessClient":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()

    # ─────────────────────────────────────────────────────────────
    # Document Operations
    # ─────────────────────────────────────────────────────────────

    async def get_document(self, doc_id: int) -> PaperlessDocument:
        """Fetch a single document by ID."""
        response = await self._request("GET", self.ENDPOINT_DOCUMENT.format(doc_id=doc_id))
        return PaperlessDocument.model_validate(response.json())

    async def get_document_content(self, doc_id: int) -> str:
        """Get the paperless-extracted text content for a document."""
        doc = await self.get_document(doc_id)
        return doc.content or ""

    async def search_documents(
        self,
        query: str,
        page: int = 1,
        page_size: int = 10,
    ) -> PaginatedPaperlessDocuments:
        """Full-text search via paperless-ngx query parameter."""
        params: dict[str, Any] = {"query": query, "page": page, "page_size": page_size}
        response = await self._request("GET", self.ENDPOINT_DOCUMENTS, params=params)
        return PaginatedPaperlessDocuments.model_validate(response.json())

    async def get_documents(
        self,
        page: int = 1,
        page_size: int = 25,
        ordering: str | None = None,
        search: str | None = None,
        tags_ids: list[int] | None = None,
        correspondent_ids: list[int] | None = None,
        document_type_ids: list[int] | None = None,
    ) -> PaginatedPaperlessDocuments:
        """Fetch paginated documents with optional filters."""
        params: dict[str, Any] = {"page": page, "page_size": page_size}

        if ordering:
            params["ordering"] = ordering
        if search:
            params["query"] = f"title:'{search}'"
        if tags_ids:
            params["tags_id_in"] = ",".join(map(str, tags_ids))
        if correspondent_ids:
            params["correspondent_id_in"] = ",".join(map(str, correspondent_ids))
        if document_type_ids:
            params["document_type_id_in"] = ",".join(map(str, document_type_ids))

        response = await self._request("GET", self.ENDPOINT_DOCUMENTS, params=params)
        return PaginatedPaperlessDocuments.model_validate(response.json())

    async def download_document(self, doc_id: int, original: bool = False) -> bytes:
        """Download document file bytes."""
        params = {"original": "true"} if original else None
        response = await self._request(
            "GET", self.ENDPOINT_DOCUMENT_DOWNLOAD.format(doc_id=doc_id), params=params
        )
        return response.content

    async def get_tags(self, page_size: int = 1000) -> list[PaperlessTag]:
        """Fetch all tags, handling pagination."""
        tags: list[PaperlessTag] = []
        url = self.ENDPOINT_TAGS
        params: dict[str, Any] | None = {"page_size": page_size}

        while url:
            response = await self._request("GET", url, params=params)
            data = response.json()
            results = data.get("results", data) if isinstance(data, dict) else data
            tags.extend([PaperlessTag.model_validate(tag) for tag in results])
            url = data.get("next")
            params = None

        return tags

    async def get_tag(self, tag_id: int) -> PaperlessTag:
        """Fetch a specific tag by ID."""
        response = await self._request("GET", self.ENDPOINT_TAGS_ID.format(tag_id=tag_id))
        return PaperlessTag.model_validate(response.json())

    async def get_correspondents(self, page_size: int = 1000) -> list[PaperlessCorrespondent]:
        """Fetch all correspondents, handling pagination."""
        correspondents: list[PaperlessCorrespondent] = []
        url = self.ENDPOINT_CORRESPONDENTS
        params: dict[str, Any] | None = {"page_size": page_size}

        while url:
            response = await self._request("GET", url, params=params)
            data = response.json()
            results = data.get("results", data) if isinstance(data, dict) else data
            correspondents.extend([PaperlessCorrespondent.model_validate(c) for c in results])
            url = data.get("next")
            params = None

        return correspondents

    async def get_correspondent(self, correspondent_id: int) -> PaperlessCorrespondent:
        """Fetch a specific correspondent by ID."""
        response = await self._request(
            "GET", self.ENDPOINT_CORRESPONDENTS_ID.format(correspondent_id=correspondent_id)
        )
        return PaperlessCorrespondent.model_validate(response.json())

    async def get_document_types(self, page_size: int = 1000) -> list[PaperlessDocumentType]:
        """Fetch all document types, handling pagination."""
        document_types: list[PaperlessDocumentType] = []
        url = self.ENDPOINT_DOCUMENT_TYPES
        params: dict[str, Any] | None = {"page_size": page_size}

        while url:
            response = await self._request("GET", url, params=params)
            data = response.json()
            results = data.get("results", data) if isinstance(data, dict) else data
            document_types.extend([PaperlessDocumentType.model_validate(dt) for dt in results])
            url = data.get("next")
            params = None

        return document_types

    async def get_document_type(self, document_type_id: int) -> PaperlessDocumentType:
        """Fetch a specific document type by ID."""
        response = await self._request(
            "GET", self.ENDPOINT_DOCUMENT_TYPES_ID.format(document_type_id=document_type_id)
        )
        return PaperlessDocumentType.model_validate(response.json())

    # ─────────────────────────────────────────────────────────────
    # Health
    # ─────────────────────────────────────────────────────────────

    async def ping(self) -> bool:
        """Check if paperless-ngx is reachable."""
        try:
            await self._request("GET", "/api/")
            return True
        except PaperlessClientError:
            return False

    # ─────────────────────────────────────────────────────────────
    # Internal
    # ─────────────────────────────────────────────────────────────

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        json: dict | None = None,
    ) -> httpx.Response:
        """Make an authenticated HTTP request to Paperless-ngx."""
        url = f"{self._base_url}{endpoint}"
        headers = {
            "Authorization": f"Token {self._api_token}",
            "Accept": "application/json",
        }

        try:
            response = await self._client.request(
                method=method, url=url, headers=headers, params=params, json=json
            )
            response.raise_for_status()
            return response
        except httpx.TimeoutException as exc:
            raise PaperlessClientError(
                "Request to Paperless-ngx timed out", status_code=504
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise PaperlessClientError(
                f"Paperless-ngx returned an error: {exc.response.text}",
                status_code=exc.response.status_code,
            ) from exc
        except httpx.RequestError as exc:
            raise PaperlessClientError(
                f"Error communicating with Paperless-ngx: {exc}", status_code=502
            ) from exc
