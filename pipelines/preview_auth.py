"""Signed, expiring URLs for the preview route.

A browser loading an <img> cannot send the API key header, so the URL itself
carries an HMAC over the document, page and expiry time.
"""

import hashlib
import hmac
import os
import time


def _signature(doc_id: int, page_num: int, expires: int) -> str:
    secret = os.getenv("PREVIEW_SECRET", "")
    if not secret:
        # An empty HMAC key would let anyone forge links.
        raise RuntimeError("PREVIEW_SECRET environment variable must be set")
    message = f"{doc_id}:{page_num}:{expires}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def sign_preview(doc_id: int, page_num: int, ttl: int = 3600) -> str:
    expires = int(time.time()) + ttl
    return f"expires={expires}&sig={_signature(doc_id, page_num, expires)}"


def verify_preview(doc_id: int, page_num: int, expires: int, sig: str) -> bool:
    if expires < time.time():
        return False
    expected = _signature(doc_id, page_num, expires)
    return hmac.compare_digest(expected.encode(), sig.encode())
