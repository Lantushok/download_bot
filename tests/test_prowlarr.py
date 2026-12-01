import asyncio

import httpx

from bot.prowlarr import Prowlarr
from bot.releases import release_from_prowlarr

BASE = "http://prowlarr:9696"
MAGNET = "magnet:?xt=urn:btih:ABCDEF&dn=Dune"


def item(**kw):
    base = {"title": "Dune.Part.Two.2024.2160p.WEB-DL", "size": 1, "seeders": 10, "indexer": "1337x"}
    base.update(kw)
    return base


def client(handler):
    return Prowlarr(BASE, "key", transport=httpx.MockTransport(handler))


def test_http_magnet_url_is_resolved_to_real_magnet():
    # Prowlarr puts its own http link in magnetUrl; it answers 301 -> magnet:
    rel = release_from_prowlarr(item(magnetUrl=f"{BASE}/api/v1/indexer/1/download?link=x"))
    assert rel.magnet is None and rel.links

    def handler(request):
        return httpx.Response(301, headers={"location": MAGNET})

    assert asyncio.run(client(handler).resolve(rel)) == MAGNET


def test_redirect_chain_to_torrent_file():
    rel = release_from_prowlarr(item(downloadUrl=f"{BASE}/dl/1"))

    def handler(request):
        if request.url.path == "/dl/1":
            return httpx.Response(302, headers={"location": "/files/x.torrent"})
        return httpx.Response(200, content=b"d8:announce...e")

    assert asyncio.run(client(handler).resolve(rel)) == b"d8:announce...e"


def test_falls_back_to_next_link_then_info_hash():
    rel = release_from_prowlarr(item(
        magnetUrl=f"{BASE}/a", downloadUrl=f"{BASE}/b", infoHash="0123456789ABCDEF0123456789ABCDEF01234567",
    ))
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, text="<html>cloudflare</html>")

    result = asyncio.run(client(handler).resolve(rel))
    assert calls == ["/a", "/b"]
    assert result.startswith("magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567")


def test_real_magnet_is_used_directly():
    rel = release_from_prowlarr(item(magnetUrl=MAGNET, downloadUrl=f"{BASE}/b"))

    def handler(request):
        raise AssertionError("no network call expected")

    assert asyncio.run(client(handler).resolve(rel)) == MAGNET
