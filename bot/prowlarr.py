"""Search all trackers at once through Prowlarr's API."""

from __future__ import annotations

import logging

import httpx

from .releases import Query, Release, rank, release_from_prowlarr

log = logging.getLogger(__name__)

MOVIES = 2000
TV = 5000


class ProwlarrError(RuntimeError):
    pass


class Prowlarr:
    def __init__(self, url: str, api_key: str, timeout: float = 120):
        self._url = url.rstrip("/")
        self._headers = {"X-Api-Key": api_key}
        self._timeout = timeout

    async def _search(self, client: httpx.AsyncClient, text: str, categories: list[int]) -> list[dict]:
        params: list[tuple[str, str]] = [("query", text), ("type", "search"), ("limit", "100")]
        params += [("categories", str(c)) for c in categories]
        resp = await client.get(f"{self._url}/api/v1/search", params=params, headers=self._headers)
        if resp.status_code != 200:
            raise ProwlarrError(f"Prowlarr {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    async def search(self, query: Query) -> list[Release]:
        categories = [TV] if query.is_tv else [MOVIES, TV]
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                items = await self._search(client, query.search_text(), categories)
                # A plain "Title S05" text search misses some tracker naming styles;
                # for whole seasons also try "Title Season 5".
                if query.season is not None and query.episode is None:
                    items += await self._search(client, f"{query.title} Season {query.season}", categories)
            except httpx.HTTPError as exc:
                raise ProwlarrError(f"Prowlarr недоступний: {exc}") from exc
        releases = [release_from_prowlarr(i) for i in items if i.get("title")]
        log.info("search %r: %d raw results", query.search_text(), len(releases))
        return rank(query, releases)

    async def resolve(self, rel: Release) -> str | bytes:
        """Return a magnet link, or the .torrent file bytes."""
        if rel.magnet:
            return rel.magnet
        if not rel.download_url:
            raise ProwlarrError("У цього релізу немає посилання")
        url = rel.download_url
        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
            for _ in range(5):
                resp = await client.get(url, headers=self._headers)
                if resp.is_redirect:
                    location = resp.headers.get("location", "")
                    if location.startswith("magnet:"):
                        return location
                    url = str(resp.next_request.url) if resp.next_request else location
                    continue
                if resp.status_code == 200 and resp.content:
                    if resp.content.startswith(b"magnet:"):
                        return resp.content.decode().strip()
                    return resp.content
                break
        raise ProwlarrError(f"Не вдалося отримати торент ({resp.status_code})")
