"""Transmission, Plex and the list of downloads the bot is watching."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import httpx
from transmission_rpc import Client

log = logging.getLogger(__name__)


class Transmission:
    def __init__(self, host: str, port: int, user: str, password: str):
        self._kwargs = dict(host=host, port=port, username=user or None, password=password or None, timeout=30)
        self._client: Client | None = None

    def _c(self) -> Client:
        if self._client is None:
            self._client = Client(**self._kwargs)
        return self._client

    async def add(self, torrent: str | bytes, download_dir: str) -> tuple[str, str]:
        """Add a magnet or .torrent bytes. Returns (hash, name)."""
        def run():
            t = self._c().add_torrent(torrent, download_dir=download_dir)
            return t.hash_string, t.name
        try:
            return await asyncio.to_thread(run)
        except Exception:
            self._client = None  # reconnect next time (session id may have expired)
            raise

    async def torrents(self, ids: list[str] | None = None):
        def run():
            return self._c().get_torrents(ids=ids) if ids else self._c().get_torrents()
        try:
            return await asyncio.to_thread(run)
        except Exception:
            self._client = None
            raise


class Plex:
    def __init__(self, url: str, token: str):
        self._url = url.rstrip("/")
        self._token = token

    async def refresh(self) -> None:
        if not self._token:
            return  # Plex's own "scan automatically" setting will pick the files up
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                await client.get(
                    f"{self._url}/library/sections/all/refresh",
                    params={"X-Plex-Token": self._token},
                )
        except httpx.HTTPError as exc:
            log.warning("Plex refresh failed: %s", exc)


class Watchlist:
    """Torrents added by the bot that we still have to report as finished.
    Kept in a JSON file so a restart doesn't lose them."""

    def __init__(self, path: str):
        self._path = Path(path)
        try:
            self._items: dict[str, dict] = json.loads(self._path.read_text())
        except (FileNotFoundError, ValueError):
            self._items = {}

    def _save(self) -> None:
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._items, ensure_ascii=False, indent=1))
        tmp.replace(self._path)

    def add(self, torrent_hash: str, chat_id: int, name: str, folder: str) -> None:
        self._items[torrent_hash] = {"chat_id": chat_id, "name": name, "folder": folder}
        self._save()

    def remove(self, torrent_hash: str) -> None:
        if self._items.pop(torrent_hash, None) is not None:
            self._save()

    def items(self) -> dict[str, dict]:
        return dict(self._items)
