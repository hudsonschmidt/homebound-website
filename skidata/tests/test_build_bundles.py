"""Tests for skidata/build_bundles.py, run on a fixture GeoPackage the tests write themselves.

    pip install -r skidata/requirements.txt pytest
    pytest skidata/tests -q
"""
from __future__ import annotations

import gzip
import html
import io
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest
import shapely
from shapely.geometry import Point, Polygon

import build_bundles as bb
from conftest import (
    A_ORIGIN, B_ORIGIN, EXPECTED_KEYS, H_ORIGIN, L_LIFTS, L_ORIGIN, METADATA, REAL_HEAD_TILE,
    FakeProbe, default_fids, lift_tiles, ll, write_fixture_gpkg,
)


# OpenSkiData's required credit, word for word (its licence lists every source).
FULL_CREDIT = ("Data from OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL), "
               "Skimap.org, Who's On First, © Mapterhorn")

# A lift's keys, in the order the README documents (`alt_q` is new in builder 3, at the end).
LIFT_KEYS = ["osm_id", "name", "type", "geom", "bottom_alt", "top_alt", "alt_q"]
LIMA = "osm-w900"   # the fixture area with one lift per lift-height rule (conftest.L_LIFTS)


def build_fixture(gpkg: Path, only: str | None = None, probe: bb.TileProbe | None = None,
                  tile_cache: bb.TileCache | None = None) -> bb.BuildResult:
    return bb.build(bb.load_source(gpkg), only=only, probe=probe, tile_cache=tile_cache)


def bundle(result: bb.BuildResult, key: str) -> dict[str, Any]:
    return json.loads(result.areas[key].raw)


def hull_shape(rings: list[str]) -> shapely.Geometry:
    """Even-odd union of the encoded rings, as a shapely shape in (lon, lat)."""
    shape = shapely.Polygon()
    for ring in rings:
        poly = Polygon([(lon, lat) for lat, lon in bb.decode_line(ring)])
        shape = shapely.symmetric_difference(shape, poly)
    return shape


def contains(shape: shapely.Geometry, lonlat: tuple[float, float]) -> bool:
    return bool(shape.contains(Point(*lonlat)))


# --- polyline: identical to the backend's route_stats.encode_line -----------------------

# Produced by homebound/backend/src/services/route_stats.py encode_line (2026-11-13).
# The first is Google's own documented example.
BACKEND_POLYLINES = {
    "google_reference": ([(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)], "_p~iF~ps|U_ulLnnqC_mqNvxq`@"),
    "park_city": ([(40.651234, -111.508765), (40.649871, -111.510432), (40.647002, -111.512999),
                   (40.645551, -111.514004)], "eubwFv`rgTnGlI|P`O`HfE"),
    "half_up_rounding": ([(0.000005, -0.000005), (0.000015, -0.000015), (-0.000025, 0.000025)], "A?A@FG"),
    "southern_east": ([(-45.0312, 168.6626), (-45.0329, 168.6501)], "~czqGg|ld_@rIbmA"),
    "single_point": ([(46.0, 7.0)], "_kwwG_evi@"),
    "empty": ([], ""),
}


@pytest.mark.parametrize("name", sorted(BACKEND_POLYLINES))
def test_polyline_matches_backend_encoder(name: str) -> None:
    points, expected = BACKEND_POLYLINES[name]
    assert bb.encode_line(points) == expected
    decoded = bb.decode_line(expected)
    assert len(decoded) == len(points)
    for (lat, lon), (dlat, dlon) in zip(points, decoded):
        assert dlat == pytest.approx(lat, abs=1e-5)
        assert dlon == pytest.approx(lon, abs=1e-5)


def test_bundle_geometry_decodes_and_is_simplified(gpkg: Path) -> None:
    b = bundle(build_fixture(gpkg), "wd-Q42")
    payday = next(r for r in b["runs"] if r["name"] == "Payday")
    pts = bb.decode_line(payday["geom"])
    # (0,1000) (0,750) (1,500) (0,250) (0,0) (300,-400): the four collinear-ish points go.
    assert len(pts) == 3
    lon, lat = ll(0, 1000, A_ORIGIN)
    assert pts[0] == pytest.approx((lat, lon), abs=1e-5)
    lon, lat = ll(300, -400, A_ORIGIN)
    assert pts[-1] == pytest.approx((lat, lon), abs=1e-5)


# --- bundle contents (the documented schema) --------------------------------------------

def test_bundle_schema_and_filters(gpkg: Path) -> None:
    result = build_fixture(gpkg)
    b = bundle(result, "wd-Q42")
    assert list(b) == ["v", "key", "name", "website", "convention", "bbox", "hull", "min_alt",
                       "max_alt", "runs", "lifts", "license", "attribution"]
    assert b["v"] == 1
    assert b["key"] == "wd-Q42"
    assert b["name"] == "Alpha Mountain"
    assert b["website"] == "https://alpha.example/"
    assert b["convention"] == "north_america"
    assert b["license"] == "ODbL-1.0"
    assert b["attribution"] == FULL_CREDIT
    assert (b["min_alt"], b["max_alt"]) == (2100.0, 2600.0)
    s, w, n, e = b["bbox"]
    assert s < n and w < e

    # Downhill runs only (no nordic, no connection), sorted by OSM id.
    assert [r["osm_id"] for r in b["runs"]] == ["w1001", "w1003"]
    payday, unnamed = b["runs"]
    assert list(payday) == ["osm_id", "name", "ref", "difficulty", "color", "oneway", "geom"]
    assert payday == {**payday, "name": "Payday", "ref": None, "difficulty": "intermediate",
                      "color": "blue", "oneway": False}
    assert unnamed == {**unnamed, "name": None, "difficulty": None, "color": "grey", "oneway": True}

    # Operating lifts only; drawn downhill in OSM, flipped to run bottom -> top.
    assert [lf["osm_id"] for lf in b["lifts"]] == ["w1501"]
    lift = b["lifts"][0]
    assert list(lift) == LIFT_KEYS
    assert lift["name"] == "Payday Lift" and lift["type"] == "chair_lift"
    assert (lift["bottom_alt"], lift["top_alt"]) == (2100.0, 2600.0)
    assert lift["alt_q"] is None   # this build had no tile probe: not rated
    pts = bb.decode_line(lift["geom"])
    lon, lat = ll(300, -300, A_ORIGIN)
    assert pts[0] == pytest.approx((lat, lon), abs=1e-5)

    # A lift already drawn bottom -> top keeps its direction.
    beta = bundle(result, "osm-r200")
    tbar = beta["lifts"][0]
    assert (tbar["name"], tbar["type"], tbar["bottom_alt"], tbar["top_alt"]) == (None, "t-bar", 1500.0, 1700.0)
    assert beta["runs"][0]["ref"] == "3" and beta["runs"][0]["color"] == "blue"  # europe: easy = blue
    assert beta["convention"] == "europe"

    # The abandoned, nordic-only and empty areas are not bundled; the polygon-only one is.
    assert set(result.areas) == EXPECTED_KEYS
    india = bundle(result, "osm-w500")
    assert india["runs"] == [] and india["lifts"] == [] and india["hull"]


def test_index_entries_describe_each_bundle(gpkg: Path) -> None:
    result = build_fixture(gpkg)
    index = json.loads(bb.build_index(result, "osd-build-1"))
    assert list(index) == ["v", "osd_build", "areas", "license", "attribution"]
    assert index["osd_build"] == "osd-build-1"
    assert [a["key"] for a in index["areas"]] == sorted(EXPECTED_KEYS)
    for entry in index["areas"]:
        assert list(entry) == ["key", "name", "centroid", "bbox", "hull", "bytes", "hash"]
        out = result.areas[entry["key"]]
        assert entry["hash"] == bb.content_hash(out.raw) and len(entry["hash"]) == 16
        assert entry["bytes"] == len(gzip.compress(out.raw, compresslevel=9, mtime=0))
        assert entry["bbox"] == json.loads(out.raw)["bbox"]
        assert len(entry["hull"]) >= 1


def test_every_file_carries_the_full_credit(gpkg: Path, tmp_path: Path) -> None:
    assert bb.ATTRIBUTION == FULL_CREDIT
    result = build_fixture(gpkg)
    assert {bundle(result, k)["attribution"] for k in result.areas} == {FULL_CREDIT}
    assert json.loads(bb.build_index(result, "osd-build-1"))["attribution"] == FULL_CREDIT
    readme = (Path(bb.__file__).parent / "README.md").read_text()
    page = (Path(bb.__file__).parent / "index.html").read_text()
    assert FULL_CREDIT in readme
    assert FULL_CREDIT.replace("'", "&rsquo;").replace("©", "&copy;") in page or FULL_CREDIT in page
    # The old short line is gone from what we publish.
    assert "© OpenStreetMap contributors, OpenSkiData\"" not in readme


def test_display_names_override_bundle_and_index(gpkg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert bb.DISPLAY_NAMES["wd-Q3821979"] == "Park City Mountain"
    assert bb.display_name("wd-Q3821979", "Park City Mountain Resort") == "Park City Mountain"
    assert bb.display_name("osm-r200", "Beta Hill") == "Beta Hill"
    assert bb.display_name("gen-w1", None) is None
    monkeypatch.setitem(bb.DISPLAY_NAMES, "wd-Q42", "Alpha")
    result = build_fixture(gpkg)
    assert bundle(result, "wd-Q42")["name"] == "Alpha"
    assert result.areas["wd-Q42"].name == "Alpha"
    entry = next(a for a in json.loads(bb.build_index(result, "b"))["areas"] if a["key"] == "wd-Q42")
    assert entry["name"] == "Alpha"
    assert bundle(result, "osm-r200")["name"] == "Beta Hill"   # no entry: the source name
    # Every override is documented on the published page and in the README.
    readme = (Path(bb.__file__).parent / "README.md").read_text()
    page = (Path(bb.__file__).parent / "index.html").read_text()
    for key, name in bb.DISPLAY_NAMES.items():
        if key == "wd-Q42":
            continue
        assert key in readme and name in readme and key in page and name in page


@pytest.mark.parametrize(("convention", "difficulty", "color"), [
    ("north_america", "novice", "green"), ("north_america", "easy", "green"),
    ("north_america", "intermediate", "blue"), ("north_america", "advanced", "black"),
    ("north_america", "expert", "black"), ("north_america", "freeride", "orange"),
    ("europe", "novice", "green"), ("europe", "easy", "blue"), ("europe", "intermediate", "red"),
    ("europe", "expert", "black"), ("europe", "extreme", "orange"),
    ("japan", "easy", "green"), ("japan", "intermediate", "red"), ("japan", "advanced", "black"),
    ("europe", None, "grey"), ("north_america", "something_new", "grey"),
])
def test_run_color_matches_openskidata(convention: str, difficulty: str | None, color: str) -> None:
    assert bb.run_color(convention, difficulty) == color


# --- hull ------------------------------------------------------------------------------------

def test_hull_is_area_polygon_when_it_covers_the_runs(gpkg: Path) -> None:
    b = bundle(build_fixture(gpkg), "wd-Q42")
    hull = hull_shape(b["hull"])
    # The polygon is a 3 km square: a point 1.4 km from any run is inside it ...
    assert contains(hull, ll(-1400, -1400, A_ORIGIN))
    # ... and a point just outside the square is not, even though it's near a run end.
    assert not contains(hull, ll(0, 1600, A_ORIGIN))


def test_hull_falls_back_to_buffered_convex_hull(gpkg: Path) -> None:
    b = bundle(build_fixture(gpkg), "osm-r200")
    hull = hull_shape(b["hull"])
    assert len(b["hull"]) == 1
    # Run along x=0 and T-bar along x=100, both from -500 to +500 m north.
    for e, n in [(0, 0), (0, 500), (100, -500), (50, 0)]:
        assert contains(hull, ll(e, n, B_ORIGIN))
    # Buffered 300 m: 250 m past the run end is in, 400 m is out.
    assert contains(hull, ll(0, 750, B_ORIGIN))
    assert contains(hull, ll(-250, 0, B_ORIGIN))
    assert not contains(hull, ll(0, 900, B_ORIGIN))
    assert not contains(hull, ll(-400, 0, B_ORIGIN))


def test_hull_joins_a_polygon_that_misses_its_runs(gpkg: Path) -> None:
    b = bundle(build_fixture(gpkg), "osm-w400")
    hull = hull_shape(b["hull"])
    # The 200 m base-area polygon is still in, and so is the run 2 km north of it.
    assert contains(hull, ll(-90, -90, H_ORIGIN))
    assert contains(hull, ll(0, 1900, H_ORIGIN))
    assert contains(hull, ll(0, 2250, H_ORIGIN))


def test_index_hull_is_coarser_but_still_holds_the_area(gpkg: Path) -> None:
    result = build_fixture(gpkg)
    index = json.loads(bb.build_index(result, "x"))
    entry = next(a for a in index["areas"] if a["key"] == "osm-r200")
    hull = hull_shape(entry["hull"])
    assert contains(hull, ll(0, 0, B_ORIGIN))
    assert sum(len(bb.decode_line(r)) for r in entry["hull"]) <= sum(
        len(bb.decode_line(r)) for r in bundle(result, "osm-r200")["hull"])


# --- stable keys ----------------------------------------------------------------------------

def test_keys_are_stable_across_rebuilds(tmp_path: Path) -> None:
    first = build_fixture(write_fixture_gpkg(tmp_path / "one.gpkg", default_fids("build1")))
    second = build_fixture(write_fixture_gpkg(tmp_path / "two.gpkg", default_fids("build2")))
    assert set(first.areas) == set(second.areas) == EXPECTED_KEYS
    # OpenSkiData's feature ids changed; nothing we publish did.
    for key in EXPECTED_KEYS:
        assert first.areas[key].raw == second.areas[key].raw
    fids = set(default_fids("build1").values()) | set(default_fids("build2").values())
    for out in first.areas.values():
        text = out.raw.decode()
        assert not any(f in text for f in fids)


def test_area_key_rules() -> None:
    osm_src = json.dumps([{"id": "way/918681867", "type": "openstreetmap"}, {"id": 229, "type": "skimap.org"}])
    assert bb.area_key("Q3821979", osm_src) == "wd-Q3821979"
    assert bb.area_key(None, osm_src) == "osm-w918681867"
    assert bb.area_key("not-a-qid", osm_src) == "osm-w918681867"
    rel = json.dumps([{"id": "way/5", "type": "openstreetmap"}, {"id": "relation/9", "type": "openstreetmap"}])
    assert bb.area_key(None, rel) == "osm-r9"  # a relation outranks a way
    assert bb.area_key(None, json.dumps([{"id": 229, "type": "skimap.org"}])) == "sm-229"
    assert bb.area_key(None, "[]", ["w30", "w4", "n1"]) == "gen-w4"
    assert bb.area_key(None, "[]", ["w30", "w4"], {"w4"}) == "gen-w30"
    assert bb.area_key(None, "[]", ["w4"], {"w4"}) == "gen-w4"
    assert bb.area_key(None, "[]", []) is None


def test_generated_areas_sharing_a_run_get_distinct_keys(gpkg: Path) -> None:
    result = build_fixture(gpkg)
    assert {"gen-w300", "gen-w310"} <= set(result.areas)
    assert "gen-w250" not in result.areas
    # The shared run is in both bundles.
    for key in ("gen-w300", "gen-w310"):
        assert "w250" in [r["osm_id"] for r in bundle(result, key)["runs"]]


# --- lift heights: `alt_q` --------------------------------------------------------------------
# Every test here gets its tile answers from a FakeProbe (conftest); nothing reaches Mapterhorn.

BAD_WAYS = (9002, 9003, 9004, 9005, 9008, 9009)   # Lima Lifts' lifts the rules call "bad"


def lima(result: bb.BuildResult) -> dict[int, dict[str, Any]]:
    """Lima Lifts' lifts by OSM way number."""
    return {int(lf["osm_id"][1:]): lf for lf in bundle(result, LIMA)["lifts"]}


def asked_tiles(probe: FakeProbe, z: int = 14) -> set[tuple[int, int]]:
    return {(x, y) for zz, x, y in probe.calls if zz == z}


def test_builder_version_3_forces_a_rebuild() -> None:
    assert bb.BUILDER_VERSION == 3
    assert not bb.is_unchanged({"osd_build": "b", "builder": 2}, "b")


def test_every_lift_ends_with_alt_q_and_nothing_else_moved(gpkg: Path, offline: FakeProbe) -> None:
    result = build_fixture(gpkg, probe=offline)
    lifts = 0
    for key in result.areas:
        b = bundle(result, key)
        assert list(b) == ["v", "key", "name", "website", "convention", "bbox", "hull", "min_alt",
                           "max_alt", "runs", "lifts", "license", "attribution"]
        for run in b["runs"]:
            assert list(run) == ["osm_id", "name", "ref", "difficulty", "color", "oneway", "geom"]
        for lift in b["lifts"]:
            assert list(lift) == LIFT_KEYS            # the new key is last
            assert lift["alt_q"] in bb.ALT_QUALITIES
            lifts += 1
    assert lifts == 2 + len(L_LIFTS)
    assert bb.ALT_QUALITIES == ("fine", "medium", "coarse", "bad", "override")


@pytest.mark.parametrize(("lift_type", "bottom", "top", "length_m", "why"), [
    ("chair_lift", 2000.0, 2400.0, 1000.0, None),
    ("chair_lift", None, 2400.0, 1000.0, "missing"),
    ("t-bar", 2000.0, None, 1000.0, "missing"),
    ("funicular", None, None, 1000.0, "missing"),
    ("funicular", 2000.0, 2400.0, 1000.0, "tunnel"),
    ("railway", 2000.0, 2400.0, 1000.0, "tunnel"),
    # A chair or cabin longer than 300 m that rises less than 10 m.
    ("chair_lift", 2000.0, 2009.9, 300.1, "flat"),
    ("gondola", 2000.0, 2005.0, 800.0, "flat"),
    ("cable_car", 2000.0, 2000.0, 800.0, "flat"),
    ("mixed_lift", 2000.0, 1996.0, 800.0, "flat"),    # 4 m lower at its "top": not reversed, still flat
    ("chair_lift", 2000.0, 2010.0, 300.1, None),      # rises 10 m
    ("chair_lift", 2000.0, 2005.0, 300.0, None),      # not longer than 300 m
    ("t-bar", 2000.0, 2005.0, 800.0, None),           # surface lifts aren't in the flat rule
    ("magic_carpet", 2000.0, 2001.0, 400.0, None),
    (None, 2000.0, 2005.0, 800.0, None),
    # Rise over straight-line distance above 0.8, whatever the type.
    ("chair_lift", 2000.0, 2400.0, 500.0, None),      # exactly 0.8
    ("chair_lift", 2000.0, 2400.1, 500.0, "steep"),
    ("cable_car", 2000.0, 2900.0, 1000.0, "steep"),
    ("platter", 2000.0, 2090.0, 100.0, "steep"),
    (None, 2000.0, 2001.0, 0.0, "steep"),             # both ends on one spot
])
def test_lift_height_problem_rules(lift_type: str | None, bottom: float | None, top: float | None,
                                   length_m: float, why: str | None) -> None:
    assert bb.lift_height_problem(lift_type, bottom, top, length_m) == why


def test_ground_distance_is_in_metres() -> None:
    assert bb.ground_distance_m(40.0, -111.5, 40.0, -111.5) == 0.0
    assert bb.ground_distance_m(40.0, -111.5, 40.01, -111.5) == pytest.approx(1111.95, abs=0.01)
    (lon_a, lat_a), (lon_b, lat_b) = ll(0, 0, L_ORIGIN), ll(0, 1000, L_ORIGIN)
    assert bb.ground_distance_m(lat_a, lon_a, lat_b, lon_b) == pytest.approx(1000.0, abs=0.01)


@pytest.mark.parametrize(("lat", "lon", "z", "xy"), [
    # Checked against tiles.mapterhorn.com on 2026-12-04 (HEAD requests):
    (40.6447, -111.4967, 14, (3117, 6164)),    # Park City: 200
    (40.6447, -111.4967, 13, (1558, 3082)),
    (-36.5045, 148.3050, 14, (14941, 9978)),   # Thredbo: 404 at z14 and z13, 200 at z12
    (-36.5045, 148.3050, 12, (3735, 2494)),
    (60.9605, -149.0981, 14, (1406, 4669)),    # Alyeska: 404 at z14 ...
    (60.9605, -149.0981, 13, (703, 2334)),     # ... 200 at z13
    (0.0, 0.0, 1, (1, 1)),
    (85.0511, -180.0, 14, (0, 0)),
    (-89.9, 179.9999, 3, (7, 7)),              # past Web Mercator's edge: clamped
])
def test_tile_xy_is_the_usual_tile_numbering(lat: float, lon: float, z: int, xy: tuple[int, int]) -> None:
    assert bb.tile_xy(lat, lon, z) == xy
    if z > 0:   # a tile's parent is one level up, at half the numbers
        x, y = xy
        assert bb.tile_xy(lat, lon, z - 1) == (x >> 1, y >> 1)


def test_bad_lifts_are_marked_and_never_probed(gpkg: Path, offline: FakeProbe) -> None:
    result = build_fixture(gpkg, probe=offline)
    lifts = lima(result)
    assert {way: lifts[way]["alt_q"] for way in BAD_WAYS} == dict.fromkeys(BAD_WAYS, "bad")
    assert result.stats["lift_bad_reasons"] == {"flat": 2, "missing": 1, "steep": 1, "tunnel": 2}
    # A flat chair under 300 m and a flat surface lift are rated by the terrain like any other.
    assert lifts[9006]["alt_q"] == "fine" and lifts[9007]["alt_q"] == "fine"
    # A "bad" lift stays in the bundle with the heights the source has, a missing one as null.
    assert (lifts[9009]["bottom_alt"], lifts[9009]["top_alt"]) == (None, 2400.0)
    assert (lifts[9002]["bottom_alt"], lifts[9002]["top_alt"]) == (2000.0, 2400.0)
    assert len(lifts) == len(L_LIFTS)
    # Nothing is asked about a lift that is "bad" anyway.
    for way in BAD_WAYS:
        assert not asked_tiles(offline) & set(lift_tiles(way))
    assert asked_tiles(offline) >= set(lift_tiles(9001))
    assert result.stats["lift_alt_q"] == {"fine": 10, "medium": 0, "coarse": 0, "bad": 6,
                                          "override": 0, "unrated": 0}


def test_alt_q_follows_the_coarser_station_and_each_tile_is_asked_once(
        gpkg: Path, offline: FakeProbe, tmp_path: Path) -> None:
    offline.set_level(lift_tiles(9011), 13)     # both stations on 10 m terrain
    offline.set_level(lift_tiles(9012), 12)     # both on the 30 m model only
    low, high = lift_tiles(9013)
    assert low != high
    offline.set_level((high,), 13)              # one station fine, the other on 10 m terrain
    cache_file = tmp_path / "cache" / "tiles.json"
    result = build_fixture(gpkg, probe=offline, tile_cache=bb.TileCache(cache_file))
    lifts = lima(result)
    assert lifts[9001]["alt_q"] == "fine"
    assert lifts[9011]["alt_q"] == "medium"
    assert lifts[9012]["alt_q"] == "coarse"
    assert lifts[9013]["alt_q"] == "medium"
    assert bundle(result, "wd-Q42")["lifts"][0]["alt_q"] == "fine"

    # z14 first, z13 only where z14 has no tile, and each tile once.
    assert len(offline.calls) == len(set(offline.calls))
    assert {z for z, _x, _y in offline.calls} == {13, 14}
    assert asked_tiles(offline, 13) == {(x >> 1, y >> 1) for x, y in (*lift_tiles(9011), *lift_tiles(9012), high)}
    assert result.stats["tile_probes"] == len(offline.calls)
    assert result.stats["tile_probe_failures"] == 0

    # The answers are kept per tile, so a later build (another process) asks nothing.
    saved = json.loads(cache_file.read_text())
    assert saved["v"] == 1 and len(saved["tiles"]) == len(offline.calls)
    x, y = lift_tiles(9012)[0]
    assert saved["tiles"][f"14/{x}/{y}"] is False and saved["tiles"][f"13/{x >> 1}/{y >> 1}"] is False
    x, y = lift_tiles(9001)[0]
    assert saved["tiles"][f"14/{x}/{y}"] is True and f"13/{x >> 1}/{y >> 1}" not in saved["tiles"]
    again = FakeProbe(default=False)   # would call everything "coarse" if it were asked
    second = build_fixture(gpkg, probe=again, tile_cache=bb.TileCache(cache_file))
    assert again.calls == []
    assert {k: a.raw for k, a in second.areas.items()} == {k: a.raw for k, a in result.areas.items()}


def test_a_failing_probe_leaves_the_lift_unrated_and_is_asked_again(
        gpkg: Path, offline: FakeProbe, tmp_path: Path) -> None:
    offline.set_level(lift_tiles(9014), None)            # no answer at z14
    for x, y in lift_tiles(9012):                        # no tile at z14, then no answer at z13
        offline.answers[(14, x, y)] = False
        offline.answers[(13, x >> 1, y >> 1)] = None
    cache_file = tmp_path / "tiles.json"
    cache = bb.TileCache(cache_file)
    result = build_fixture(gpkg, probe=offline, tile_cache=cache)
    lifts = lima(result)
    assert lifts[9014]["alt_q"] is None and lifts[9012]["alt_q"] is None
    assert list(lifts[9014]) == LIFT_KEYS                # the key is there, as null
    assert lifts[9001]["alt_q"] == "fine" and lifts[9002]["alt_q"] == "bad"   # the rest is untouched
    assert result.stats["lift_alt_q"]["unrated"] == 2
    failed = {(14, x, y) for x, y in lift_tiles(9014)} | {(13, x >> 1, y >> 1) for x, y in lift_tiles(9012)}
    assert result.stats["tile_probe_failures"] == len(failed)
    assert bb.unrated_share(result) == pytest.approx(2 / 10)   # of the lifts that need tiles; "bad" ones don't

    # A tile that got no answer isn't remembered, so the next build asks about it again
    # (and about nothing else).
    for z, x, y in failed:
        assert cache.get(z, x, y) is None
    retry = FakeProbe()
    second = build_fixture(gpkg, probe=retry, tile_cache=bb.TileCache(cache_file))
    assert set(retry.calls) == failed
    assert lima(second)[9014]["alt_q"] == "fine" and lima(second)[9012]["alt_q"] == "medium"


def test_probe_stops_asking_when_the_server_is_down(gpkg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bb, "PROBE_GIVE_UP", 3)
    monkeypatch.setattr(bb, "PROBE_WORKERS", 1)
    down = FakeProbe(default=None)
    result = build_fixture(gpkg, probe=down)
    assert len(down.calls) == 3                          # then nothing more was sent
    assert result.stats["tile_probes"] == 3 and result.stats["tile_probe_failures"] == 3
    assert result.stats["lift_alt_q"] == {"fine": 0, "medium": 0, "coarse": 0, "bad": 6,
                                          "override": 0, "unrated": 10}
    assert bb.unrated_share(result) == 1.0


def test_tile_answers_are_saved_while_the_probe_runs(gpkg: Path, tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """A first run that dies partway (the workflow's time limit) keeps what it learned."""
    monkeypatch.setattr(bb, "PROBE_SAVE_EVERY", 2)
    monkeypatch.setattr(bb, "PROBE_WORKERS", 1)

    class Dies(FakeProbe):
        def __call__(self, z: int, x: int, y: int) -> bool | None:
            if len(self.calls) >= 5:
                raise RuntimeError("killed")
            return super().__call__(z, x, y)

    probe = Dies()
    cache_file = tmp_path / "tiles.json"
    with pytest.raises(RuntimeError, match="killed"):
        build_fixture(gpkg, probe=probe, tile_cache=bb.TileCache(cache_file))
    saved = json.loads(cache_file.read_text())["tiles"]
    assert len(saved) == 4 and set(saved.values()) == {True}   # the two full batches of 2
    assert set(saved) <= {f"{z}/{x}/{y}" for z, x, y in probe.calls}


def test_tile_cache_file_round_trips_and_survives_junk(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "tiles.json"
    cache = bb.TileCache(path)
    assert cache.known == {}
    cache.save()
    assert not path.exists()                              # nothing learned, nothing written
    cache.put(14, 1, 2, True)
    cache.put(13, 0, 1, False)
    cache.save()
    assert json.loads(path.read_text()) == {"v": 1, "tiles": {"13/0/1": False, "14/1/2": True}}
    again = bb.TileCache(path)
    assert (again.get(14, 1, 2), again.get(13, 0, 1), again.get(14, 9, 9)) == (True, False, None)
    for junk in ("not json", "[1, 2]", '{"v": 99, "tiles": {"14/1/2": true}}',
                 '{"v": 1, "tiles": {"14/1/2": "yes"}}', '{"v": 1}'):
        path.write_text(junk)
        assert bb.TileCache(path).known == {}             # starts empty instead of failing the build
    assert bb.TileCache().known == {}
    bb.TileCache().save()                                 # no path: kept in memory only


def test_without_a_probe_lifts_are_rated_from_the_cache_only(gpkg: Path, tmp_path: Path) -> None:
    cold = lima(build_fixture(gpkg))
    assert {way: cold[way]["alt_q"] for way in BAD_WAYS} == dict.fromkeys(BAD_WAYS, "bad")   # no tiles needed
    assert all(cold[way]["alt_q"] is None for way in L_LIFTS if way not in BAD_WAYS)
    cache = bb.TileCache(tmp_path / "tiles.json")
    for x, y in lift_tiles(9001):
        cache.put(14, x, y, True)
    for x, y in lift_tiles(9011):
        cache.put(14, x, y, False)
        cache.put(13, x >> 1, y >> 1, True)
    for x, y in lift_tiles(9012):
        cache.put(14, x, y, False)                        # z13 never asked: still unknown
    warm = lima(build_fixture(gpkg, tile_cache=cache))
    assert (warm[9001]["alt_q"], warm[9011]["alt_q"], warm[9012]["alt_q"], warm[9014]["alt_q"]) == (
        "fine", "medium", None, None)


def test_override_replaces_the_heights_after_the_line_is_oriented(
        gpkg: Path, offline: FakeProbe, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(bb.LIFT_ALT_OVERRIDES, "w9010", (2010.04, 2395.06, "resort survey, 2026-12-01"))
    monkeypatch.setitem(bb.LIFT_ALT_OVERRIDES, "w9002", (1990, 2410, "a funicular with surveyed stations"))
    monkeypatch.setitem(bb.LIFT_ALT_OVERRIDES, "w9009", (2001.0, 2399.0, "fills the missing height"))
    result = build_fixture(gpkg, probe=offline)
    lifts = lima(result)
    lift = lifts[9010]
    assert (lift["bottom_alt"], lift["top_alt"], lift["alt_q"]) == (2010.0, 2395.1, "override")
    assert list(lift) == LIFT_KEYS
    # OSM draws this lift top -> bottom. The line is still turned round by the source's
    # heights, so `geom` runs bottom -> top and the override's bottom is its first point.
    lon, lat = ll(45000, 0, L_ORIGIN)
    assert bb.decode_line(lift["geom"])[0] == pytest.approx((lat, lon), abs=1e-5)
    # An override outranks the rules that would call the lift "bad".
    assert (lifts[9002]["bottom_alt"], lifts[9002]["top_alt"], lifts[9002]["alt_q"]) == (1990.0, 2410.0, "override")
    assert (lifts[9009]["bottom_alt"], lifts[9009]["top_alt"], lifts[9009]["alt_q"]) == (2001.0, 2399.0, "override")
    # No terrain tile is asked about for an overridden lift.
    assert not asked_tiles(offline) & set(lift_tiles(9010))
    # Every other lift is exactly as it is without the overrides.
    with monkeypatch.context() as plain:
        for key in ("w9010", "w9002", "w9009"):
            plain.delitem(bb.LIFT_ALT_OVERRIDES, key)
        before = lima(build_fixture(gpkg, probe=FakeProbe()))
    assert {w: lifts[w] for w in L_LIFTS if w not in (9010, 9002, 9009)} == {
        w: before[w] for w in L_LIFTS if w not in (9010, 9002, 9009)}
    assert (before[9010]["bottom_alt"], before[9010]["top_alt"], before[9010]["alt_q"]) == (2000.0, 2400.0, "fine")
    assert result.stats["lift_alt_q"]["override"] == 3


def test_excluded_lift_is_bad_and_keeps_its_heights(gpkg: Path, offline: FakeProbe,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(bb.LIFT_ALT_EXCLUDE, "w9001", "the top station is drawn 80 m short")
    result = build_fixture(gpkg, probe=offline)
    lift = lima(result)[9001]
    assert (lift["bottom_alt"], lift["top_alt"], lift["alt_q"]) == (2000.0, 2400.0, "bad")
    assert not asked_tiles(offline) & set(lift_tiles(9001))
    assert result.stats["lift_bad_reasons"]["excluded"] == 1
    assert lima(result)[9011]["alt_q"] == "fine"          # nobody else is touched


def test_lift_height_tables_are_checked(gpkg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bb.check_lift_alt_tables()                            # the tables as shipped
    bad_overrides: list[tuple[Any, Any]] = [
        ("w1", (2400.0, 2000.0, "upside down")),
        ("w1", (2000.0, 2000.0, "no rise")),
        ("w1", (2000.0, float("nan"), "not a number")),
        ("w1", (2000.0, True, "a bool")),
        ("w1", (2000.0, 2400.0, " ")),                    # no source
        ("w1", (2000.0, 2400.0)),
        ("w1", [2000.0, 2400.0, "a list"]),
        ("way/1", (2000.0, 2400.0, "not an osm_id")),
        ("w01", (2000.0, 2400.0, "not an osm_id")),
    ]
    for key, entry in bad_overrides:
        with monkeypatch.context() as m:
            m.setitem(bb.LIFT_ALT_OVERRIDES, key, entry)
            with pytest.raises(ValueError, match="lift height tables"):
                bb.check_lift_alt_tables()
    for key, reason in [("w1", ""), ("1", "not an osm_id"), ("w1", None)]:
        with monkeypatch.context() as m:
            m.setitem(bb.LIFT_ALT_EXCLUDE, key, reason)
            with pytest.raises(ValueError, match="lift height tables"):
                bb.check_lift_alt_tables()
    with monkeypatch.context() as m:
        m.setitem(bb.LIFT_ALT_OVERRIDES, "w7", (2000.0, 2400.0, "survey"))
        m.setitem(bb.LIFT_ALT_EXCLUDE, "w7", "and excluded too")
        with pytest.raises(ValueError, match="both"):
            bb.check_lift_alt_tables()
        with pytest.raises(ValueError, match="both"):     # a build stops before it reads anything
            build_fixture(gpkg)
    with monkeypatch.context() as m:                      # relations and nodes are fine ids too
        m.setitem(bb.LIFT_ALT_OVERRIDES, "r12", (2000, 2400.5, "survey, 2026-12-01"))
        m.setitem(bb.LIFT_ALT_EXCLUDE, "n3", "a reason")
        bb.check_lift_alt_tables()


def test_town_lift_is_excluded(tmp_path: Path, offline: FakeProbe, monkeypatch: pytest.MonkeyPatch) -> None:
    """The one exclusion shipped: Park City's Town Lift (`w10159691`), whose mapped rise is
    about 17 m short of the published one. It comes out "bad" with its heights as mapped."""
    assert "1,232 ft" in bb.LIFT_ALT_EXCLUDE["w10159691"] and "1,177 ft" in bb.LIFT_ALT_EXCLUDE["w10159691"]
    assert "w10159691" not in bb.LIFT_ALT_OVERRIDES       # only the rise is published: nothing to override with
    ends = ((70000, 0), (70000, 2000))                    # 5 km past Lima Lifts' last lift
    town = {"status": "operating", "lift_type": "chair_lift", "name": "Town Lift",
            "sources": json.dumps([{"id": "way/10159691", "type": "openstreetmap"}]),
            "ski_area_ids": default_fids()["L"],
            "geom": shapely.to_wkb(shapely.LineString(
                [(*ll(*end, L_ORIGIN), z) for end, z in zip(ends, (2131.2, 2489.9))]))}
    gpkg = write_fixture_gpkg(tmp_path / "town.gpkg", extra_lifts=[town])
    town_tiles = {bb.tile_xy(lat, lon, 14) for lon, lat in (ll(*end, L_ORIGIN) for end in ends)}

    result = build_fixture(gpkg, probe=offline)
    lift = lima(result)[10159691]
    assert list(lift) == LIFT_KEYS
    assert (lift["name"], lift["type"]) == ("Town Lift", "chair_lift")
    assert (lift["bottom_alt"], lift["top_alt"], lift["alt_q"]) == (2131.2, 2489.9, "bad")
    assert result.stats["lift_bad_reasons"]["excluded"] == 1
    assert not asked_tiles(offline) & town_tiles          # an excluded lift is never probed
    assert lima(result)[9001]["alt_q"] == "fine"          # nobody else is touched

    # It is the table that does it: without the entry the same lift is rated like any other.
    monkeypatch.delitem(bb.LIFT_ALT_EXCLUDE, "w10159691")
    plain = lima(build_fixture(gpkg, probe=offline))[10159691]
    assert (plain["bottom_alt"], plain["top_alt"], plain["alt_q"]) == (2131.2, 2489.9, "fine")
    assert asked_tiles(offline) >= town_tiles


def test_readme_and_page_document_lift_heights() -> None:
    readme = (Path(bb.__file__).parent / "README.md").read_text()
    page = (Path(bb.__file__).parent / "index.html").read_text()
    assert "### Lift heights" in readme and '<h3 id="lift-heights">Lift heights</h3>' in page
    for quality in bb.ALT_QUALITIES:
        assert f"`{quality}`" in readme and f"<code>{quality}</code>" in page
    for name in ("alt_q", "LIFT_ALT_OVERRIDES", "LIFT_ALT_EXCLUDE"):
        assert f"`{name}`" in readme and f"<code>{name}</code>" in page
    # Every override and exclusion has a table row in both, with where it came from.
    listed = {**{k: v[2] for k, v in bb.LIFT_ALT_OVERRIDES.items()}, **bb.LIFT_ALT_EXCLUDE}
    assert "w10159691" in listed
    for key, why in listed.items():
        assert any(f"`{key}`" in row and why in row for row in readme.splitlines()), key
        assert any(f"<code>{key}</code>" in row and html.escape(why, quote=False) in row
                   for row in page.split("<tr>")), key


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def test_head_tile_is_one_head_request_read_by_its_status(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real probe, with ``urlopen`` scripted: nothing is sent."""
    seen: list[tuple[str, str, str | None, float | None]] = []
    script: list[Any] = []
    naps: list[float] = []

    def urlopen(req: Any, timeout: float | None = None) -> FakeResponse:
        seen.append((req.get_method(), req.full_url, req.get_header("User-agent"), timeout))
        step = script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return FakeResponse(step)

    def http_error(code: int) -> urllib.error.HTTPError:
        return urllib.error.HTTPError("https://tiles.example/", code, "status", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(bb.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(bb.time, "sleep", naps.append)

    script[:] = [200]
    assert REAL_HEAD_TILE(14, 3117, 6164) is True
    assert seen == [("HEAD", "https://tiles.mapterhorn.com/14/3117/6164.webp", bb.USER_AGENT, bb.PROBE_TIMEOUT_S)]
    script[:] = [http_error(404)]
    assert REAL_HEAD_TILE(14, 14941, 9978) is False
    assert naps == [] and len(seen) == 2                  # a 200 or a 404 is one request, no waiting

    # Anything else is tried PROBE_TRIES times, with a pause between, then it is "no answer".
    assert bb.PROBE_TRIES == 3
    for failures in ([http_error(500), http_error(503), http_error(429)],
                     [urllib.error.URLError("no route"), TimeoutError("slow"), ConnectionResetError()],
                     [204, 301, 403]):
        seen.clear()
        naps.clear()
        script[:] = list(failures)
        assert REAL_HEAD_TILE(13, 703, 2334) is None
        assert len(seen) == 3 and script == [] and len(naps) == 2

    # ... unless a later try gets an answer.
    script[:] = [http_error(503), 200]
    assert REAL_HEAD_TILE(13, 703, 2334) is True
    script[:] = [ConnectionResetError(), http_error(502), http_error(404)]
    assert REAL_HEAD_TILE(13, 7470, 4989) is False
    assert script == []


def test_summary_reports_lift_heights(gpkg: Path, offline: FakeProbe) -> None:
    offline.set_level(lift_tiles(9014), None)
    result = build_fixture(gpkg, probe=offline)
    text = "\n".join(bb.summary_lines(result))
    assert ("lift heights (alt_q): 9 fine, 0 medium, 0 coarse, 6 bad, 0 override, 1 unrated "
            "(bad: 2 flat, 1 missing, 1 steep, 2 tunnel)") in text
    failed = len(set(lift_tiles(9014)))
    assert (f"terrain tiles: {len(offline.calls)} asked about, {failed} without an answer "
            "(10.0% of the lifts that need them left unrated)") in text


def test_upload_is_refused_when_lift_heights_cannot_be_rated(
        gpkg: Path, metadata_file: Path, tmp_path: Path, offline: FakeProbe,
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeS3()
    install_fake_boto3(monkeypatch, fake)
    offline.default = None                                # Mapterhorn is down
    args = ["--gpkg", str(gpkg), "--metadata", str(metadata_file)]
    assert bb.cli([*args, "--upload"]) == 3
    assert fake.puts == []
    err = capsys.readouterr().err
    assert "::error::100.0% of the lift heights" in err and "Nothing was uploaded" in err

    # A local build is still written, with those lifts unrated ...
    out = tmp_path / "out"
    assert bb.cli([*args, "--out", str(out)]) == 0
    lifts = json.loads((out / "v1/areas/osm-w900.json").read_text())["lifts"]
    assert {lf["alt_q"] for lf in lifts} == {None, "bad"}
    # ... and --allow-unrated uploads anyway.
    assert bb.cli([*args, "--upload", "--allow-unrated"]) == 0
    assert fake.puts[-1]["Key"] == bb.BUILD_KEY


def test_a_few_unrated_lifts_do_not_stop_the_upload(
        gpkg: Path, metadata_file: Path, offline: FakeProbe, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeS3()
    install_fake_boto3(monkeypatch, fake)
    offline.set_level(lift_tiles(9014), None)             # 1 of the 10 lifts that need tiles
    args = ["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--upload"]
    assert bb.MAX_UNRATED == 0.02
    assert bb.cli(args) == 3                              # 10% is over 2%
    assert fake.puts == []
    monkeypatch.setattr(bb, "MAX_UNRATED", 0.10)          # not *over* 10%: goes up
    assert bb.cli(args) == 0
    lima_lifts = json.loads(gzip.decompress(fake.objects["v1/areas/osm-w900.json"]["Body"]))["lifts"]
    by_id = {lf["osm_id"]: lf["alt_q"] for lf in lima_lifts}
    assert by_id["w9014"] is None and by_id["w9001"] == "fine"


def test_no_probe_sends_nothing(gpkg: Path, metadata_file: Path, tmp_path: Path, offline: FakeProbe) -> None:
    out, cache_file = tmp_path / "out", tmp_path / "tiles.json"
    args = ["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--out", str(out),
            "--tile-cache", str(cache_file), "--force"]

    def lima_alt_q() -> dict[str, str | None]:
        return {lf["osm_id"]: lf["alt_q"] for lf in json.loads((out / "v1/areas/osm-w900.json").read_text())["lifts"]}

    assert bb.cli([*args, "--no-probe"]) == 0
    assert offline.calls == [] and not cache_file.exists()
    assert lima_alt_q()["w9001"] is None and lima_alt_q()["w9002"] == "bad"   # the rules need no tiles
    # A normal run asks, and keeps the answers in --tile-cache ...
    assert bb.cli(args) == 0
    asked = len(offline.calls)
    assert asked > 0 and len(json.loads(cache_file.read_text())["tiles"]) == asked
    assert lima_alt_q()["w9001"] == "fine"
    # ... which is all a later --no-probe run (or any run) needs.
    assert bb.cli([*args, "--no-probe"]) == 0
    assert bb.cli(args) == 0
    assert len(offline.calls) == asked
    assert lima_alt_q()["w9001"] == "fine"


def test_only_asks_about_that_areas_lifts(gpkg: Path, metadata_file: Path, tmp_path: Path,
                                          offline: FakeProbe, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--out", str(tmp_path / "out")]
    assert bb.cli([*args, "--only", "wd-Q42"]) == 0
    assert json.loads(capsys.readouterr().out)["lift_alt_q"] == {"fine": 1}
    payday_ends = [ll(300, 1000, A_ORIGIN), ll(300, -300, A_ORIGIN)]
    assert set(offline.calls) == {(14, *bb.tile_xy(lat, lon, 14)) for lon, lat in payday_ends}
    # The default cache file (next to the script; here a temporary one) now holds them.
    assert len(json.loads(bb.TILE_CACHE_PATH.read_text())["tiles"]) == len(set(offline.calls))
    offline.calls.clear()
    assert bb.cli([*args, "--only", LIMA]) == 0
    assert json.loads(capsys.readouterr().out)["lift_alt_q"] == {"fine": 8, "bad": 6}
    assert asked_tiles(offline) == {t for way in L_LIFTS if way not in BAD_WAYS for t in lift_tiles(way)}


# --- failing loudly ---------------------------------------------------------------------------

def test_missing_column_fails_loudly(tmp_path: Path, metadata_file: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = write_fixture_gpkg(tmp_path / "bad.gpkg", drop_columns={"runs_linestring": ["difficulty"]})
    with pytest.raises(bb.SchemaError, match=r"runs_linestring.*difficulty"):
        bb.load_source(bad)
    out = tmp_path / "out"
    code = bb.cli(["--gpkg", str(bad), "--metadata", str(metadata_file), "--out", str(out)])
    assert code == 2
    assert "::error::" in capsys.readouterr().err
    assert not (out / bb.INDEX_KEY).exists() and not (out / bb.BUILD_KEY).exists()


def test_missing_layer_fails_loudly(tmp_path: Path) -> None:
    bad = write_fixture_gpkg(tmp_path / "bad.gpkg", drop_layers=("lifts_linestring",))
    with pytest.raises(bb.SchemaError, match="lifts_linestring"):
        bb.check_schema(bad)


def test_unexpected_source_ids_fail_loudly() -> None:
    with pytest.raises(bb.SchemaError):
        bb.osm_ref('[{"id": "way:12", "type": "openstreetmap"}]')
    with pytest.raises(bb.SchemaError):
        bb.osm_ref("not json")


def test_too_few_areas_is_refused(gpkg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bb, "MIN_AREAS", 1000)
    with pytest.raises(bb.SchemaError, match="refusing to publish"):
        build_fixture(gpkg)


# --- skip when unchanged --------------------------------------------------------------------------

def test_skip_when_unchanged_locally(gpkg: Path, metadata_file: Path, tmp_path: Path,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "out"
    args = ["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--out", str(out)]
    assert bb.cli(args) == 0
    build_info = json.loads((out / bb.BUILD_KEY).read_text())
    assert build_info["osd_build"] == METADATA["run"]["finishedAt"]
    assert build_info["builder"] == bb.BUILDER_VERSION
    assert build_info["areas"] == len(EXPECTED_KEYS)
    assert len(list((out / bb.AREAS_PREFIX).glob("*.json"))) == len(EXPECTED_KEYS)

    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("an unchanged build must not read the GeoPackage")

    monkeypatch.setattr(bb, "load_source", boom)
    assert bb.cli(args) == 0  # same OpenSkiData build: nothing read, nothing written

    # A new OpenSkiData build, or a new builder version, rebuilds.
    monkeypatch.undo()
    monkeypatch.setattr(bb, "MIN_AREAS", 1)
    newer = dict(METADATA, run={"finishedAt": "2026-11-20T01:00:00.000Z"})
    metadata_file.write_text(json.dumps(newer))
    assert bb.cli(args) == 0
    assert json.loads((out / bb.BUILD_KEY).read_text())["osd_build"] == "2026-11-20T01:00:00.000Z"
    assert bb.is_unchanged({"osd_build": "b", "builder": bb.BUILDER_VERSION}, "b")
    assert not bb.is_unchanged({"osd_build": "b", "builder": bb.BUILDER_VERSION - 1}, "b")
    assert not bb.is_unchanged(None, "b")


def test_skip_when_unchanged_in_r2_never_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeS3()
    fake.objects[bb.BUILD_KEY] = {"Body": gzip.compress(json.dumps(
        {"osd_build": METADATA["run"]["finishedAt"], "builder": bb.BUILDER_VERSION}).encode())}
    install_fake_boto3(monkeypatch, fake)
    monkeypatch.setattr(bb, "fetch_metadata", lambda url=bb.METADATA_URL: METADATA)

    def no_download(*_a: Any, **_k: Any) -> None:
        raise AssertionError("must not download when the build is unchanged")

    monkeypatch.setattr(bb, "download", no_download)
    assert bb.cli(["--upload"]) == 0
    assert fake.puts == []


def test_build_id_comes_from_metadata() -> None:
    assert bb.osd_build_id(METADATA) == "2026-11-13T01:41:53.171Z"
    fallback = bb.osd_build_id({"formatVersion": "16.0.0"})
    assert fallback.startswith("sha-") and fallback == bb.osd_build_id({"formatVersion": "16.0.0"})


# --- upload: gzip, headers, only what changed ---------------------------------------------------------

class FakeS3:
    """Just enough of boto3's S3 client for R2Store."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}
        self.puts: list[dict[str, Any]] = []

    def put_object(self, **kw: Any) -> dict[str, Any]:
        self.puts.append(kw)
        self.objects[kw["Key"]] = kw
        return {}

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803 (boto3 names)
        from botocore.exceptions import ClientError

        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "nope"}}, "GetObject")
        return {"Body": io.BytesIO(self.objects[Key]["Body"])}

    def get_paginator(self, name: str) -> Any:
        assert name == "list_objects_v2"
        fake = self

        class Paginator:
            def paginate(self, Bucket: str, Prefix: str) -> list[dict[str, Any]]:  # noqa: N803
                keys = sorted(k for k in fake.objects if k.startswith(Prefix))
                return [{"Contents": [{"Key": k} for k in keys[:2]]}, {"Contents": [{"Key": k} for k in keys[2:]]}]

        return Paginator()


def install_fake_boto3(monkeypatch: pytest.MonkeyPatch, fake: FakeS3) -> dict[str, Any]:
    import boto3

    seen: dict[str, Any] = {}

    def client(service: str, **kw: Any) -> FakeS3:
        seen.update(kw, service=service)
        return fake

    monkeypatch.setattr(boto3, "client", client)
    for name, value in {"R2_ACCOUNT_ID": "acct123", "R2_SKI_ACCESS_KEY_ID": "AKID",
                        "R2_SKI_SECRET_ACCESS_KEY": "SECRET", "R2_SKI_BUCKET": "homebound-ski"}.items():
        monkeypatch.setenv(name, value)
    return seen


def test_upload_is_gzip_with_headers_and_skips_unchanged(gpkg: Path, metadata_file: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeS3()
    seen = install_fake_boto3(monkeypatch, fake)
    assert bb.cli(["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--upload"]) == 0

    assert seen["service"] == "s3"
    assert seen["endpoint_url"] == "https://acct123.r2.cloudflarestorage.com"
    assert seen["aws_access_key_id"] == "AKID" and seen["aws_secret_access_key"] == "SECRET"
    assert seen["region_name"] == "auto"

    keys = [p["Key"] for p in fake.puts]
    assert sorted(keys[:-2]) == sorted(f"v1/areas/{k}.json" for k in EXPECTED_KEYS)
    assert keys[-2:] == ["v1/index.json", "v1/build.json"]  # build.json strictly last
    for put in fake.puts:
        assert put["Bucket"] == "homebound-ski"
        assert put["ContentType"] == "application/json"
        assert put["ContentEncoding"] == "gzip"
        assert put["CacheControl"] == "public, max-age=3600"
        assert put["Body"][:2] == b"\x1f\x8b"
        json.loads(gzip.decompress(put["Body"]))  # valid JSON inside
    alpha = json.loads(gzip.decompress(fake.objects["v1/areas/wd-Q42.json"]["Body"]))
    assert alpha["name"] == "Alpha Mountain"

    # Same data, new OpenSkiData build id: bundles are unchanged, so only the index and
    # build.json go up again.
    fake.puts.clear()
    metadata_file.write_text(json.dumps(dict(METADATA, run={"finishedAt": "2026-11-20T01:00:00.000Z"})))
    assert bb.cli(["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--upload"]) == 0
    assert [p["Key"] for p in fake.puts] == ["v1/index.json", "v1/build.json"]


def test_upload_rewrites_changed_and_missing_bundles(gpkg: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeS3()
    result = build_fixture(gpkg)
    store = bb.R2Store(fake, "b")
    bb.publish(store, result, METADATA, "build-1", workers=1)
    fake.puts.clear()

    # Someone deleted one object, and one area's content changed.
    del fake.objects["v1/areas/sm-77.json"]
    old = result.areas["osm-r200"]
    changed = old.raw.replace(b"Beta Hill", b"Beta Hill East")
    result.areas["osm-r200"] = bb.AreaOut(**{**old.__dict__, "raw": changed, "hash": bb.content_hash(changed)})
    result.areas["osm-r200"].index_entry["hash"] = bb.content_hash(changed)
    bb.publish(store, result, METADATA, "build-2", workers=4)
    assert sorted(p["Key"] for p in fake.puts[:-2]) == ["v1/areas/osm-r200.json", "v1/areas/sm-77.json"]


def test_shrinking_index_is_refused(gpkg: Path) -> None:
    fake = FakeS3()
    store = bb.R2Store(fake, "b")
    previous = {"areas": [{"key": f"k{i}", "hash": "x"} for i in range(20)]}
    fake.objects[bb.INDEX_KEY] = {"Body": gzip.compress(json.dumps(previous).encode())}
    result = build_fixture(gpkg)
    with pytest.raises(bb.PublishRefused):
        bb.publish(store, result, METADATA, "b1")
    assert fake.puts == []
    bb.publish(store, result, METADATA, "b1", allow_shrink=True)
    assert fake.puts[-1]["Key"] == bb.BUILD_KEY


def test_upload_needs_the_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("R2_ACCOUNT_ID", "R2_SKI_ACCESS_KEY_ID", "R2_SKI_SECRET_ACCESS_KEY", "R2_SKI_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit, match="R2_ACCOUNT_ID"):
        bb.R2Store.from_env()


# --- CLI ------------------------------------------------------------------------------------------------

def test_only_builds_one_area(gpkg: Path, metadata_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    assert bb.cli(["--gpkg", str(gpkg), "--metadata", str(metadata_file), "--only", "wd-Q42", "--out", str(out)]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["key"] == "wd-Q42"
    assert (stats["runs"], stats["named_runs"], stats["graded_runs"], stats["lifts"], stats["named_lifts"]) == (2, 1, 1, 1, 1)
    assert [p.name for p in (out / bb.AREAS_PREFIX).iterdir()] == ["wd-Q42.json"]
    assert not (out / bb.INDEX_KEY).exists()


def test_only_cannot_upload() -> None:
    with pytest.raises(SystemExit):
        bb.parse_args(["--only", "wd-Q42", "--upload"])
    with pytest.raises(SystemExit):
        bb.parse_args([])
