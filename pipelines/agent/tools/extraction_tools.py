"""Re-export the extraction tool from paperless_tools for convenience."""

from .paperless_tools import download_and_extract_document

__all__ = ["download_and_extract_document"]
