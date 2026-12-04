"""Polite HTTP client: clear User-Agent, a delay between requests, optional disk cache."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Protocol

import httpx


class Fetcher(Protocol):
    def get_text(self, url: str, params: dict | None = None) -> str: ...

    # Used by the Bosnian public-sector sources only: a search form and PDF notices.
    def post_text(
        self, url: str, data: dict | list | None = None, json: dict | None = None
    ) -> str: ...

    def get_bytes(self, url: str) -> bytes: ...


class HttpClient:
    def __init__(
        self,
        user_agent: str,
        delay_seconds: float = 1.5,
        timeout_seconds: float = 30,
        cache_dir: Path | None = None,
    ) -> None:
        self._client = httpx.Client(
            headers={"User-Agent": user_agent},
            timeout=timeout_seconds,
            follow_redirects=True,
        )
        self._delay = delay_seconds
        self._cache_dir = cache_dir
        self._last_request = 0.0
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache_path(self, url: str) -> Path | None:
        if not self._cache_dir:
            return None
        return self._cache_dir / hashlib.sha256(url.encode()).hexdigest()[:24]

    def get_text(self, url: str, params: dict | None = None) -> str:
        # httpx.URL(url, params=None) drops the query already in `url`
        # ("...?content=true"), so only merge params when there are some.
        full_url = str(httpx.URL(url).copy_merge_params(params)) if params else url
        cache_path = self._cache_path(full_url)
        if cache_path and cache_path.exists():
            return cache_path.read_text()

        self._wait()
        response = self._client.get(full_url)
        self._last_request = time.monotonic()
        response.raise_for_status()

        if cache_path:
            cache_path.write_text(response.text)
        return response.text

    def _wait(self) -> None:
        wait = self._delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)

    def post_text(self, url: str, data: dict | list | None = None, json: dict | None = None) -> str:
        """POST a form (`data`, a dict or a list of pairs for repeated keys) or JSON. Never
        cached: these are searches whose answer changes daily."""
        self._wait()
        response = self._client.post(url, data=data, json=json)
        self._last_request = time.monotonic()
        response.raise_for_status()
        return response.text

    def get_bytes(self, url: str) -> bytes:
        cache_path = self._cache_path(url)
        if cache_path and cache_path.exists():
            return cache_path.read_bytes()
        self._wait()
        response = self._client.get(url)
        self._last_request = time.monotonic()
        response.raise_for_status()
        if cache_path:
            cache_path.write_bytes(response.content)
        return response.content

    def close(self) -> None:
        self._client.close()
