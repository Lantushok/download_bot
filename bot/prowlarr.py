"""Search all trackers at once through Prowlarr's API."""

from __future__ import annotations

import logging
from urllib.parse import quote, urljoin

import httpx

from .releases import Query, Release, rank, release_from_prowlarr

log = logging.getLogger(__name__)

MOVIES = 2000
TV = 5000

# Added to magnets built from a bare info hash, so peers are found without waiting for DHT.
FALLBACK_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
)


class ProwlarrError(RuntimeError):
    pass


def magnet_from_hash(info_hash: str, name: str) -> str:
    trackers = "".join(f"&tr={quote(t, safe='')}" for t in FALLBACK_TRACKERS)
    return f"magnet:?xt=urn:btih:{info_hash}&dn={quote(name)}{trackers}"


class Prowlarr:
    def __init__(self, url: str, api_key: str, timeout: float = 120, transport: httpx.AsyncBaseTransport | None = None):
        self._url = url.rstrip("/")
        self._headers = {"X-Api-Key": api_key}
        self._timeout = timeout
        self._transport = transport  # for tests

    def _client(self, **kwargs) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport, **kwargs)

    async def _search(self, client: httpx.AsyncClient, text: str, categories: list[int]) -> list[dict]:
        params: list[tuple[str, str]] = [("query", text), ("type", "search"), ("limit", "100")]
        params += [("categories", str(c)) for c in categories]
        resp = await client.get(f"{self._url}/api/v1/search", params=params, headers=self._headers)
        if resp.status_code != 200:
            raise ProwlarrError(f"Prowlarr {resp.status_code}: {resp.text[:200]}")
        return resp.json()

    async def search(self, query: Query) -> list[Release]:
        categories = [TV] if query.is_tv else [MOVIES, TV]
        async with self._client() as client:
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

    async def _fetch(self, client: httpx.AsyncClient, url: str) -> str | bytes:
        """Follow a Prowlarr/tracker link until it gives a magnet or .torrent bytes."""
        for _ in range(6):
            try:
                resp = await client.get(url, headers=self._headers)
            except httpx.HTTPError as exc:
                raise ProwlarrError(f"посилання недоступне: {exc}") from exc
            if resp.is_redirect:
                location = resp.headers.get("location", "").strip()
                if location.startswith("magnet:"):
                    return location
                if not location:
                    break
                url = urljoin(str(resp.url), location)
                continue
            if resp.status_code == 200:
                body = resp.content.lstrip()
                if body.startswith(b"magnet:"):
                    return body.decode().strip()
                if body.startswith(b"d"):  # bencoded .torrent
                    return resp.content
                raise ProwlarrError("трекер повернув сторінку замість торента")
            raise ProwlarrError(f"HTTP {resp.status_code}")
        raise ProwlarrError("забагато перенаправлень")

    async def resolve(self, rel: Release) -> str | bytes:
        """Return a magnet link or the .torrent file bytes; never an http URL,
        because Transmission can't follow a redirect to a magnet itself."""
        if rel.magnet:
            return rel.magnet
        errors: list[str] = []
        async with self._client(follow_redirects=False) as client:
            for url in rel.links:
                try:
                    return await self._fetch(client, url)
                except ProwlarrError as exc:
                    log.warning("link failed for %s: %s", rel.title, exc)
                    errors.append(str(exc))
        if rel.info_hash:
            return magnet_from_hash(rel.info_hash, rel.title)
        raise ProwlarrError("не вдалося отримати торент: " + ("; ".join(errors) or "немає посилань"))
