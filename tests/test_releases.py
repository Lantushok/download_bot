from bot.releases import (
    Release,
    parse_query,
    parse_release_name,
    rank,
    target_dir,
    filter_quality,
)


def rel(title, seeders=100, size=10 * 2**30, cats=(), indexer="TPB"):
    r = Release(title=title, size=size, seeders=seeders, indexer=indexer, magnet="magnet:?xt=x", download_url=None, categories=cats)
    for k, v in parse_release_name(title).items():
        setattr(r, k, v)
    return r


# ------------------------------------------------------------ queries

def test_query_movie_with_quality():
    q = parse_query("dune part two 4k")
    assert (q.title, q.season, q.episode, q.quality) == ("Dune Part Two", None, None, 2160)
    assert q.search_text() == "Dune Part Two"  # quality never goes to the trackers


def test_query_season_and_episode():
    q = parse_query("the boys s5e3 1080p")
    assert (q.title, q.season, q.episode, q.quality) == ("The Boys", 5, 3, 1080)
    assert q.search_text() == "The Boys S05E03"


def test_query_season_words():
    assert parse_query("Severance season 2").season == 2
    assert parse_query("Severance 2 сезон").season == 2
    q = parse_query("The Boys S05")
    assert (q.title, q.season, q.episode) == ("The Boys", 5, None)


def test_query_year_kept_out_of_title():
    q = parse_query("Blade Runner 2049")  # 2049 is not a plausible year here
    assert q.title == "Blade Runner 2049"
    q = parse_query("Dune 2021")
    assert (q.title, q.year) == ("Dune", 2021)


def test_query_number_title_alone():
    assert parse_query("1917").title == "1917"


# ------------------------------------------------------------ release names

def test_parse_4k_dv_flux():
    info = parse_release_name("Dune.Part.Two.2024.2160p.WEB-DL.DDP5.1.Atmos.DV.HDR.H.265-FLUX")
    assert info["resolution"] == 2160
    assert info["hdr"] == "DV HDR"
    assert info["codec"] == "x265"
    assert info["source"] == "WEB-DL"
    assert info["year"] == 2024
    assert not info["bad"]


def test_parse_remux():
    info = parse_release_name("Dune Part Two 2024 UHD BluRay 2160p REMUX-FraMeSToR")
    assert info["resolution"] == 2160 and info["source"] == "REMUX"


def test_parse_episode_and_pack():
    ep = parse_release_name("The.Boys.S05E02.1080p.WEB.h264-ETHEL")
    assert ep["seasons"] == (5,) and ep["episode"] == 2 and ep["resolution"] == 1080
    pack = parse_release_name("The Boys S05 1080p AMZN WEB-DL DDP5.1 H.264-NTb")
    assert pack["seasons"] == (5,) and "episode" not in pack
    multi = parse_release_name("The Boys S01-S04 COMPLETE 1080p")
    assert multi["seasons"] == (1, 2, 3, 4)


def test_cam_is_bad():
    assert parse_release_name("Dune Part Two 2024 HDCAM x264")["bad"]


# ------------------------------------------------------------ ranking

def test_rank_prefers_4k_then_seeders_and_drops_junk():
    q = parse_query("Dune Part Two")
    results = rank(q, [
        rel("Dune.Part.Two.2024.1080p.BluRay.x264", seeders=3000),
        rel("Dune.Part.Two.2024.2160p.WEB-DL.DV.HDR.H.265-FLUX", seeders=2063),
        rel("Dune.Part.Two.2024.2160p.UHD.BRRip.x265", seeders=73),
        rel("Dune Part Two 2024 HDCAM", seeders=9000),           # cam
        rel("Lanterns.S01E07.1080p.WEB", seeders=2259),          # wrong title
        rel("Dune.Part.Two.2024.2160p.WEB-DL.DV.HDR.H.265-FLUX", seeders=548),  # duplicate
        rel("Dune.Part.Two.2024.2160p.WEB", seeders=1),          # almost dead
    ])
    titles = [(r.resolution, r.seeders) for r in results]
    assert titles == [(2160, 2063), (2160, 73), (1080, 3000), (2160, 1)]


def test_rank_season_packs_first_and_episode_filter():
    q = parse_query("The Boys S05")
    results = rank(q, [
        rel("The.Boys.S05E02.1080p.WEB.h264-ETHEL", seeders=536),
        rel("The Boys S05 1080p AMZN WEB-DL-NTb", seeders=40),
        rel("The.Boys.S04E02.1080p.WEB.h264-ETHEL", seeders=999),  # wrong season
        rel("Lanterns.S01E07.1080p.WEB", seeders=2259),
    ])
    assert [r.title for r in results] == [
        "The Boys S05 1080p AMZN WEB-DL-NTb",
        "The.Boys.S05E02.1080p.WEB.h264-ETHEL",
    ]
    q = parse_query("The Boys S05E02")
    results = rank(q, [
        rel("The.Boys.S05E02.1080p.WEB.h264-ETHEL"),
        rel("The.Boys.S05E03.1080p.WEB.h264-ETHEL"),
        rel("The Boys S05 1080p AMZN WEB-DL-NTb"),
    ])
    assert [r.episode for r in results] == [2]


def test_filter_quality():
    items = [rel("X 2160p"), rel("X 1080p"), rel("X 720p")]
    assert [r.resolution for r in filter_quality(items, 1080)] == [1080]
    assert len(filter_quality(items, None)) == 3


# ------------------------------------------------------------ folders

def test_target_dirs():
    movies, tv = "/mnt/ssd/plex/films", "/mnt/ssd/plex/tv-shows"
    q = parse_query("Dune Part Two")
    assert target_dir(q, rel("Dune.Part.Two.2024.2160p", cats=(2000,)), movies, tv) == movies
    q = parse_query("the boys s05")
    assert target_dir(q, rel("The.Boys.S05E02.1080p"), movies, tv) == f"{tv}/The Boys/Season 05"
    q = parse_query("the boys")
    assert target_dir(q, rel("The Boys S01-S04 1080p"), movies, tv) == f"{tv}/The Boys"
    assert target_dir(q, rel("The.Boys.S02E01.1080p"), movies, tv) == f"{tv}/The Boys/Season 02"
