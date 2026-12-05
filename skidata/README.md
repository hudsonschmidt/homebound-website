# Homebound ski trail bundles

Homebound's ski mode names the runs and lifts you ride, and draws the resort's trail map
under your route. It does this with small per-resort files ("bundles") built from
[OpenSkiData](https://openskidata.org), the processed OpenStreetMap ski data behind
[OpenSkiMap.org](https://openskimap.org). This folder is the complete method that builds
them. It is published at <https://www.homeboundapp.com/skidata/>.

- **Bundles:** `https://ski.homeboundapp.com/v1/…` (see [Files](#files))
- **Script:** [`build_bundles.py`](build_bundles.py), run weekly by
  [`.github/workflows/ski-bundles.yml`](../.github/workflows/ski-bundles.yml)
- **Tests:** [`tests/`](tests/)

## Licence and attribution

The bundles are a **Derivative Database** of OpenSkiData, which is derived from
OpenStreetMap. They are made available under the
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/) (ODbL-1.0).
Every file says so in its `license` and `attribution` fields. The attribution is
OpenSkiData's required credit, in full:

    Data from OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL), Skimap.org, Who's On First, © Mapterhorn

Show it wherever the data is shown (on a map it may collapse behind an ⓘ).

This README and `build_bundles.py` are the method used to make the derivative database
(ODbL §4.6). The bundles contain no Homebound user data.

Sources and credits:

- Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) (ODbL)
  and [OpenSkiMap.org](https://openskimap.org) / OpenSkiData.
- Ski area records from [Skimap.org](https://skimap.org), via OpenSkiData (the `sm-` areas,
  and the names and websites of many others).
- Elevations © [Mapterhorn](https://mapterhorn.com/attribution), via OpenSkiData (lift
  `bottom_alt` / `top_alt`, area `min_alt` / `max_alt`). The script also asks Mapterhorn's
  tile server which terrain tiles exist, to say how good a lift's heights are (see
  [Lift heights](#lift-heights)); it downloads no tile.
- Places from [Who's On First](https://whosonfirst.org), which OpenSkiData uses to
  locate ski areas.

To fix a run or lift, edit OpenStreetMap: the change reaches OpenSkiData within a few days
and the bundles the following Monday.

### Display names

A few areas are published under a name other than their OpenStreetMap `name`, when that
name is one people wouldn't recognise. The table lives in `build_bundles.py`
(`DISPLAY_NAMES`) and applies to the bundle's `name` and its index entry's `name`:

| Area key | OpenStreetMap name | Published as | Why |
|---|---|---|---|
| `wd-Q3821979` | Park City Mountain Resort | Park City Mountain | The resort's own name since 2015 (parkcitymountain.com) |

The better fix is upstream: edit the area's `name` in OpenStreetMap (for Park City, way
[918681867](https://www.openstreetmap.org/way/918681867), the area tagged
`wikidata=Q3821979`; keep the old name as `old_name`). Once OpenSkiData carries the new
name, remove the entry here.

### Lift heights

A lift's `bottom_alt` and `top_alt` are terrain heights: OpenSkiData samples Mapterhorn's
terrain under the two ends of the lift's line. Homebound uses the rise between them to
correct a ski day's barometer altitude, so each lift also says how far its two heights can
be trusted, in `alt_q`. The first row that applies wins:

| `alt_q` | When |
|---|---|
| `bad` | The lift is in `LIFT_ALT_EXCLUDE` (below). |
| `override` | The lift is in `LIFT_ALT_OVERRIDES` (below): its heights come from that table, not from the terrain. |
| `bad` | A height is missing. Or the lift is a `funicular` or a `railway`: they run in tunnels and cuttings, so the terrain over the line isn't the track. Or it is a chair or cabin (`chair_lift`, `gondola`, `cable_car`, `mixed_lift`) more than 300 m long that rises less than 10 m: a transfer between base areas. Or it rises more than 0.8 m per metre of straight-line distance between its ends (about 39°): a line end or a height is wrong. |
| `fine` | Mapterhorn has a zoom 14 terrain tile under both stations: terrain data finer than about 5 m. |
| `medium` | Under the coarser station the finest tile is zoom 13: about 10 m. |
| `coarse` | Under the coarser station there is no zoom 14 or zoom 13 tile: only the worldwide 30 m model, which reads a lift's rise a little short. |
| `null` | Not rated: the tile server gave no answer for a station in this build. The next build asks again. |

Homebound trusts `fine` and `override` only. A reader should treat `null`, a missing
`alt_q` (files from before builder 3) and any value it doesn't know as "don't rely on the
heights".

**How the terrain is checked.** For each station the script works out the zoom 14 map tile
that holds it (the usual `z/x/y` numbering) and sends one `HEAD` request for
`https://tiles.mapterhorn.com/14/{x}/{y}.webp`. `200` means Mapterhorn has terrain that
fine there, `404` that it doesn't. After a `404` it asks the same about the zoom 13 tile
above it. No tile is downloaded.

- Each tile is asked about once. The answers are kept in a small JSON file (`--tile-cache`,
  by default `skidata/.tile-cache.json`); the workflow carries it from one run to the next
  with `actions/cache`. The first build asks about some 30,000 tiles, eight at a time;
  later builds ask only about tiles they haven't seen.
- An answer that is neither `200` nor `404` is tried three times. Then the lift is left
  unrated (`null`) for this build and the tile is asked about again in the next one.
- After 100 tiles without an answer the script stops asking. An upload is refused when
  more than 2% of the lifts that need the terrain check are unrated (exit code `3`), so a
  build made while the tile server is down doesn't publish lifts as unrated one week and
  rated the next.
- A tile found missing is not asked about again. When Mapterhorn adds finer terrain
  somewhere, delete the cache (GitHub: Actions → Caches → the `ski-tile-cache-…` entries;
  locally, the file) and the next build asks about every tile again.

**Overrides and exclusions.** Two tables in `build_bundles.py`, keyed by the lift's
`osm_id`, so they apply in every bundle the lift is in:

- `LIFT_ALT_OVERRIDES = {"w123": (bottom_m, top_m, "source, date")}` replaces the two
  heights. They go on the line after it has been oriented (Method, step 6), bottom first.
- `LIFT_ALT_EXCLUDE = {"w456": "reason"}` marks the lift `bad` and leaves its heights as
  the source has them.

Overrides:

| Lift | Area | Terrain heights | Published as | Source |
|---|---|---|---|---|
| *none yet* | | | | |

Exclusions:

| Lift | Area | Why |
|---|---|---|
| `w10159691` Town Lift | Park City Mountain (`wd-Q3821979`) | published vertical rise 1,232 ft (Lift Blog lift database, read 2026-12-04) against 1,177 ft mapped; which station is off is not known |

The better fix is upstream, after which the entry can go. A line end drawn in the wrong
place is fixed in the lift's OpenStreetMap geometry (changing its `ele` tag does nothing:
OpenSkiData samples the terrain, it doesn't read the tag). Wrong terrain is reported to
[Mapterhorn](https://mapterhorn.com).

## Method

Every Monday at 09:00 UTC (and when run by hand):

1. **Check.** Fetch <https://tiles.openskimap.org/metadata.json>. The OpenSkiData build id
   is its `run.finishedAt`. If it equals `osd_build` in the published `v1/build.json`
   **and** `builder` there equals the script's `BUILDER_VERSION`, stop: nothing changed.
2. **Download** <https://tiles.openskimap.org/openskidata.gpkg> (about 412 MB) once.
   OpenSkiData allows automated downloads at most once a day; this runs once a week.
3. **Check the format.** OpenSkiData says its format is not stable, so the script checks
   every layer, column and geometry type it reads and stops with an error if any is
   missing. It also refuses to publish fewer than 1,000 areas, or an index more than 20%
   smaller than the published one.
4. **Select:**
   - **Ski areas** whose `status` is `operating` and whose `activities` include
     `downhill`. Areas with no runs, no lifts and no polygon are skipped.
   - **Runs** from `runs_linestring` whose `uses` include `downhill` (so `downhill,nordic`
     counts), in a selected area. Nordic, ski touring, sled, connection and snow-park-only
     runs are left out, and so are runs mapped only as areas (`runs_multipolygon`).
   - **Lifts** whose `status` is `operating` (not proposed, planned, under construction,
     disused or abandoned), in a selected area.
   - A run or lift in several areas goes into each of their bundles.
5. **Simplify.** Each run and lift is simplified with Ramer–Douglas–Peucker at **5 m**,
   in a local metric projection, then encoded as a polyline (below). Consecutive points
   that round to the same 0.00001° are dropped.
6. **Orient lifts.** OpenStreetMap draws lifts in the direction of travel. If a lift's
   first point is at least 5 m higher than its last, the line is reversed, so `geom`
   runs bottom → top.
7. **Rate lift heights.** Each lift gets an `alt_q` that says how far its two station
   heights can be trusted: from the override and exclusion tables, from a few rules about
   the lift itself, and otherwise from how fine Mapterhorn's terrain data is under its
   stations (see [Lift heights](#lift-heights)).
8. **Hull.** Each area gets an outline used to detect which resort a route is in:
   - its own polygon from OpenSkiData, when that polygon holds at least 90% of the area's
     run and lift vertices;
   - that polygon **joined with** the convex hull of its runs and lifts buffered 300 m,
     when the polygon holds less (375 of 2,816 polygons in the 2026-11-13 build: many
     outline only a base area or one sector, and Ylläs's held 1% of its runs);
   - the convex hull of its runs and lifts buffered 300 m, when it has no polygon.

   The bundle's hull is simplified at 5 m and the index's at 50 m.
9. **Key** each area with a stable id (below). OpenSkiData's own `feature_id`s are content
   hashes that change every build, so they never appear in the output. An area listed
   under [Display names](#display-names) takes its display name.
10. **Write** `v1/areas/{key}.json` for each area whose content hash changed (or that is
    missing), then `v1/index.json`, then `v1/build.json` last. A run that fails halfway
    leaves the old `build.json`, so the next run retries everything.

## Files

| URL | What |
|---|---|
| `https://ski.homeboundapp.com/v1/index.json` | every area: key, name, outline, size, hash |
| `https://ski.homeboundapp.com/v1/areas/{key}.json` | one area's runs and lifts |
| `https://ski.homeboundapp.com/v1/build.json` | when and from what the files were built |

Every object is stored **gzip-compressed** and served with:

    Content-Type: application/json
    Content-Encoding: gzip
    Cache-Control: public, max-age=3600

`URLSession`, `httpx` and `requests` decompress it transparently. Python's `urllib` does
not: if a body starts with the bytes `1f 8b`, gunzip it first. The JSON is UTF-8, compact
(no whitespace), and keys appear in the order documented below.

Size of the 2026-11-13 build: 5,448 areas, 98,396 runs, 27,140 lifts. Bundles total
20.6 MB (6.9 MB gzipped); the median bundle is 0.7 KB gzipped and the largest, Dolomiti
Superski, is 92 KB. The index is 1.28 MB (0.61 MB gzipped). Park City Mountain
(`wd-Q3821979`) is 67 KB (17.5 KB gzipped).

## Format (version 1)

### Conventions

- **Coordinates** are `[lat, lon]` in degrees (WGS 84), rounded to 5 decimals.
- **`bbox`** is `[min_lat, min_lon, max_lat, max_lon]` (the same order as the Homebound
  backend's route `bbox`).
- **Polylines** use the [Google encoded polyline
  algorithm](https://developers.google.com/maps/documentation/utilities/polylinealgorithm)
  with precision 5, latitude first, rounding half up (`floor(v × 1e5 + 0.5)`). The encoder
  is byte-for-byte the Homebound backend's `route_stats.encode_line`, so the backend's
  `route_stats.decode_line` and the app's `RoutePolyline` read them as they are. Example:
  `_p~iF~ps|U_ulLnnqC_mqNvxq`@` is `(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)`.
- **Hulls** are a list of polylines, one per ring. Rings are implicitly closed (the last
  point does not repeat the first) and have at least 3 points. A hull can have several
  rings: separate parts of a multipolygon, and holes. A point is inside the hull when it is
  inside an **odd** number of rings (even–odd rule), which handles parts and holes alike.
- **Nullable** fields are marked `?`. Absent data is `null`, never an empty string.
- **Forward compatibility:** new fields may be added to version 1. Readers must ignore
  fields and enum values they don't know (treat an unknown `difficulty` as unknown, an
  unknown `color` as `grey`, an unknown lift `type` as a generic lift, an unknown or
  missing lift `alt_q` as unrated). A breaking change gets a new `v2/` prefix while `v1/`
  stays up.

### Area keys

| Form | From | Example |
|---|---|---|
| `wd-{Qid}` | the area's Wikidata id | `wd-Q3821979` (Park City Mountain) |
| `osm-{r\|w\|n}{id}` | the area's own OpenStreetMap relation, way or node | `osm-r3545276` (Les Trois Vallées) |
| `sm-{id}` | its Skimap.org id, when it has no OSM object | `sm-1024` (Hurricane Ridge) |
| `gen-{r\|w\|n}{id}` | an area OpenSkiData generated around runs that no mapped area claims: the lowest OSM id among its runs and lifts, preferring one that is in no other area. These have no name | `gen-r10978224` |

The first that applies wins, in that order. Keys match `^[a-z]+-[A-Za-z0-9]+$`. A key is
stable across OpenSkiData builds; it changes only if the identity it comes from does (for
example, someone adds a Wikidata tag, so `osm-w…` becomes `wd-Q…`). A reader that stored a
key should handle a later 404 by detecting the area again from the index.

Areas **overlap**. Ski-pass groupings (Dolomiti Superski, Ski amadé, Les Trois Vallées)
contain resorts that also have bundles of their own, and about 9,300 runs are in more
than one bundle. When several hulls hold a route, the reader decides (for example, the
area holding the most points, then the smaller hull).

### `v1/index.json`

```json
{
  "v": 1,
  "osd_build": "2026-11-13T01:41:53.171Z",
  "areas": [
    {
      "key": "wd-Q3821979",
      "name": "Park City Mountain",
      "centroid": [40.6569, -111.53786],
      "bbox": [40.60878, -111.60016, 40.69961, -111.49823],
      "hull": ["<polyline ring>"],
      "bytes": 17466,
      "hash": "604270e2212d17b4"
    }
  ],
  "license": "ODbL-1.0",
  "attribution": "Data from OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL), Skimap.org, Who's On First, © Mapterhorn"
}
```

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Format version: `1`. |
| `osd_build` | string | The OpenSkiData build these files came from (`metadata.json` `run.finishedAt`). |
| `areas` | array | Every area, sorted by `key`. |
| `areas[].key` | string | The area key (above). |
| `areas[].name` | string? | Its name ([display name](#display-names) if it has one). About 17% of areas have none (every `gen-` area, and some small ones). |
| `areas[].centroid` | `[lat, lon]` | OpenSkiData's point for the area. Usually, not always, inside the hull. |
| `areas[].bbox` | bbox | Same as the bundle's `bbox`. |
| `areas[].hull` | string[] | The hull, simplified at 50 m. |
| `areas[].bytes` | int | Size of the bundle object as stored and transferred (gzip). |
| `areas[].hash` | string | First 16 hex characters of the SHA-256 of the bundle's **uncompressed** JSON. It changes exactly when the bundle's content does: re-download a cached bundle when this differs. |
| `license`, `attribution` | string | As in every file. |

### `v1/areas/{key}.json`

```json
{
  "v": 1,
  "key": "wd-Q3821979",
  "name": "Park City Mountain",
  "website": "https://parkcitymountain.com/",
  "convention": "north_america",
  "bbox": [40.60878, -111.60016, 40.69961, -111.49823],
  "hull": ["<polyline ring>"],
  "min_alt": 2101.2,
  "max_alt": 3040.9,
  "runs": [
    {"osm_id": "w260786241", "name": "Fright Gully", "ref": null, "difficulty": "expert",
     "color": "black", "oneway": false, "geom": "<polyline>"}
  ],
  "lifts": [
    {"osm_id": "w10159691", "name": "Town Lift", "type": "chair_lift", "geom": "<polyline>",
     "bottom_alt": 2131.2, "top_alt": 2489.9, "alt_q": "bad"}
  ],
  "license": "ODbL-1.0",
  "attribution": "Data from OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL), Skimap.org, Who's On First, © Mapterhorn"
}
```

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Format version: `1`. |
| `key` | string | The area key; equals the file name. |
| `name` | string? | The area's name ([display name](#display-names) if it has one). |
| `website` | string? | Its first listed website. |
| `convention` | string? | The difficulty colour convention: `europe`, `north_america` or `japan`. |
| `bbox` | bbox | Bounds of the hull and of every run and lift. |
| `hull` | string[] | The hull, simplified at 5 m. |
| `min_alt`, `max_alt` | number? | The area's lowest and highest elevation, metres. |
| `runs` | array | Downhill runs, sorted by `osm_id` (relations, then ways, then nodes; then by number). |
| `lifts` | array | Operating lifts, sorted the same way. |
| `license` | string | `"ODbL-1.0"` |
| `attribution` | string | `"Data from OpenSkiData / OpenSkiMap.org, © OpenStreetMap contributors (ODbL), Skimap.org, Who's On First, © Mapterhorn"` |

**`runs[]`**

| Field | Type | Meaning |
|---|---|---|
| `osm_id` | string | The run's OpenStreetMap id: a type letter (`r`, `w`, `n`) and number, e.g. `w260786241`. OpenSkiData merges ways into one run; this is the lowest of them, so it stays put unless that way is deleted. **Not unique:** OpenSkiData can put one way in two run features (a way that is both its own piste and part of a named route). Features that share an `osm_id` overlap on the ground; treat them as the same piste when comparing runs across days. |
| `name` | string? | The run's name. |
| `ref` | string? | Its piste number or reference, e.g. `"3"` (common in Europe). |
| `difficulty` | string? | `novice`, `easy`, `intermediate`, `advanced`, `expert`, `freeride` or `extreme`, from OSM `piste:difficulty`. |
| `color` | string | `green`, `blue`, `red`, `black`, `orange` or `grey`: the colour OpenSkiMap uses for this difficulty under the area's convention (table below). `grey` means the difficulty is unknown. |
| `oneway` | bool | `true` when OSM marks the run one-way; `false` otherwise, including when it isn't tagged. |
| `geom` | string | The run as a polyline, simplified at 5 m, in the direction OSM draws it (normally downhill). |

`color` is OpenSkiData's `getRunColorName(convention, difficulty)`
([openskidata-format `Run.ts`](https://github.com/russellporter/openskidata-format/blob/master/src/Run.ts)).
The GeoPackage doesn't carry it, so the script computes it the same way:

| `difficulty` | `north_america` | `europe` | `japan` |
|---|---|---|---|
| `novice` | green | green | green |
| `easy` | green | blue | green |
| `intermediate` | blue | red | red |
| `advanced` | black | black | black |
| `expert` | black | black | black |
| `freeride`, `extreme` | orange | orange | orange |
| `null` | grey | grey | grey |

In North America `expert` is the double black diamond; tell it apart from `advanced` by
`difficulty`, not by `color`.

**`lifts[]`**

| Field | Type | Meaning |
|---|---|---|
| `osm_id` | string | The lift's OpenStreetMap id, e.g. `w10159691`. Unique within a bundle. |
| `name` | string? | The lift's name. |
| `type` | string? | `cable_car`, `gondola`, `chair_lift`, `mixed_lift`, `drag_lift`, `t-bar`, `j-bar`, `platter`, `rope_tow`, `magic_carpet`, `funicular` or `railway`. |
| `geom` | string | The lift as a polyline, simplified at 5 m, running **bottom → top** (see Method, step 6). |
| `bottom_alt` | number? | Elevation of `geom`'s first point, metres. |
| `top_alt` | number? | Elevation of `geom`'s last point, metres. On a nearly flat lift (a magic carpet) it can be a little lower than `bottom_alt`, because a difference under 5 m doesn't reverse the line. |
| `alt_q` | string? | How far `bottom_alt` and `top_alt` can be trusted: `fine`, `medium`, `coarse`, `bad` or `override` (see [Lift heights](#lift-heights)). `null` when the lift couldn't be rated in this build. New in builder 3: older files have no `alt_q`. |

### `v1/build.json`

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Format version: `1`. |
| `osd_build` | string | OpenSkiData's build id (`run.finishedAt`). |
| `osd_format` | string? | OpenSkiData's `formatVersion`, e.g. `"16.0.0"`. |
| `osm_data_at` | string? | The OpenStreetMap data timestamp in that build. |
| `builder` | int | The script's `BUILDER_VERSION`. |
| `built_at` | string | When this build finished, UTC, `YYYY-MM-DDTHH:MM:SSZ`. |
| `areas`, `runs`, `lifts` | int | Counts in this build. |
| `index_hash` | string | 16 hex characters of the SHA-256 of `index.json`'s uncompressed JSON. |
| `index_bytes` | int | `index.json`'s gzip size. |
| `changed` | int | How many bundles this build wrote. |
| `license`, `attribution` | string | As in every file. |

## Running it

Python 3.12:

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r skidata/requirements.txt

# Build everything into a folder (uncompressed JSON at the object keys):
python skidata/build_bundles.py --out /tmp/ski-bundles

# Reuse a GeoPackage you already downloaded, and look at one area:
python skidata/build_bundles.py --gpkg openskidata.gpkg --only wd-Q3821979 --out /tmp/ski

# Upload to R2 (what the workflow runs):
R2_ACCOUNT_ID=… R2_SKI_ACCESS_KEY_ID=… R2_SKI_SECRET_ACCESS_KEY=… R2_SKI_BUCKET=homebound-ski \
  python skidata/build_bundles.py --upload
```

| Flag | Does |
|---|---|
| `--out DIR` | Writes the objects under `DIR` as plain JSON (serve it with any static server to test a client). |
| `--upload` | Uploads to R2 at `https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com`, bucket `R2_SKI_BUCKET`, with the keys `R2_SKI_ACCESS_KEY_ID` / `R2_SKI_SECRET_ACCESS_KEY`. |
| `--gpkg PATH` | Uses a local `openskidata.gpkg` instead of downloading one. |
| `--metadata PATH` | Uses a local `metadata.json` instead of fetching it. |
| `--only KEY` | Builds one area and prints its counts; no index. Can't be combined with `--upload`. |
| `--force` | Builds even when OpenSkiData's build hasn't changed. |
| `--allow-shrink` | Publishes even when the index would lose more than 20% of its areas. |
| `--tile-cache PATH` | Where the terrain check's answers are kept between runs (default `skidata/.tile-cache.json`, which git ignores). See [Lift heights](#lift-heights). |
| `--no-probe` | Sends nothing to Mapterhorn. Lift heights are rated from the tile cache alone, and the rest get `alt_q: null`. |
| `--allow-unrated` | Uploads even when more than 2% of the lifts that need the terrain check couldn't be rated. |

`--out` and `--upload` can be combined. Exit codes: `0` done (or nothing to do), `1` an
unexpected error (including missing R2 variables), `2` the GeoPackage isn't shaped as
expected, `3` a publish check refused (the index would shrink too much, or too many lift
heights are unrated).

A full build asks Mapterhorn about every terrain tile it hasn't asked about before: some
30,000 `HEAD` requests the first time on a machine, only new tiles after that. `--only KEY`
asks only about that area's lifts, and `--no-probe` asks nothing.

Tests run on a small GeoPackage the tests write themselves, with no network (a stand-in
answers for the tile server):

```sh
pip install -r skidata/requirements.txt pytest
python -m pytest skidata/tests -q
```

## Changing the format

- Bump `BUILDER_VERSION` in `build_bundles.py` with any change to what's built. The next
  run then rebuilds even if OpenSkiData hasn't changed.
- Additive changes (a new field) stay in `v1/`. Update this README, and tell the readers:
  the Homebound backend (`src/services/ski_resorts.py`) and app (`SkiResortStore`).
- A breaking change goes to `v2/`, and `v1/` keeps being published until no supported app
  version reads it.
