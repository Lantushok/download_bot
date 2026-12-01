"""Parse what the user typed and what the trackers return.

Pure functions only, so they are easy to test.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------- helpers

_QUALITY_WORDS = {
    "2160p": 2160, "4k": 2160, "uhd": 2160,
    "1080p": 1080, "fhd": 1080,
    "720p": 720, "hd": 720,
}

_SE_RE = re.compile(r"\bs(\d{1,2})[\s._-]*e(\d{1,3})\b", re.I)
_X_RE = re.compile(r"\b(\d{1,2})x(\d{2,3})\b", re.I)  # 5x03
_SEASON_RANGE_RE = re.compile(r"\bs(\d{1,2})\s*-\s*s?(\d{1,2})\b", re.I)
_SEASON_RE = re.compile(r"\b(?:s|season[\s._-]*|сезон[\s._-]*)(\d{1,2})\b", re.I)
_SEASON_AFTER_RE = re.compile(r"\b(\d{1,2})[\s._-]*(?:season|сезон)\b", re.I)
_EPISODE_RE = re.compile(r"\b(?:e|ep|episode[\s._-]*|серія[\s._-]*)(\d{1,3})\b", re.I)
_YEAR_RE = re.compile(r"\b(19[2-9]\d|20[0-3]\d)\b")


def normalize(text: str) -> str:
    """Lower-case, drop apostrophes, turn everything else into single spaces."""
    text = text.lower().replace("&", " and ")
    text = re.sub(r"['’`]", "", text)
    text = re.sub(r"[^0-9a-zа-яіїєґ]+", " ", text)
    return " ".join(text.split())


def human_size(num_bytes: int | float) -> str:
    size = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit in ("GB", "TB") else f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


# ---------------------------------------------------------------- the query


@dataclass
class Query:
    title: str
    season: int | None = None
    episode: int | None = None
    quality: int | None = None  # 2160 / 1080 / 720, None = any
    year: int | None = None

    @property
    def is_tv(self) -> bool:
        return self.season is not None

    def search_text(self) -> str:
        """Text sent to Prowlarr. Quality is never sent: YTS returns nothing then."""
        parts = [self.title]
        if self.season is not None and self.episode is not None:
            parts.append(f"S{self.season:02d}E{self.episode:02d}")
        elif self.season is not None:
            parts.append(f"S{self.season:02d}")
        elif self.year:
            parts.append(str(self.year))
        return " ".join(parts)

    def label(self) -> str:
        text = self.search_text()
        if self.quality:
            text += f" · {quality_label(self.quality)}"
        return text


def parse_query(raw: str) -> Query:
    """'the boys s5e3 4k' -> Query(title='The Boys', season=5, episode=3, quality=2160)."""
    text = " " + raw.strip() + " "
    season = episode = quality = year = None

    for word, value in _QUALITY_WORDS.items():
        pattern = re.compile(rf"\b{re.escape(word)}\b", re.I)
        if pattern.search(text):
            quality = quality or value
            text = pattern.sub(" ", text)

    m = _SE_RE.search(text) or _X_RE.search(text)
    if m:
        season, episode = int(m.group(1)), int(m.group(2))
        text = text[: m.start()] + " " + text[m.end():]
    else:
        m = _SEASON_RE.search(text) or _SEASON_AFTER_RE.search(text)
        if m:
            season = int(m.group(1))
            text = text[: m.start()] + " " + text[m.end():]
            m = _EPISODE_RE.search(text)
            if m:
                episode = int(m.group(1))
                text = text[: m.start()] + " " + text[m.end():]

    m = _YEAR_RE.search(text)
    if m and len(text.split()) > 1:
        year = int(m.group(1))
        text = text[: m.start()] + " " + text[m.end():]

    title = " ".join(text.replace(".", " ").split())
    title = " ".join(w if w.isupper() and len(w) > 1 else w.capitalize() for w in title.split())
    return Query(title=title, season=season, episode=episode, quality=quality, year=year)


# ---------------------------------------------------------------- releases


@dataclass
class Release:
    title: str
    size: int
    seeders: int
    indexer: str
    magnet: str | None
    download_url: str | None
    categories: tuple[int, ...] = ()
    # parsed from the title
    resolution: int | None = None
    hdr: str = ""
    codec: str = ""
    source: str = ""
    seasons: tuple[int, ...] = ()
    episode: int | None = None
    year: int | None = None
    bad: bool = False  # CAM / TS / screener
    # http(s) links from Prowlarr that lead to a magnet or a .torrent file
    links: tuple[str, ...] = ()
    info_hash: str = ""

    @property
    def is_pack(self) -> bool:
        return bool(self.seasons) and self.episode is None

    @property
    def is_tv(self) -> bool:
        return bool(self.seasons) or any(5000 <= c < 6000 for c in self.categories)


def quality_label(res: int | None) -> str:
    return {2160: "4K", 1080: "1080p", 720: "720p"}.get(res or 0, "SD/?")


def parse_release_name(name: str) -> dict:
    n = " " + normalize(name) + " "
    info: dict = {}

    if re.search(r" (2160p|4k|uhd) ", n):
        info["resolution"] = 2160
    elif " 1080p " in n or " 1080i " in n:
        info["resolution"] = 1080
    elif " 720p " in n:
        info["resolution"] = 720
    elif re.search(r" (480p|576p|dvdrip|sd) ", n):
        info["resolution"] = 480

    hdr = []
    if re.search(r" (dv|dovi|dolby vision) ", n) or " dolby vision" in n:
        hdr.append("DV")
    if " hdr10plus " in n or "hdr10+" in name.lower() or " hdr10 plus " in n:
        hdr.append("HDR10+")
    elif re.search(r" hdr(10)? ", n):
        hdr.append("HDR")
    info["hdr"] = " ".join(hdr)

    if re.search(r" (x265|h 265|h265|hevc) ", n):
        info["codec"] = "x265"
    elif re.search(r" (x264|h 264|h264|avc) ", n):
        info["codec"] = "x264"
    elif " av1 " in n:
        info["codec"] = "AV1"

    if " remux " in n:
        info["source"] = "REMUX"
    elif re.search(r" (bluray|blu ray|bdrip|brrip|bdremux) ", n):
        info["source"] = "BluRay"
    elif re.search(r" (web dl|webdl) ", n):
        info["source"] = "WEB-DL"
    elif " webrip " in n:
        info["source"] = "WEBRip"
    elif " web " in n:
        info["source"] = "WEB"
    elif " hdtv " in n:
        info["source"] = "HDTV"

    info["bad"] = bool(re.search(r" (cam|camrip|hdcam|ts|telesync|hdts|tc|telecine|scr|screener) ", n))

    m = _SEASON_RANGE_RE.search(name)
    se = _SE_RE.search(name) or _X_RE.search(name)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        info["seasons"] = tuple(range(min(a, b), max(a, b) + 1))
    elif se:
        info["seasons"] = (int(se.group(1)),)
        info["episode"] = int(se.group(2))
    else:
        s = _SEASON_RE.search(name)
        if s:
            info["seasons"] = (int(s.group(1)),)

    y = _YEAR_RE.search(name)
    if y:
        info["year"] = int(y.group(1))
    return info


def release_from_prowlarr(item: dict) -> Release:
    cats = tuple(int(c.get("id", 0)) for c in item.get("categories") or [] if isinstance(c, dict))
    # Prowlarr's "magnetUrl" is often its own http link that redirects to the magnet,
    # so only real "magnet:" strings count as magnets; http links are resolved later.
    magnet_url = item.get("magnetUrl") or ""
    download_url = item.get("downloadUrl") or ""
    guid = item.get("guid") or ""
    magnet = next((u for u in (magnet_url, guid, download_url) if u.startswith("magnet:")), None)
    rel = Release(
        title=item.get("title") or "",
        size=int(item.get("size") or 0),
        seeders=int(item.get("seeders") or 0),
        indexer=item.get("indexer") or "?",
        magnet=magnet,
        download_url=download_url or None,
        categories=cats,
        links=tuple(u for u in (magnet_url, download_url) if u.startswith(("http://", "https://"))),
        info_hash=(item.get("infoHash") or "").strip(),
    )
    for key, value in parse_release_name(rel.title).items():
        setattr(rel, key, value)
    return rel


# ---------------------------------------------------------------- filtering

MIN_GOOD_SEEDERS = 3


def matches(query: Query, rel: Release) -> bool:
    """Does this release belong to what the user asked for?"""
    if rel.bad or rel.seeders <= 0:
        return False
    wanted = normalize(query.title).split()
    have = set(normalize(rel.title).split())
    if not all(w in have for w in wanted):
        return False
    if query.season is not None:
        if query.season not in rel.seasons:
            return False
        if query.episode is not None and rel.episode is not None and rel.episode != query.episode:
            return False
        if query.episode is not None and rel.episode is None:
            return False  # asked for one episode, don't offer whole seasons
    if query.year and rel.year and abs(rel.year - query.year) > 1:
        return False
    return True


def _res_rank(res: int | None) -> int:
    return {2160: 3, 1080: 2, 720: 1}.get(res or 0, 0)


def rank(query: Query, releases: list[Release]) -> list[Release]:
    """Filter, de-duplicate and sort: season packs first (for a season search),
    then 4K, then 1080p, each by seeders. Releases with almost no seeders go last."""
    picked: dict[tuple, Release] = {}
    for rel in releases:
        if not matches(query, rel):
            continue
        key = (normalize(rel.title), round(rel.size / 2**20 / 50))  # same name, ~same size
        if key not in picked or rel.seeders > picked[key].seeders:
            picked[key] = rel

    def sort_key(rel: Release):
        pack_first = query.season is not None and query.episode is None and rel.is_pack
        return (
            rel.seeders >= MIN_GOOD_SEEDERS,
            pack_first,
            _res_rank(rel.resolution),
            rel.seeders,
        )

    return sorted(picked.values(), key=sort_key, reverse=True)


def filter_quality(releases: list[Release], quality: int | None) -> list[Release]:
    if not quality:
        return releases
    return [r for r in releases if r.resolution == quality]


# ---------------------------------------------------------------- folders

_BAD_PATH_CHARS = re.compile(r'[\\/:*?"<>|]+')


def safe_folder_name(name: str) -> str:
    name = _BAD_PATH_CHARS.sub(" ", name)
    return " ".join(name.split()).strip(" .") or "Unknown"


def target_dir(query: Query, rel: Release, movies_dir: str, tv_dir: str) -> str:
    """Where Transmission should save this release so Plex finds it."""
    if not rel.is_tv and query.season is None:
        return movies_dir
    show = safe_folder_name(query.title)
    seasons = rel.seasons or ((query.season,) if query.season is not None else ())
    if len(seasons) == 1:
        return f"{tv_dir}/{show}/Season {seasons[0]:02d}"
    return f"{tv_dir}/{show}"
