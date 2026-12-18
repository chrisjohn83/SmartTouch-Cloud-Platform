"""Minimal client for the SmartTouch ai-docs retrieval API (ai-docs/ai_docs/web_app.py)."""
from __future__ import annotations

import json
import os
import urllib.request


class RagError(RuntimeError):
    pass


class RagClient:
    def __init__(self, base_url: str | None = None, timeout: float = 60.0):
        self.base_url = (base_url or os.environ.get("RAG_URL") or "").rstrip("/")
        self.timeout = timeout
        if not self.base_url:
            raise RagError("RAG_URL is not set")

    def _post(self, route: str, payload: dict) -> dict:
        request = urllib.request.Request(
            f"{self.base_url}{route}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        token = os.environ.get("RAG_TOKEN")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as error:  # network, HTTP, or JSON errors
            raise RagError(f"{route} failed: {error}") from error

    def search(self, query: str, limit: int = 5) -> list[dict]:
        return self._post("/search", {"query": query, "limit": limit}).get("results", [])

    def answer(self, query: str, limit: int = 5) -> dict:
        return self._post("/answer", {"query": query, "limit": limit})
