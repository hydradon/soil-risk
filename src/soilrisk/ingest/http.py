"""Polite HTTP client for public data servers."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import httpx


@dataclass(frozen=True)
class RemoteInfo:
    """What a HEAD request tells us about a remote file."""

    url: str
    etag: str | None
    last_modified: str | None
    content_length: int | None


@dataclass(frozen=True)
class Download:
    url: str
    path: Path
    sha256: str
    bytes: int
    info: RemoteInfo


def _info(url: str, headers: httpx.Headers) -> RemoteInfo:
    length = headers.get("content-length")
    return RemoteInfo(
        url=url,
        etag=headers.get("etag"),
        last_modified=headers.get("last-modified"),
        content_length=int(length) if length and length.isdigit() else None,
    )


class Fetcher:
    """Wraps httpx with a delay between calls and a clear User-Agent."""

    def __init__(self, user_agent: str, delay_s: float = 1.0, timeout_s: float = 120.0):
        self.delay_s = delay_s
        self._last_call = 0.0
        self.client = httpx.Client(
            headers={"User-Agent": user_agent},
            timeout=httpx.Timeout(timeout_s, connect=20.0),
            follow_redirects=True,
        )

    def _wait(self) -> None:
        gap = time.monotonic() - self._last_call
        if gap < self.delay_s:
            time.sleep(self.delay_s - gap)
        self._last_call = time.monotonic()

    def head(self, url: str) -> RemoteInfo:
        self._wait()
        response = self.client.head(url)
        response.raise_for_status()
        return _info(url, response.headers)

    def get_text(self, url: str, params: dict | None = None, retries: int = 3) -> str:
        """GET a text response, with a few retries for server errors."""
        for attempt in range(retries):
            self._wait()
            try:
                response = self.client.get(url, params=params)
                if response.status_code >= 500 and attempt < retries - 1:
                    time.sleep(2**attempt)
                    continue
                response.raise_for_status()
                return response.text
            except httpx.TransportError:
                if attempt == retries - 1:
                    raise
                time.sleep(2**attempt)
        raise RuntimeError("unreachable")

    def download(self, url: str, dest: Path) -> Download:
        """Stream a file to `dest` and return its sha256 and headers."""
        self._wait()
        dest.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        with self.client.stream("GET", url) as response:
            response.raise_for_status()
            info = _info(url, response.headers)
            with open(dest, "wb") as out:
                for chunk in response.iter_bytes(1 << 20):
                    out.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
        return Download(url=url, path=dest, sha256=digest.hexdigest(), bytes=size, info=info)

    def close(self) -> None:
        self.client.close()
