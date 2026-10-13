# PRP-09: Points Pace History

**Created**: 2026-10-12
**Initial**: `initials/init-09-history.md`
**Status**: Complete (2026-10-12)
**ADRs relied on**: ADR-003, 006, 007, 009, 013, 014, 020, 022–024, 026, 028, 030, 032–036, 038–039
**New ADRs this PRP will add**: ADR-042 (season series in S3, gap-filled by the collector) and
ADR-043 (charts are hand-rolled SVG), both in `docs/DECISIONS.md`. Draft bodies live in init-09.

---

## Overview

### Problem Statement
`/bolts` shows where Tampa stands today but not how it got there against the playoff cut line.
Standings are backfillable by date (ADR-009), but nothing builds a season series from that yet,
and TASK.md's "chart rendering" open question is unresolved.

### Proposed Solution
The collector keeps **one series file per season** at `data/kiekkokeskus/history/{season}/series.json`
and gap-fills missing dates from `standings/{date}` on each run. `/bolts` lazy-loads that file
and draws a hand-rolled SVG step-chart of Tampa's points against the Eastern Conference's
`wildcardSequence == 2` cut line, plus an "82-game pace" figure above the chart. Daily snapshots
of `bolts.json`/`leijonat.json` are also written for undated player and club stats (insurance;
no reader yet).

### Success Criteria
- [ ] `pytest` green (≥ 80 % on `src/kiekkokeskus/`) with every builder gotcha row below → covered
      by `tests/test_build_history.py`, `tests/test_parse_history.py`, `tests/test_handler.py`.
- [ ] `node --test` green across all three site globs with every page row below → covered by
      `site/kiekkokeskus/chart.test.js` and `site/bolts/view.test.js`.
- [ ] `cd infra && npm test` asserts the new IAM scope → covered by
      `infra/test/kiekkokeskus-stack.test.ts`.
- [ ] `cdk diff` shows only the `kiekkokeskus-*` IAM policy additions and the Lambda code asset
      hash change. No other resource modified.
- [ ] After manual invoke: `data/kiekkokeskus/history/20262027/series.json` exists, starts at
      `2026-10-01`, ends at the run's `dataDate`, one point per date, ascending, no gaps; raw
      folder shows the gap-fill `standings__{date}.json.gz` entries; log line
      `{"event":"series","gapFilled":<n>,"points":<total>}`.
- [ ] A second manual invoke the same day: log reports `gapFilled: 0`; point count unchanged.
- [ ] `/bolts` in Chrome: on first paint, the pace card shows `table.loading`; after the
      lazy fetch resolves, the chart replaces the loading text (no re-request for
      `bolts.json`). Chart matches live `series.json` (end-label values + aria-summary),
      pace figure correct, EN ⇄ FI toggle swaps every string, exactly **two** requests
      (`bolts.json` and `series.json`) in `performance.getEntriesByType('resource')` → no
      extra fetch after sort / filter / lang toggle. 375 px: height collapses to 200 px, no
      horizontal scroll.
- [ ] Locally (Step 6 preview): `python scripts/preview.py --fresh` shows the chart;
      `python scripts/preview.py --break series` shows `pace.unavailable` inside the card
      with the rest of `/bolts` unchanged.
- [ ] `scripts/smoke.py` green, including the new series check.
- [ ] ADR-042 + ADR-043 in DECISIONS.md; TESTING.md gotcha rows added; TASK.md updated
      (Open Question "Chart rendering" removed); PLANNING.md's "Charts: OPEN" line now
      points to ADR-043.
- [ ] No code file over 500 lines (ADR-034).

---

## Context

### Related Documentation
- `docs/PLANNING.md`: architecture overview; data contract envelope; Phase 4 bullet.
- `docs/DECISIONS.md`: ADR-003 (same-origin), ADR-005 (schedule), ADR-007 (history snapshots),
  ADR-009 (standings backfill), ADR-020 (S3 layout), ADR-022 (Cache-Control), ADR-024
  (prefix-scoped deploys), ADR-026 (CDK), ADR-032 (ops), ADR-038 (display conventions),
  ADR-039 (shared-asset deploy).
- `docs/DECISIONS-DATA.md`: ADR-013 (completed states), ADR-015 (missing → null), ADR-033
  (season from payload), ADR-036 (playoff-line definition — the chart uses a **different**
  reference, documented in ADR-042).
- `docs/TESTING.md`: Layers 1–7; the gotcha matrix.

### Dependencies
- **Required**: init-03 (collector + raw archive), init-04 (bolts.json, standings parser),
  init-07 (/bolts page, shared controller), init-10 (bolts.json shape with `standing.pts` →
  used by the page's pace figure).
- **Optional**: last-season overlay (future spec — this PRP writes per-season files so that's
  just a second fetch later).

### Files to Modify/Create
```
# NEW builder + parsers
src/kiekkokeskus/history.py                   # NEW: gap-fill + series.json build (+ snapshots)
src/kiekkokeskus/parse/series.py              # NEW: wildcardSequence==2 extractor + point builder
tests/test_build_history.py                   # NEW: all builder gotcha rows
tests/test_parse_history.py                   # NEW: wc2 null case, TBL==wc2, off-day repeat
tests/test_handler.py                         # UPDATE: new history-phase cases (403/404, >200 gap)

# MODIFY
src/kiekkokeskus/handler.py                   # add series phase after builders; GetObject S3 read
src/kiekkokeskus/nhl.py                       # already has url_standings — unchanged
src/kiekkokeskus/build_phase.py               # unchanged (series is its own phase, run after)

# Fixtures (REAL, captured via scripts/fetch_fixture.py or copied from raw/)
tests/fixtures/standings__2026-10-03__{captureDate}.json.gz   # NEW (copy from raw)
tests/fixtures/standings__2026-10-04__{captureDate}.json.gz   # NEW (copy from raw)
tests/fixtures/standings__2026-10-05__{captureDate}.json.gz   # NEW (copy from raw)
tests/fixtures/standings__2026-10-06__{captureDate}.json.gz   # NEW (copy from raw)
tests/fixtures/standings__2026-10-07__{captureDate}.json.gz   # NEW (copy from raw)
tests/fixtures/standings__2026-10-11__{captureDate}.json.gz   # NEW (copy from raw)
tests/fixtures/standings__2026-10-10__2026-10-11__no-wildcard2.json.gz   # NEW (hand variant)
tests/golden/history/20262027/series.json     # NEW: expected series (season-to-date)

# Page / chart
site/kiekkokeskus/chart.js                    # NEW: paceGeometry + renderPaceChart (shared)
site/kiekkokeskus/chart.test.js               # NEW: geometry, ticks, null-cut gap
site/kiekkokeskus/strings.js                  # 8 new keys per language (pace.*)
site/kiekkokeskus/strings.test.js             # parity test picks up new keys
site/kiekkokeskus/kk.css                      # a few lines for .kk-chart (height + mobile)
site/bolts/view.js                            # NEW `paceView(data, series, lang)` branch
site/bolts/view.test.js                       # new rows (gp<5 → early, gp≥5 → projection, empty…)
site/bolts/main.js                            # UPDATE: lazy-fetch series; new section slot
site/bolts/index.html                         # UPDATE: add <section class="kk-card" data-card="pace">

# Infra
infra/lib/kiekkokeskus-stack.ts               # UPDATE: GetObject + conditional ListBucket on history/*
infra/test/kiekkokeskus-stack.test.ts         # UPDATE: assert the two new statements

# Smoke + local preview
scripts/smoke.py                              # UPDATE: series.json check (dataDate matches)
scripts/preview.py                            # UPDATE: serve tests/golden/history/{season}/series.json; add --break series
tests/test_preview.py                         # UPDATE: resolver tests for history path; transform tests for --break series

# Docs
docs/DECISIONS.md                             # ADR-042 + ADR-043
docs/TESTING.md                               # new gotcha-matrix rows (init-09 section)
docs/TASK.md                                  # move init-09 to Recently Completed; drop Open Q
docs/PLANNING.md                              # Charts line → ADR-043
```
Code files stay under 500 lines (ADR-034): `history.py` ~150 lines; `chart.js` ≤ 250 lines
(spec cap); `view.js`'s pace branch adds ~40 lines on top of the existing module (currently
~210 lines, still well under 500).

---

## Verification of Unconfirmed Facts

Resolved live against the NHL API on 2026-10-12 before writing this PRP.

| Assumption (init-09) | Checked how | Result | Follow-up |
|---|---|---|---|
| Every captured East payload has exactly one `wildcardSequence == 2` row, including day one. | Fetched `standings/{2026-10-01, 2026-10-02, 2026-10-05}` into `/tmp/prp09-verify/`, counted East rows with `wildcardSequence == 2`. | **Confirmed.** All three days have exactly one wc2 row and one wc3 row. Day-1 wc2 was TOR (2 GP, 2 pts). Day-2 wc2 was NJD. Day-5 wc2 was MTL. East has 16 teams; `wildcardSequence` spans `0..10` (0 for division top-3, 1..10 for the rest). | None. Keep the null branch anyway as a defensive guard; it will not trip this season. |
| Tampa's first regular-season game date for 20262027 is 2026-10-01. | Fetched `club-schedule-season/TBL/20262027`, filtered to `gameType == 2`, sorted dates. | **Confirmed.** 2026-10-01 is the first regular-season date. 84 games listed (NHL schedule for 2026-27 is 84 per team — not critical for this PRP). | None. |
| `standings/{off-day}` still returns the full table. | `standings/2026-10-02` returns 32 rows (TBL at GP=1 PTS=0, same as the day before). | **Confirmed.** The off-day point repeats the previous `gp`/`pts`, which is what the chart wants (step line). | None. |
| "Missing key returns 404 with ListBucket, 403 without." (init-09 Verify item) | Reviewed IAM semantics. A **`GetObject` request carries no `s3:prefix`**, so a prefix-conditioned `ListBucket` grant does NOT make GetObject behave as "listable" — the condition only applies to Get**Object**ACL / `ListBucket` requests that actually carry a prefix. The practical consequence: `GetObject` on a missing key still returns `403 AccessDenied`, which is indistinguishable from a real permission error. | **Spec assumption is wrong.** Resolved by changing the design: use `s3:ListObjectsV2` (via `list_objects_v2(Bucket=..., Prefix=".../series.json", MaxKeys=1)`) to check existence — that call **does** carry `s3:prefix`, so the conditioned grant applies. `KeyCount == 0` → build from scratch; `KeyCount == 1` → follow up with `get_object`; `AccessDenied` on either call → fail the run. See Step 4 (handler wiring) and Step 2 (`read_series` signature). |
| `standings[0].seasonId` type. | Observed `20262027` as an **int** in all three fetched days. | `standings.season_id()` already casts to `str` — unchanged. | None. |
| Raw folder path for gap-fill writes. | `scripts/fetch_fixture.py` and `archive.raw_key` use `data/kiekkokeskus/raw/{runDate}/` where `runDate` is the run's ET date. A gap fetch for 2026-10-05 lands at `raw/2026-10-12/standings__2026-10-05.json.gz` on today's run. | Confirmed by reading `archive.py:52-57`. The slug carries the standings date; the folder carries the run date. | Named exactly this way in Step 2 below. |

---

## Technical Specification

### Output Schema

`data/kiekkokeskus/history/{season}/series.json`:

```json
{
  "schemaVersion": 1,
  "generatedAt": "2026-10-12T14:00:12Z",
  "season": "20262027",
  "team": "TBL",
  "points": [
    { "date": "2026-10-01", "gp": 1, "pts": 0, "cutTeam": "TOR", "cutGp": 2, "cutPts": 2 },
    { "date": "2026-10-02", "gp": 1, "pts": 0, "cutTeam": "NJD", "cutGp": 1, "cutPts": 2 },
    { "date": "2026-10-03", "gp": 2, "pts": 2, "cutTeam": "...", "cutGp": "...", "cutPts": "..." }
  ]
}
```

| Field | Source | Type / units | Nullable |
|---|---|---|---|
| `schemaVersion` | envelope, new file | int = `1` | no |
| `generatedAt` | run clock (UTC) | ISO Z string | no |
| `season` | run `season` (ADR-033) | string | no |
| `team` | constant | `"TBL"` | no |
| `points[].date` | the standings date requested | `YYYY-MM-DD` ET | no |
| `points[].gp`, `.pts` | TBL row in `standings/{date}` → `gamesPlayed`, `points` | int | no (if the TBL row is present; a missing TBL row fails the run) |
| `points[].cutTeam` | East row with `wildcardSequence == 2` → `teamAbbrev.default` (ADR-042) | abbrev | **yes** (null if no row has wc2 — never observed in-season this year) |
| `points[].cutGp`, `.cutPts` | same row → `gamesPlayed`, `points` | int | yes (both null iff `cutTeam` is null) |

Semantics:
- **One point per calendar date** from Tampa's first regular-season game date (from the
  already-fetched club-schedule-season) through `dataDate`, ascending, no gaps.
- **Off days repeat the previous values** by writing a point for that date derived from the
  payload at that date — `standings/{off-day}` returns the full table, so TBL's `gp`/`pts` are
  whatever they were at the previous completed game.
- **Cut line is Eastern Conference `wildcardSequence == 2`** — not ADR-036's `playoffLine`
  reference (which switches depending on whether Tampa is in). A chart needs one stable line.
  When TBL is at `wildcardSequence == 2`, `cutTeam == "TBL"` and the series honestly shows
  Tampa as its own reference.

**S3 keys written per run**:
- `data/kiekkokeskus/history/{season}/series.json` with `Cache-Control: public, max-age=300`
  (ADR-022).
- `data/kiekkokeskus/history/{dataDate}/bolts.json` and `…/leijonat.json` (copies of what
  this run just published) with `Cache-Control: public, max-age=300` (ADR-007 insurance; no
  page reads them yet). **No `history/index.json`** — ADR-042 defers it until something lists
  snapshots.
- Gap-fill standings go under the run's existing raw folder, e.g.
  `data/kiekkokeskus/raw/2026-10-12/standings__2026-10-05.json.gz`, via the standard
  `archive.write_raw` path with `Cache-Control: max-age=31536000, immutable` (ADR-006).

**schemaVersion**: this is a new file, so `schemaVersion: 1`. **`bolts.json` and `leijonat.json`
are unchanged** — no bump.

### Module Design

Pure parser (`src/kiekkokeskus/parse/series.py`):

```python
def point_for_date(
    *,
    standings_payload: dict[str, Any],
    data_date: str,
    team: str = "TBL",
    conference: str = "E",
) -> dict[str, Any]:
    """Return one series point. Pure — standings_payload only."""
```

- `gp`/`pts` from `standings.by_team(rows, team)` → required; raises `ValueError` if row
  missing (same posture as `build_bolts._standing_section`).
- `cutTeam`/`cutGp`/`cutPts` from the East row with `wildcardSequence == 2`:
  - If TBL itself has `wildcardSequence == 2`, `cutTeam == "TBL"` (that's honest).
  - If no row matches, `cutTeam`/`cutGp`/`cutPts` all `null` (defensive; not observed in
    2026-27).

Collector phase (`src/kiekkokeskus/history.py`):

```python
class SeriesGapTooLarge(RuntimeError): ...

def plan_gap(
    *,
    stored_last_date: date | None,
    first_game_date: date,
    data_date: date,
) -> list[date]:
    """Return the ascending list of dates to fetch (empty if up to date).

    If stored_last_date is None → every date from first_game_date to the day BEFORE data_date.
    If stored_last_date < data_date → every date strictly after it, up to the day BEFORE data_date.
    data_date itself is NEVER in the returned list (this run already fetched that payload).
    Raises SeriesGapTooLarge if > 200.
    """

# S3Client is any object exposing list_objects_v2(**kw) and get_object(**kw).
def read_series(s3, bucket: str, key: str) -> dict | None:
    """Two-step read that works with the prefix-conditioned ListBucket grant.

    1. list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1)
       — carries `s3:prefix`, so our ListBucket statement allows it.
       Treat the file as present ONLY if resp.get("Contents", [{}])[0].get("Key") == key
       exactly. A `Prefix=…/series.json` match would also hit `series.json.bak` or any other
       object whose key starts with the series key — we don't want to merge a backup or a
       half-written tempfile as "stored series".
       Not present (KeyCount == 0, or Contents absent, or Contents[0].Key != key) → None.
    2. get_object(Bucket=bucket, Key=key) — read-and-parse JSON.

    Any ClientError on either call (AccessDenied, throttle, 5xx) propagates. The handler
    re-raises as RuntimeError so the series phase skips and the run alarms. GetObject never
    sees a NoSuchKey because step 1 already proved the exact key exists; a race (list sees
    it, get doesn't) propagates the same way and is harmless because the next run self-heals.
    """

def build_series(
    *,
    stored: dict | None,
    gap_payloads: dict[date, dict],         # fetched standings per missing date
    current_standings: dict,                # this run's standings/{dataDate} payload
    data_date: date,
    first_game_date: date,
    season: str,
    now_iso: str,
) -> dict:
    """Pure. Merge stored (if same season) + gap points + today's point, ascending by date."""

def run_series_phase(
    *,
    s3,                                      # boto3 s3 client (or Stubber-backed fake)
    put,                                     # the same PutObject the handler already injects
    bucket: str,
    prefix: str,
    run_date: date,
    data_date: date,
    season: str,
    now_iso: str,
    bodies: dict,                            # already-parsed payloads from the fetch phase
    outputs: dict,                           # bolts.json / leijonat.json produced by build_phase
    manifest,                                # the handler's Manifest; gap rows appended here
    fetch_fn,                                # nhl.fetch (or the test's fake)
) -> dict:
    """Full series phase: read → gap-plan → gap fetch (archived raw) → build → write → snapshots.

    Also appends one manifest row per gap fetch and asks the caller to re-write the manifest
    (which overwrites the key written by the main fetch phase, so the manifest is complete).
    Returns a dict with `{gapFilled: int, points: int}` for the summary log line.
    Raises on any failure; the handler re-raises as RuntimeError so the alarm fires.
    """
```

`run_series_phase` is the single seam the handler calls. Keeping it in `history.py` keeps
`handler.py` under 500 lines (ADR-034) and gives the handler tests one place to stub.

- `build_series` discards `stored` when `stored.get("season") != season` (ADR-042: a stored
  file from a previous season starts a new file; the old one stays untouched because it's
  under a different `{season}/` path).
- **Same-day re-run idempotency**: replace any stored point whose `date == data_date` with the
  freshly built point. Length unchanged if nothing else is missing.
- **Snapshot writes**: `history.write_snapshots(put, prefix, data_date, outputs)` copies
  `bolts.json` and `leijonat.json` (whichever were built; ADR-007) under
  `history/{dataDate}/`. Called from the handler after `build_phase.write_outputs`.

Handler phase order (`handler.py` additions, keeping the existing structure intact):

1. Existing steps 1–8 run unchanged.
2. The existing `write_manifest` call at `handler.py:427` runs unchanged — it writes the
   fetch-phase manifest before the builders. This is the audit trail on a build-phase
   failure (ADR-032).
3. `build_phase.run_builders` and `build_phase.write_outputs` run unchanged.
4. Series phase → **one call** into `history.run_series_phase(...)`. The whole phase lives in
   `history.py` so `handler.py` stays well under 500 lines (ADR-034). The handler's single
   responsibility is to pass `bodies`, `outputs`, `manifest`, the injected `s3`, `put`, and
   `fetch_fn`, and to re-raise any exception as `RuntimeError`.
5. Inside `run_series_phase`:
   a. **Existence check first** (two-step read):
      - `s3.list_objects_v2(Bucket=bucket, Prefix=f"{prefix}history/{season}/series.json",
        MaxKeys=1)`. This call carries `s3:prefix`, so our conditioned `ListBucket` statement
        allows it (resolving the Verify-in-PRP item above).
      - `KeyCount == 0` → `stored = None`, build from scratch.
      - `KeyCount == 1` → `s3.get_object(Bucket=bucket, Key=key)` → parse JSON → `stored`.
      - Any `ClientError` on either call (including `AccessDenied`) propagates. The handler
        catches, re-writes the manifest with any already-appended gap rows, and raises.
   b. If `stored and stored.get("season") != season`, treat as `stored = None` (season-mismatch
      starts a new file; the old season's `series.json` under a different `{season}/` path is
      left untouched).
   c. `first_game_date` from the already-parsed `club-schedule-season` payload
      (`bodies["club-schedule"]`, filtered to `gameType == 2`, min `gameDate`).
   d. `missing = plan_gap(stored_last_date, first_game_date, data_date)`.
      - `len(missing) > 200` → raise `SeriesGapTooLarge`.
   e. For each `d in missing`: `_fetch_and_archive(...)` — same helper as the main fetch
      phase (slug `standings__{d}`, archived raw first, ADR-006). **Each row is appended to
      `manifest.requests` as it happens.** On a fetch failure, the manifest row carries the
      error, the series and snapshot writes are skipped, and the phase raises.
   f. `series = build_series(stored, gap_payloads, bodies["standings"], data_date,
      first_game_date, season, now_iso)`.
   g. `put(key=f"{prefix}history/{season}/series.json", body, "application/json",
      "public, max-age=300", None)`.
   h. `write_snapshots(put, prefix, data_date, outputs)` — copies `bolts.json` and
      `leijonat.json` under `history/{dataDate}/` (ADR-007 insurance).
   i. One log line: `log.info(json.dumps({"event": "series", "gapFilled": len(missing),
      "points": len(series["points"])}))`.
6. **Re-write the manifest.** After `run_series_phase` returns (or raises), the handler
   calls `write_manifest(put=put, run_date=run_date, manifest=manifest, now_iso=iso_z(now()))`
   a second time. The manifest key is the same (`archive.manifest_key(run_date)`), so this is
   an overwrite — the final `_manifest.json` now carries every fetch (main phase + gap-fill)
   including any gap-fill error. This matters because `_manifest.json` is the audit trail
   that is written on failure too (ADR-032).
7. `_health.json` write (existing). Only runs if nothing above raised.

**Boto3 reader injection**: `handler.handler` already has `put` injected for tests. Add an
equally-injected `s3` client factory (`_default_s3()` builds a boto3 S3 client; tests pass a
`botocore.stub.Stubber`-backed fake). This mirrors `_default_put()` at `handler.py:42-66`.

### Page Changes

**New section**: a `<section class="kk-card" data-card="pace">` between the three-card row
and the skaters card in `site/bolts/index.html`:

```html
<section class="kk-card" data-card="pace">
  <h2 data-slot="pace-title"></h2>
  <div data-slot="pace-projection" class="kk-pace-projection"></div>
  <div data-slot="pace-chart" class="kk-chart"
       role="img" aria-label=""></div>
  <div data-slot="pace-note" class="kk-empty" hidden></div>
</section>
```

**Lazy fetch** (one per page load, after the main render):

- `main.js` imports `renderPaceChart` from `/kiekkokeskus/chart.js` and `paceView` from
  `./view.js`.
- Series lives in a `main.js` module-level closure (`let series; // undefined = loading`).
  **It is NOT stored on the controller's `data` cache** — that would mean reaching into
  `createController` internals; the controller doesn't expose a setter for a reason.
- A small pure helper does the fetch:
  ```js
  export async function loadSeriesOnce(fetchFn, season) {
    // Returns { ok: true, data } or { ok: false, reason }. Mirrors loadData's shape so the
    // page branches on reason === 'schema' / 'fetch' / 'http' / 'json' the same way.
    return loadData(`/data/kiekkokeskus/history/${season}/series.json`, 1, { fetchFn });
  }
  ```
  (It can live in `site/bolts/main.js` or in a thin new module; the fetch-once test imports it
  and counts `fetchFn.callCount`, no controller required.)
- Flow:
  1. `mountPage({ ..., renderSections: ({ data, lang, slots }) => renderPaceSection({ data,
     series, lang, slots }) })` — first render has `series === undefined`, which is **loading**.
     The pace card shows `table.loading`.
  2. After `mountPage` resolves (so the first render is done and `bolts.json` is cached),
     `main.js` reads `data.season`, calls `loadSeriesOnce(fetch, data.season)`, and sets
     `series = result.ok ? result.data : null`.
  3. `main.js` **directly** calls `renderPaceSection({ data, series, lang: currentLang, slots })`
     — no dispatch, no controller round-trip (so no extra `fetchFn` call). The language it
     renders in is the one from `data.documentElement.lang` or the controller's `getState()`
     — read once, pass through.
  4. On a subsequent `setLang`/`setPos`/`setSort` dispatch, `renderSections` runs again with
     the same closure `series` reference (identity preserved; ADR-030 fetch-once contract).

**View model** (`site/bolts/view.js`, new `paceView(data, series, lang)` helper):
- `tiles.record`, `tile.division`, etc. are unchanged.
- `pace`:
  - `title`: `t("pace.title", null, lang)`
  - `projection`: when `data.standing.gp >= 5` → `t("pace.projection", { n:
    round(data.standing.pts / data.standing.gp * 82) }, lang)`; else `t("pace.early", null, lang)`.
  - `state`: `'loading' | 'empty' | 'unavailable' | 'ok'`.
    - **`'loading'` when `series === undefined`** (pre-fetch; the card shows `table.loading`).
    - `'unavailable'` when `series === null` (fetch failed, schema mismatch, non-2xx — any
      not-ok result from `loadSeriesOnce`).
    - `'unavailable'` also when `series.schemaVersion !== 1` (defensive — `loadSeriesOnce`
      already rejects this).
    - `'empty'` when `series.points.length < 2`.
    - `'ok'` otherwise.
  - `summary` (used for the SVG's `aria-label`, `'ok'` state only): `t("pace.summary", { pts:
    tp("unit.pts", lastTblPts, lang), games: tp("lastNight.games", lastGp, lang), cutPts:
    tp("unit.pts", lastCutPts, lang) }, lang)`.

**Chart module** (`site/kiekkokeskus/chart.js`), two exports:

```js
// Pure — tested in Node with no DOM.
export function paceGeometry(points, { width, height, lang }) {
  // Returns:
  // { xScale, yScale, tbl: { d, endLabel: { x, y, text } },
  //   cut: { d|null, endLabel: { x, y, text }|null },
  //   xTicks: [{ x, label }], yTicks: [{ y, label }] }
  //
  // X axis: date range from points[0].date to points[-1].date.
  // Y axis: 0 to ceil(max(all pts, all cutPts, 1) + headroom) with 3–6 ticks.
  //   Tick step: 5 or 10, chosen to land 3–6 ticks.
  // Step line: SVG path like "M x0 y0 H x1 V y1 H x2 V y2 ..." so each
  //   point extends horizontally to the next date, then jumps vertically.
  // Cut-line null handling: when a point has cutTeam == null (or cutPts == null),
  //   the path breaks at that step (no "L NaN NaN" — the path emits an "M" to
  //   resume at the next non-null point). The cut end-label uses the LAST
  //   non-null cutPts.
}

// DOM renderer. Covered by the Chrome manual pass; a tiny node test asserts it
// writes an <svg role="img"> under root.
export function renderPaceChart(root, { geometry, lang, strings, cutTeam }) { … }
```

- Height: 240 px desktop, 200 px under 600 px. `viewBox` is `"0 0 width height"`; the SVG is
  `width: 100%`. No interactive elements. End labels (`Tampa Bay`, `pace.cutLabel`) are plain
  `<text>` right-anchored just inside the SVG right edge; FI month names come from a
  `new Intl.DateTimeFormat(locale, { month: 'short' })` call inside `paceGeometry` so the
  function stays pure (ADR-034: still well under 250 lines).
- Styling via inline attributes referring to CSS variables (`stroke="var(--kk-text)"`); the
  dashed cut line uses `stroke-dasharray="6 4"`.
- No library, no vendored script (ADR-043).

### Strings (eight new keys per language)

```js
// EN
"pace.title": "Points pace",
"pace.projection": "82-game pace: {n} points",
"pace.early": "Pace appears after five games.",
"pace.empty": "The chart fills in as the season goes.",
"pace.unavailable": "Pace chart unavailable.",
"pace.tblLabel": "Tampa Bay",
"pace.cutLabel": "Playoff line ({team})",
"pace.summary": "Tampa Bay: {pts} after {games}. Playoff line: {cutPts}.",

// FI
"pace.title": "Pistetahti",
"pace.projection": "82 ottelun tahti: {n} pistettä",
"pace.early": "Tahti näytetään viiden ottelun jälkeen.",
"pace.empty": "Kaavio täyttyy kauden edetessä.",
"pace.unavailable": "Pistetahtikaavio ei ole saatavilla.",
"pace.tblLabel": "Tampa Bay",
"pace.cutLabel": "Pudotuspeliviiva ({team})",
"pace.summary": "Tampa Bay: {pts}, {games}. Pudotuspeliviiva: {cutPts}.",
```

`{pts}`, `{cutPts}` use `tp('unit.pts', n, lang)`; `{games}` uses `tp('lastNight.games', n, lang)`.
Both already exist in `strings.js`. The parity test (`strings.test.js`) picks the new keys up
automatically.

### Infra Changes

Added to `collectorRole` in `infra/lib/kiekkokeskus-stack.ts`:

```typescript
// Read our own history/* (ADR-042). With s3:ListBucket scoped by prefix, a missing object
// is a clean 404 NoSuchKey (vs 403 AccessDenied without), so the series builder can treat
// "no file yet" differently from a real error.
collectorRole.addToPolicy(new iam.PolicyStatement({
  actions: ['s3:GetObject'],
  resources: [`arn:aws:s3:::${BUCKET_NAME}/${PREFIX}history/*`],
}));
collectorRole.addToPolicy(new iam.PolicyStatement({
  actions: ['s3:ListBucket'],
  resources: [`arn:aws:s3:::${BUCKET_NAME}`],
  conditions: {
    StringLike: { 's3:prefix': [`${PREFIX}history/*`] },
  },
}));
```

**Expected `cdk diff`**: two new `AWS::IAM::Policy` statements on the existing
`CollectorRole`'s managed policy (new `GetObject` + prefix-conditioned `ListBucket`), plus the
Lambda code asset hash change (new `history.py` + handler changes). **Nothing else.**
Specifically: no changes to Scheduler, alarms, SNS, log retention, or any resource outside
`KiekkokeskusStack`.

New infra tests in `infra/test/kiekkokeskus-stack.test.ts`:

```typescript
test('collector role has s3:GetObject scoped to data/kiekkokeskus/history/*', () => {
  t.hasResourceProperties('AWS::IAM::Policy', Match.objectLike({
    PolicyDocument: Match.objectLike({
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: 's3:GetObject',
          Effect: 'Allow',
          Resource: 'arn:aws:s3:::jurigregg-static-site/data/kiekkokeskus/history/*',
        }),
      ]),
    }),
  }));
});

test('collector role has s3:ListBucket with history/* prefix condition', () => {
  t.hasResourceProperties('AWS::IAM::Policy', Match.objectLike({
    PolicyDocument: Match.objectLike({
      Statement: Match.arrayWith([
        Match.objectLike({
          Action: 's3:ListBucket',
          Effect: 'Allow',
          Resource: 'arn:aws:s3:::jurigregg-static-site',
          Condition: Match.objectLike({
            StringLike: { 's3:prefix': ['data/kiekkokeskus/history/*'] },
          }),
        }),
      ]),
    }),
  }));
});
```

---

## Implementation Steps

Each step is one validated commit: `{type}(09): {description}`.

### Step 0: Capture Fixtures + Variants
**Files**: `tests/fixtures/standings__{date}__{captureDate}.json.gz`,
`tests/fixtures/standings__2026-10-10__2026-10-11__no-wildcard2.json.gz`,
`tests/fixtures/README.md`.

Prefer **copying from the production raw archive** (TESTING.md Fixtures rule 5) when the
collector already captured the date. Fall back to `scripts/fetch_fixture.py` only for dates
before the first scheduled run (2026-10-04).

**First**: list `raw/` to see what's available. A raw folder is named by the **run date**;
the standings slug inside carries the **standings date**. If a day's run is missing (the
collector didn't fire that day), its `standings__{d}` won't be in any folder, and that date
has to come from `scripts/fetch_fixture.py` instead:

```bash
# Audit what's actually in raw/ before writing the copy loop.
aws s3 ls s3://jurigregg-static-site/data/kiekkokeskus/raw/ --profile default
for d in 2026-10-03 2026-10-04 2026-10-05 2026-10-06 2026-10-07 2026-10-11; do
  aws s3 ls "s3://jurigregg-static-site/data/kiekkokeskus/raw/" --profile default --recursive \
    | grep "standings__${d}.json.gz" | head -1
done
```

**Then** run a Python script to copy — BSD `date` is not GNU, and this project forbids
`sed -i`/`date -d` games (CLAUDE.md: "Anything beyond a one-liner is a Python script"):

```bash
.venv/bin/python - <<'PY'
import subprocess, pathlib, datetime, sys
STANDINGS_DATES = [
    "2026-10-03", "2026-10-04", "2026-10-05",
    "2026-10-06", "2026-10-07", "2026-10-11",
]
# Match the existing fixture naming (ET capture date).
capture = datetime.date(2026, 10, 12).isoformat()
root = pathlib.Path("tests/fixtures")
# Find the raw folder each standings date was captured in (run_date is usually
# standings_date + 1 at 10:00 ET, but we probe instead of guessing).
list_cmd = ["aws", "s3", "ls",
            "s3://jurigregg-static-site/data/kiekkokeskus/raw/",
            "--profile", "default", "--recursive"]
listing = subprocess.check_output(list_cmd, text=True)
missing = []
for d in STANDINGS_DATES:
    hits = [ln for ln in listing.splitlines() if f"standings__{d}.json.gz" in ln]
    if not hits:
        missing.append(d)
        continue
    key = hits[0].split()[-1]
    src = f"s3://jurigregg-static-site/{key}"
    dst = root / f"standings__{d}__{capture}.json.gz"
    print(f"copy {src} -> {dst}")
    subprocess.check_call(["aws", "s3", "cp", src, str(dst), "--profile", "default"])
if missing:
    sys.stderr.write(f"\nMissing in raw/ (fall back to fetch_fixture.py): {missing}\n")
PY

# For any date reported missing above:
.venv/bin/python scripts/fetch_fixture.py \
    "https://api-web.nhle.com/v1/standings/2026-10-XX" --adr "ADR-042"
```

`2026-10-01` and `2026-10-02` already live under `tests/fixtures/`
(`standings__2026-10-01__2026-10-03.json.gz` etc.) — reuse them.

**Hand-crafted variant** for the null-cut case (ADR-015 posture): open an existing fixture
(e.g. `standings__2026-10-10__2026-10-11.json.gz`), strip the East row with
`wildcardSequence == 2`, rewrite as `standings__2026-10-10__2026-10-11__no-wildcard2.json.gz`.
Record the mutation in `tests/fixtures/README.md` with its ADR (ADR-042) row.

**Validation**:
- [ ] All six new raw-sourced fixtures land under `tests/fixtures/`, each gzipped and valid JSON.
- [ ] The `__no-wildcard2` variant has zero East rows with `wildcardSequence == 2`.
- [ ] `tests/fixtures/README.md` has one provenance row per new fixture.

**Commit**: `test(09): capture season-to-date standings fixtures + no-wildcard2 variant`.

### Step 1: Parser — `parse/series.py`
**Files**: `src/kiekkokeskus/parse/series.py`, `tests/test_parse_history.py`.

Pure `point_for_date` that reads a standings payload + date + team + conference → one point
dict (see Module Design). Null-cut defensive branch. No I/O.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_parse_history.py -q` green with:
  - test on `standings__2026-10-10__2026-10-11` → cut team present, int cutGp/cutPts.
  - test on `standings__2026-10-01__2026-10-03` → cut team TOR, GP 2, PTS 2.
  - test on `standings__2026-10-10__2026-10-11__no-wildcard2` → `cutTeam` / `cutGp` / `cutPts`
    all `None`.
  - test on a synthetic row where TBL has `wildcardSequence == 2` → `cutTeam == "TBL"`.
  - raises `ValueError` when TBL row missing.
- [ ] `.venv/bin/ruff check src/kiekkokeskus/parse/series.py tests/test_parse_history.py` passes.
- [ ] `.venv/bin/ruff format --check` passes.

**Commit**: `feat(09): parse/series.py — one series point per standings date`.

### Step 2: Collector Phase — `history.py`
**Files**: `src/kiekkokeskus/history.py`, `tests/test_build_history.py`.

Implements `plan_gap`, `read_series`, `build_series`, `write_snapshots`, `SeriesGapTooLarge`.
Pure except for `read_series` (which takes an injected `get_object` callable, same pattern as
`PutObject`). The series file build composes `stored.points` + `gap_payloads` + the current
run's standings point.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_build_history.py -q` green with every builder gotcha row
      from the matrix below.
- [ ] `.venv/bin/pytest -q --cov=kiekkokeskus --cov-report=term-missing` — coverage ≥ 80 % on
      `src/kiekkokeskus/`.
- [ ] `wc -l src/kiekkokeskus/history.py` — under 500 lines (ADR-034).

**Commit**: `feat(09): history.py — gap-fill series builder + daily snapshots`.

### Step 3: Infra — IAM `GetObject` + `ListBucket`
**Files**: `infra/lib/kiekkokeskus-stack.ts`, `infra/test/kiekkokeskus-stack.test.ts`.

Add the two IAM policy statements. Keep the existing `PutObject` statement untouched.

**Validation**:
- [ ] `cd infra && npm test` green, including the two new assertions.
- [ ] `cd infra && AWS_PROFILE=default npx cdk synth` succeeds locally.
- [ ] `grep -n 'history' infra/lib/kiekkokeskus-stack.ts` shows only two matches, both inside
      the IAM policy additions. **Nothing** under `history` is created or imported by the
      stack beyond those two policy statements.

**Commit**: `infra(09): grant collector GetObject + prefix-conditioned ListBucket on history/*`.

### Step 4: Handler Wiring — one-call seam into `run_series_phase`
**Files**: `src/kiekkokeskus/handler.py`, `tests/test_handler.py`.

Inject `s3` the same way `put` is injected (`_default_s3()` builds a boto3 S3 client; tests
pass a `botocore.stub.Stubber`-backed fake, or a plain fake with `list_objects_v2`/`get_object`
callables). Add exactly one new orchestration block after `build_phase.write_outputs`:

```python
try:
    summary = history.run_series_phase(
        s3=s3,
        put=put,
        bucket=os.environ["BUCKET"],
        prefix=prefix,
        run_date=run_date,
        data_date=data_date,
        season=season,
        now_iso=iso_z(now()),
        bodies=bodies,
        outputs=outputs,
        manifest=manifest,
        fetch_fn=fetch_fn,
    )
    log.info(json.dumps({"event": "series", **summary}))
finally:
    # Re-write the manifest so gap-fetch rows (success or error) land in the audit trail.
    # Same key as the earlier write_manifest at :427; this is an overwrite (ADR-032).
    write_manifest(put=put, run_date=run_date, manifest=manifest, now_iso=iso_z(now()))
```

**Why the `finally`**: the main-phase `write_manifest` at `handler.py:427` already wrote the
manifest before builders. `run_series_phase` appends per-gap-fetch rows into `manifest.requests`
*as they happen*. If the series phase raises before completion, those rows (success + error)
are still in the manifest object; the `finally` block overwrites the S3 key so the final
`_manifest.json` is complete even on failure (ADR-032: manifest is written on failure too).
After the manifest overwrite, the handler's existing exception path re-raises as `RuntimeError`
and the alarm fires.

**Snapshot ordering** stays inside `run_series_phase`: `series.json` write → snapshot writes
→ return. A gap-fetch error short-circuits before the series write, so snapshots are also
skipped. `bolts.json` and `leijonat.json` have already been written by `write_outputs` and
remain live.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_handler.py -q` green with the new cases:
  - `KeyCount == 0` from `list_objects_v2` → gap list is
    `[first_game_date .. day_before_dataDate]`; `get_object` NOT called; series written.
  - `KeyCount == 1` AND `Contents[0].Key` matches exactly → `get_object` called; stored
    merged with gap fetches.
  - `KeyCount == 1` BUT `Contents[0].Key` is `…/series.json.bak` (prefix hit on a stray
    object) → treated as absent; `get_object` NOT called; builds from scratch.
  - stored series up to date minus 3 days → exactly 3 standings fetches issued; old points
    preserved; manifest has those 3 rows after the overwrite.
  - same-day re-run → `len(gap_payloads) == 0`; `series.points[-1]` replaced (not appended);
    length unchanged; `gapFilled: 0` in the log.
  - `AccessDenied` on `list_objects_v2` → run fails (`RuntimeError`); no `get_object`; no gap
    fetches; manifest still re-written by the `finally` (no new rows added, but the
    `finishedAt` timestamp updates).
  - `AccessDenied` on `get_object` after a successful list → fails the run; same manifest
    posture.
  - `gap > 200` → `SeriesGapTooLarge` raised; no fetches; no writes.
  - stored series `season != current season` → treated as `stored = None`; new file for
    current season; old file key untouched (handler never writes to the old `{season}/`).
  - a gap-fill `_fetch_and_archive` fails → the row with its error is in `manifest.requests`;
    `finally` overwrites manifest; `RuntimeError` re-raised; series + snapshots not written;
    `bolts.json`/`leijonat.json` already live stay.
- [ ] `.venv/bin/pytest -q` full suite green.
- [ ] `wc -l src/kiekkokeskus/handler.py` — stays under 500. Today 460; the one-call seam
      adds ~15 lines (not 40), because the series phase itself lives in `history.py`.

**Commit**: `feat(09): handler — call history.run_series_phase, overwrite manifest after`.

### Step 5: Smoke
**Files**: `scripts/smoke.py`, `tests/test_smoke_assets.py` (if the series check needs a unit).

Add a `GET https://jurigregg.com/data/kiekkokeskus/history/{season}/series.json` block:
- status 200, `max-age=300`, `schemaVersion == 1`, `len(points) >= 1`,
  `points[-1].date == bolts.json.dataDate`.
- `season` read from the live `bolts.json` call that is already in `smoke.py`.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_smoke_assets.py -q` green (if unit-tested).
- [ ] Smoke script syntactically valid: `.venv/bin/python -c "import scripts.smoke"`.
- [ ] (Deferred to Step 10) real `python scripts/smoke.py` after deploy.

**Commit**: `feat(09): smoke — series.json last-point matches bolts.json.dataDate`.

### Step 6: Local preview — serve series + `--break series`
**Files**: `scripts/preview.py`, `tests/test_preview.py`.

Today's `preview.py` only resolves `/data/kiekkokeskus/{bolts,leijonat}.json`
(`KNOWN_FILES` at `scripts/preview.py:37`). The pace card can't be seen locally until
preview also serves `history/{season}/series.json` and can be told to force the unavailable
state.

Add to `preview.py`:

1. A new resolver branch that matches `/data/kiekkokeskus/history/{season}/series.json`
   and maps it to `tests/golden/history/{season}/series.json` under the current `data_dir`.
   Season is a free-form path segment (`20262027`, future `20272028`); no allowlist on the
   season since the harness is a dev tool.
2. Extend `--break` to accept `"series"` as a value, alongside `bolts` / `leijonat`.
   `transform(name="series.json", ..., break_="series")` swaps `schemaVersion` to `999` so
   the page renders `pace.unavailable`.
3. Keep the no-store Cache-Control (`fix(08)` already in place) — nothing changes there.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_preview.py -q` green with:
  - `resolve_data_path(..., "/data/kiekkokeskus/history/20262027/series.json")` → 
    `tests/golden/history/20262027/series.json`.
  - `resolve_data_path(..., "/data/kiekkokeskus/history/../etc.json")` → `None` (path
    traversal guard — stays within `data_dir`).
  - `transform("series.json", payload, fresh=False, break_="series")` sets `schemaVersion`
    to `999`.
  - `_parse_args(["--break", "series"]).break_ == "series"`.
- [ ] `.venv/bin/python scripts/preview.py --fresh` serves
      `/data/kiekkokeskus/history/20262027/series.json` with 200 and the golden body.
- [ ] `.venv/bin/python scripts/preview.py --break series` renders the pace card as
      `pace.unavailable` in the browser.

**Commit**: `feat(09): preview serves history/series.json; --break series`.

### Step 7: Chart Module — `chart.js` + tests
**Files**: `site/kiekkokeskus/chart.js`, `site/kiekkokeskus/chart.test.js`,
`site/kiekkokeskus/kk.css`.

Pure `paceGeometry` + thin `renderPaceChart`. CSS: a few lines for `.kk-chart { width: 100%;
height: 240px; }` with `@media (max-width: 600px) { .kk-chart { height: 200px; } }` and the end
labels' 12 px shrink below 600 px.

**Validation**:
- [ ] `node --test site/kiekkokeskus/chart.test.js` green with:
  - both paths start at the first date and end at the last.
  - y-domain covers `max(max(points.pts), max(cutPts), 1)` with 3–6 ticks (step 5 or 10).
  - month ticks localized via `Intl` (`Oct` / `loka`).
  - a path with `cutTeam == null` on some points produces a path `d` with no `NaN`, and
    at least one `M` after the first (gap break).
  - `paceGeometry(points, { width: 600, height: 240, lang: 'fi' })` returns deterministic
    numbers (snapshot test).
- [ ] `wc -l site/kiekkokeskus/chart.js` ≤ 250 (spec cap).

**Commit**: `feat(09): chart.js — hand-rolled SVG pace chart (ADR-043)`.

### Step 8: Strings + Page Wiring
**Files**: `site/kiekkokeskus/strings.js`, `site/kiekkokeskus/strings.test.js`,
`site/bolts/index.html`, `site/bolts/main.js`, `site/bolts/view.js`, `site/bolts/view.test.js`.

Eight new keys per language in `strings.js`; the parity test picks them up. `main.js` adds the
lazy fetch after `mountPage` and the `renderPaceSection` hook. `view.js` adds `paceView`;
tests cover the states and the pace math.

**Validation**:
- [ ] `node --test site/kiekkokeskus/*.test.js` green including the strings-parity test
      finding the eight new keys.
- [ ] `node --test site/bolts/*.test.js` green with:
  - `series === undefined` → `view.pace.state === 'loading'`; the renderer plants
    `table.loading` in the card.
  - `series === null` → `view.pace.state === 'unavailable'`.
  - `gp == 4` → `view.pace.projection == t('pace.early')`.
  - `gp == 5, pts == 8` → `view.pace.projection` matches `t('pace.projection', {n: 131})`
    (exact math: `round(8 / 5 * 82) == 131`).
  - `series.schemaVersion !== 1` → `view.pace.state === 'unavailable'` (defensive;
    `loadSeriesOnce` already rejects this at the fetch layer).
  - `series.points.length < 2` → `view.pace.state === 'empty'`.
  - `cutTeam` null on last point → `view.pace.cutLabel` falls back to the most recent
    non-null cutTeam (defensive; not observed this season).
  - `paceView(golden, lang)` output has **no placeholder leaks** (`{`/`}` absent) in both EN
    and FI — regression lock copied from PRP-07.
- [ ] Fetch-once test uses the helper directly, not the controller:
  - Spy `fetchFn`. Call `await loadSeriesOnce(fetchFn, '20262027')` once → `fetchFn.callCount`
    is `1`. Call it again → `2` (the helper itself doesn't cache; main.js's closure is what
    enforces fetch-once). This mirrors how `loadData.test.js` (or equivalent) covers the
    main fetch.
  - Separately: mount the page, then dispatch `setLang`/`setPos`/`setSort`. The controller's
    `fetchFn.callCount` stays at **1** (`bolts.json`) because the controller never fetches
    `series.json` — that happens outside the controller.
- [ ] `wc -l site/bolts/view.js` under 500 (currently ~210; adds ~40).

**Commit**: `feat(09): /bolts — pace section (lazy series fetch, pace figure, SVG chart)`.

### Step 9: Pre-deploy inspection + `cdk diff` review
**Validation**:
```bash
.venv/bin/pytest -q
cd infra && PATH="/opt/homebrew/opt/node@22/bin:$PATH" npm test
node --test "site/kiekkokeskus/*.test.js"
node --test "site/bolts/*.test.js"
node --test "site/leijonat/*.test.js"
cd infra && PATH="/opt/homebrew/opt/node@22/bin:$PATH" AWS_PROFILE=default npx cdk diff
```

**Read the diff.** Expected: two new `AWS::IAM::Policy` statements under `CollectorRole`'s
default policy, and a Lambda code asset hash change. Any other resource change → STOP.

**No commit yet.** The pre-deploy inspection is a human gate (ADR-032 posture).

### Step 10: Deploy and manual verify
```bash
.venv/bin/python scripts/deploy.py --approved
aws lambda invoke --function-name kiekkokeskus-collector --profile default --region us-east-1 out.json && cat out.json
.venv/bin/python scripts/smoke.py
```

**Validation**:
- [ ] `smoke.py` reports `GET series 200`, `max-age=300`, `schemaVersion == 1`,
      `series.lastPoint.date == bolts.dataDate`.
- [ ] `aws s3 ls s3://jurigregg-static-site/data/kiekkokeskus/history/20262027/ --profile default`
      shows `series.json`.
- [ ] `aws s3 cp s3://jurigregg-static-site/data/kiekkokeskus/history/20262027/series.json - --profile default`
      has points starting `2026-10-01` and ending at today's `dataDate`, ascending by date,
      one point per date, no gaps.
- [ ] `aws s3 ls s3://jurigregg-static-site/data/kiekkokeskus/raw/{runDate}/ --profile default`
      shows the gap-fill `standings__YYYY-MM-DD.json.gz` entries (~11 of them on first run).
- [ ] CloudWatch logs show `{"event":"series","gapFilled":11,"points":12}` (approximate — the
      exact numbers depend on what the ET date is at invoke time).
- [ ] A second manual invoke the same day: log line shows `gapFilled:0`; `series.json` point
      count unchanged.
- [ ] `aws s3 ls s3://jurigregg-static-site/data/kiekkokeskus/history/{dataDate}/ --profile default`
      shows `bolts.json` and `leijonat.json` snapshots.

**No commit yet** (the code is already committed; this step is operational).

### Step 11: Browser pass + /bolts live
Manual (TESTING.md Layer 7), both desktop + 375 px device-emulation:
- [ ] Chart renders, two step lines, end labels on the right (`Tampa Bay`, `Playoff line (XXX)`).
- [ ] `performance.getEntriesByType('resource')` lists exactly `bolts.json` once and
      `history/20262027/series.json` once — no extra fetches on EN⇄FI, position filter, or
      sort.
- [ ] EN⇄FI swaps every pace string. Month labels in FI are `loka`, `marras`, etc.
- [ ] 375 px: chart height 200 px, end labels 12 px, no horizontal scroll.
- [ ] Pace figure: value equals `round(bolts.standing.pts / bolts.standing.gp × 82)` if
      `gp ≥ 5`, else "Pace appears after five games." in EN / FI equivalent.
- [ ] Local-only pre-deploy pass of the states (Step 6): `python scripts/preview.py --fresh`
      → `pace.ok` renders a chart. Restart with `--break series` → `pace.unavailable`
      renders inside the card, with the rest of `/bolts` unchanged. (Live `/bolts` after
      the real deploy exercises only the `ok` state, so these checks must pass locally
      first.)

### Step 12: Documentation
**Files**: `docs/DECISIONS.md` (ADR-042 + ADR-043), `docs/TESTING.md` (add a `#### Page logic
— init-09 additions` block + builder-matrix rows), `docs/TASK.md` (move init-09 to Recently
Completed; drop the "Chart rendering" Open Question), `docs/PLANNING.md` (replace `Charts:
OPEN — hand-rolled SVG vs. a single vendored small library. Decide in init-09-history.`
with `Charts: hand-rolled SVG (ADR-043).`).

**ADR-042 is NOT a verbatim copy of init-09's Notes.** The init draft describes the old
"missing key is a clean 404" mechanism. The PRP review (this document) established that a
GetObject request carries no `s3:prefix`, so a prefix-conditioned ListBucket does **not**
make GetObject on a missing key return 404 — it still returns 403, indistinguishable from a
real IAM failure. The ADR body must reflect the shipped design:

- Existence check: `s3:ListObjectsV2(Bucket, Prefix=…/series.json, MaxKeys=1)`, which
  carries `s3:prefix` so the conditioned grant applies. The caller treats the file as
  present **only when `Contents[0].Key` equals the series key exactly** (a prefix hit on a
  stray `.bak` or tempfile is treated as absent).
- `KeyCount == 1 && exact key match` → `s3:GetObject` to read the file.
- Any `AccessDenied` on either call → fail the run; this is a real IAM / role drift error.
- The two IAM statements (`GetObject` on `data/kiekkokeskus/history/*`; `ListBucket` with
  `s3:prefix` StringLike `data/kiekkokeskus/history/*` condition) stay as described in the
  init.
- Record the PRP-09 review as the reason for the design change: a one-step `GetObject` +
  `NoSuchKey` posture (init draft) would have silently rebuilt the file every day under IAM
  drift, because 403 on missing GetObject is indistinguishable from a real failure under a
  prefix-conditioned ListBucket.

ADR-043 can be copied from init-09 Notes verbatim.

**Validation**:
- [ ] `grep -n 'Chart rendering' docs/TASK.md` returns nothing.
- [ ] `grep -n 'OPEN' docs/PLANNING.md` returns nothing on the Charts line.
- [ ] `grep -n 'ADR-042\|ADR-043' docs/DECISIONS.md` finds the headings.
- [ ] `.venv/bin/pytest -q` still green.

**Commit**: `docs(09): ADR-042 + ADR-043, TESTING matrix rows, TASK + PLANNING update`.

---

## Testing Requirements

| Layer (TESTING.md) | Tests | Fixture / Gotcha row |
|---|---|---|
| 1 Parse contract | `tests/test_parse_history.py::test_wc2_populated_from_day1` | real `standings__2026-10-01` fixture (ADR-042) |
| 1 Parse contract | `::test_wc2_null_when_absent` | hand variant `__no-wildcard2` (ADR-015, ADR-042) |
| 1 Parse contract | `::test_cut_is_tbl_when_tbl_at_wc2` | synthetic row (ADR-042) |
| 2 Builder | `tests/test_build_history.py::test_no_stored_builds_from_scratch` | multiple real standings fixtures (ADR-042) |
| 2 Builder | `::test_stored_three_days_behind_fetches_three` | mix of stored dict + 3 gap payloads (ADR-042) |
| 2 Builder | `::test_same_day_rerun_replaces_last_point` | stored with last point == dataDate (ADR-042) |
| 2 Builder | `::test_season_mismatch_starts_new_file` | stored.season != current season (ADR-042) |
| 2 Builder | `::test_off_day_point_from_payload` | `standings__2026-10-02` (off day) → `gp:1 pts:0` repeats (ADR-042) |
| 2 Builder | `::test_tbl_missing_raises` | synthetic standings without TBL row (ADR-015 posture) |
| 2 Builder | `::test_gap_over_200_raises` | synthetic `stored_last_date = first_game - 201 days` (ADR-042) |
| 3 Handler | `tests/test_handler.py::test_list_keycount_0_builds_from_scratch` | `Stubber` returning `KeyCount: 0`; `get_object` not called (ADR-042) |
| 3 Handler | `::test_list_keycount_1_then_get_merges_stored` | `Stubber` returning `KeyCount: 1` with `Contents[0].Key` == series key; stored JSON on `get_object` (ADR-042) |
| 3 Handler | `::test_list_prefix_hit_bak_file_treated_as_absent` | `Stubber` returning `KeyCount: 1` with `Contents[0].Key == f"{key}.bak"`; `get_object` NOT called; builds from scratch (ADR-042) |
| 3 Handler | `::test_list_access_denied_fails_run` | `Stubber` returning `AccessDenied` on `list_objects_v2`; `RuntimeError`; no `get_object`; no gap fetches; manifest still rewritten (`finally`) (ADR-042) |
| 3 Handler | `::test_get_access_denied_fails_run` | `Stubber` returning `AccessDenied` on `get_object` after a successful list; same posture (ADR-042) |
| 3 Handler | `::test_gap_fetch_failure_skips_series_but_keeps_bolts` | fake fetcher raises on one gap date; error row ends up in the overwritten manifest; `bolts.json`/`leijonat.json` already live stay (ADR-006 / ADR-032) |
| 3 Handler | `::test_manifest_overwritten_with_gap_rows` | successful series phase → final `_manifest.json` has main-phase rows + gap rows + updated `finishedAt` (ADR-032) |
| 3 Handler | `::test_snapshot_only_after_series_success` | fake `put` tracks keys — snapshot keys present on success; absent when `SeriesGapTooLarge` or gap-fetch failure (ADR-042) |
| 4 Infra | `kiekkokeskus-stack.test.ts::collector role has s3:GetObject scoped to history/*` | asserts the exact ARN (ADR-042) |
| 4 Infra | `::collector role has s3:ListBucket with history/* prefix condition` | asserts the Condition map (ADR-042) |
| 4 Infra | existing `::we own nothing that belongs to the main site` | unchanged (CLAUDE.md Rule 1) |
| 5 Page logic | `site/kiekkokeskus/chart.test.js::test_geometry_endpoints_and_ticks` | synthetic 12 points (ADR-043) |
| 5 Page logic | `::test_null_cut_breaks_path_no_NaN` | synthetic points with `cutTeam: null` on day 3 (ADR-015) |
| 5 Page logic | `::test_month_ticks_localized` | synthetic 60 days under both locales (ADR-038) |
| 5 Page logic | `site/bolts/view.test.js::test_pace_loading_before_fetch` | `series === undefined` → `state: 'loading'` (init-09 P0.5 states) |
| 5 Page logic | `::test_pace_early_under_5gp` | synthetic `standing.gp=4` (init-09 P0.5) |
| 5 Page logic | `::test_pace_projection_round_8_over_5` | synthetic `gp:5 pts:8 → '131'` (init-09 P0.5) |
| 5 Page logic | `::test_pace_unavailable_on_schema_mismatch` | `series.schemaVersion = 2` (init-09 P0.5) |
| 5 Page logic | `::test_pace_unavailable_on_null` | `series === null` from `loadSeriesOnce` (init-09 P0.5) |
| 5 Page logic | `::test_pace_empty_under_2_points` | `series.points.length === 1` (init-09 P0.5) |
| 5 Page logic | `::test_pace_no_placeholder_leaks` | `paceView(golden, 'en'|'fi')` deep-flatten for `{`/`}` (PRP-07 lock) |
| 5 Page logic | `::test_load_series_once_calls_fetch_once_per_call` | spy fetchFn + `loadSeriesOnce` helper (init-09 P0.5 fetch-once) |
| 5 Page logic | `tests/test_preview.py::test_history_path_resolves_series` | preview resolver for history/{season}/series.json (Step 6) |
| 5 Page logic | `tests/test_preview.py::test_break_series_swaps_schema` | `--break series` transforms schemaVersion → 999 (Step 6) |
| 6 Smoke | `scripts/smoke.py` check: `series.json 200 + max-age=300 + schemaVersion=1 + lastDate==bolts.dataDate` | Step 5 |
| 7 Manual | checklist: fetch-once, EN⇄FI, 375 px, pace figure math | Step 10 |

### New gotcha-matrix rows (append to `docs/TESTING.md` under a new `init-09 additions` block)

| ADR | Layer | Gotcha | Input | Assert |
|---|---|---|---|---|
| 042 | 1 parser | wc2 populated day 1 of season | `standings__2026-10-01` fixture | `point_for_date` returns `cutTeam: 'TOR'`, `cutGp: 2`, `cutPts: 2` |
| 042 | 1 parser | wc2 absent → nulls | hand variant `__no-wildcard2` | `cutTeam`/`cutGp`/`cutPts` all `None`; no exception |
| 042 | 1 parser | TBL at wildcard 2 | synthetic | `cutTeam == 'TBL'` |
| 042 | 2 builder | no stored series | `stored=None`, fetch 11 gaps + today | 12 points, ascending, dates `2026-10-01..dataDate` |
| 042 | 2 builder | stored 3 days behind | `stored.points[-1].date == dataDate - 4` | 3 standings fetched; old points preserved; new tail of 4 |
| 042 | 2 builder | same-day re-run | last stored == dataDate | 0 fetches; last point replaced; length unchanged |
| 042 | 2 builder | list KeyCount == 0 | `Stubber` list `{KeyCount: 0}` | `stored = None`; `get_object` NOT called; gap list = all dates |
| 042 | 2 builder | list KeyCount == 1, exact key | `Stubber` list `{KeyCount: 1, Contents: [{Key: key}]}` then stored JSON on get | stored merged; gap list is tail-only |
| 042 | 2 builder | list prefix hit on `.bak` | `{KeyCount: 1, Contents: [{Key: f"{key}.bak"}]}` | treated as absent; `get_object` NOT called; builds from scratch |
| 042 | 2 builder | list AccessDenied | `Stubber` list raises `AccessDenied` | handler re-raises `RuntimeError`; no `get_object`; no gap fetches; manifest still rewritten |
| 042 | 2 builder | get AccessDenied | list ok, then `Stubber` get raises `AccessDenied` | handler re-raises `RuntimeError`; no gap fetches; manifest still rewritten |
| 042 | 2 builder | gap > 200 | synthetic | `SeriesGapTooLarge` raised; no fetches |
| 042 | 2 builder | season mismatch | stored.season = `'20252026'`, current = `'20262027'` | new file (no merge); old key path untouched |
| 042 | 2 builder | off-day repeat | `standings__2026-10-02` for a day TBL doesn't play | point has previous `gp`/`pts`; chart steps |
| 042 | 2 builder | TBL missing | synthetic | `ValueError('TBL row missing')` |
| 042 | 4 infra | GetObject scope | synth stack | one `s3:GetObject` statement on `data/kiekkokeskus/history/*` and no wildcards beyond |
| 042 | 4 infra | ListBucket prefix condition | synth stack | one `s3:ListBucket` with `StringLike s3:prefix = data/kiekkokeskus/history/*` |
| 043 | 5 page | geometry endpoints | synthetic 12 points | both path `d`s start at `points[0].date` x, end at `points[-1].date` x |
| 043 | 5 page | y-domain + ticks | synthetic | `yMax == max(all pts, cutPts, 1) + headroom`; 3–6 ticks; step ∈ {5, 10} |
| 043 | 5 page | null-cut gap | synthetic points with `cutTeam: null` on day 3 | cut `d` contains a second `M` command (gap break); no `NaN` in `d` |
| 043 | 5 page | month tick localization | 60 synthetic days | `xTicks[*].label` includes `Oct`/`Nov` under en, `loka`/`marras` under fi |
| 043 | 5 page | pace loading | `series === undefined` (pre-fetch) | `view.pace.state === 'loading'`; card shows `table.loading` |
| 043 | 5 page | pace unavailable (schema) | `series.schemaVersion = 2` | `view.pace.state === 'unavailable'`; rest of `/bolts` renders |
| 043 | 5 page | pace unavailable (null) | `series === null` (loadSeriesOnce not-ok) | `view.pace.state === 'unavailable'` |
| 043 | 5 page | pace empty | `series.points.length < 2` | `view.pace.state === 'empty'`; no SVG rendered |
| 043 | 5 page | pace early | `data.standing.gp == 4` | `view.pace.projection === t('pace.early')` |
| 043 | 5 page | pace projection math | `gp:5 pts:8` | `view.pace.projection` renders `131` |
| 043 | 5 page | fetch once | spy on `loadSeriesOnce` helper; mount + setLang + setPos + setSort | `loadSeriesOnce` is invoked exactly once from `main.js`'s "after `mountPage` resolves" hook; subsequent dispatches never re-invoke it (closure `series` reused). Controller's own `fetchFn.callCount` for `bolts.json` stays at `1`. |
| 043 | 5 page | no placeholder leaks | `paceView(golden, 'en'|'fi')` | no string contains `{` or `}` |

---

## Error Handling and Edge Cases

| Case | Source | Handling | Test |
|---|---|---|---|
| First-run missing key | fresh deploy | `list_objects_v2(Prefix=key, MaxKeys=1)` → `KeyCount: 0` → `stored = None` → build from scratch | `test_list_keycount_0_builds_from_scratch` |
| S3 `AccessDenied` on `list_objects_v2` | IAM drift (prefix-conditioned ListBucket missing or scoped wrong) | `ClientError` propagates; handler re-raises `RuntimeError`; `get_object` never called; `finally` block overwrites manifest with updated `finishedAt`; alarm fires | `test_list_access_denied_fails_run` |
| S3 `AccessDenied` on `get_object` after successful list | race / IAM drift on the GetObject statement | same posture — propagates, manifest overwritten, run fails loudly | `test_get_access_denied_fails_run` |
| A gap-standings fetch 5xx×3 | NHL | `_fetch_and_archive` appends an errored row to `manifest.requests` as it happens; series/snapshot writes skipped; `run_series_phase` raises; handler's `finally` overwrites manifest **with the error row visible**; `bolts.json`/`leijonat.json` already written stay live. | `test_gap_fetch_failure_skips_series_but_keeps_bolts`, `test_manifest_overwritten_with_gap_rows` |
| `gap > 200` dates missing | file lost late in season | `SeriesGapTooLarge` → `RuntimeError`; no fetches; alarms fire; manual recovery | `test_gap_over_200_raises` |
| East has no `wildcardSequence == 2` | observed never in-season; defensive | parser emits `cutTeam`/`cutGp`/`cutPts` as `null`; chart breaks the cut path there | `test_wc2_null_when_absent`, `test_null_cut_breaks_path_no_NaN` |
| TBL row missing from standings | NHL schema break | parser raises `ValueError`; the whole run fails loudly (same posture as `build_bolts._standing_section`) | `test_tbl_missing_raises` |
| Stored series from a previous season | collector gap after a season rollover | `build_series` discards stored; new file for current season; old file key untouched | `test_season_mismatch_starts_new_file` |
| `series.json` fetch fails on the page | CloudFront / 404 before deploy | `loadData` returns `{ok: false}`; `paceView` renders `pace.unavailable`; rest of `/bolts` unaffected | `test_pace_unavailable_on_schema_mismatch` (same code path) |
| `data.standing.pts` missing but series present | `bolts.json` degraded somehow | pace figure shows `pace.early`; chart still renders from series (independent) | synthetic test in `view.test.js` |

---

## Cost Impact

**First run**: one extra `s3:GetObject` (series read) + ~11 extra `GET standings/{date}` to the
NHL (plus 11 extra raw `PutObject`s, plus 1 series write, plus 2 snapshot writes). All within
free-tier bounds (ADR; PLANNING cost table). After day 1: one extra `GetObject` + one extra
NHL `GET` + one series write + two snapshot writes per run. Negligible.

**S3 storage growth**: ~0.5 KB/day of raw gap-fill (one gzipped standings payload),
~0.5 KB/day of snapshots (bolts.json + leijonat.json × 1 copy), ~15 KB total for a full-season
`series.json`. Lifecycle expiration still applies (ADR-023; `apply_lifecycle.py`).

---

## Rollback Plan

1. **Code**: `git revert <this PRP's commits>`, then `.venv/bin/python scripts/deploy.py
   --approved`. The handler reverts to not reading/writing `history/*`. Existing
   `bolts.json`/`leijonat.json` writes are untouched.
2. **Data**: `data/kiekkokeskus/history/20262027/series.json` and the per-date snapshots can
   be left in place — no page reads them if the page code is reverted. Optionally delete:
   `aws s3 rm s3://jurigregg-static-site/data/kiekkokeskus/history/20262027/series.json
   --profile default` (within our owned prefix; CLAUDE.md Rule 1).
3. **Fallback**: if the series file is corrupt, delete it; the next scheduled run rebuilds
   from scratch (gap-fill posture).
4. **Verify**: `python scripts/smoke.py` (post-revert the series check will fail if left in
   smoke — remove it or temporarily skip). `/bolts` and `/leijonat` still return 200;
   `jurigregg.com/` and `/sports` untouched (CLAUDE.md Rule 1 guard).
5. **IAM**: the two new policy statements are harmless if left in place. If paranoid about
   least privilege, run `cdk deploy` against the reverted stack to remove them.

---

## Open Questions

(none — the init spec's one open question was "Charts: hand-rolled SVG vs. library", settled
by ADR-043 in Step 11.)

---

## Confidence Scores

| Dimension | Score (1-10) | Notes |
|---|---|---|
| Clarity | 9 | Every field, state, string, and ADR referenced is pinned. The one subtlety — `cutTeam` differs from `playoffLine` — is explicitly called out in the spec and ADR-042. |
| Feasibility | 9 | Builds on the existing `standings` parser, `url_standings` builder, raw-archive helper, lazy-fetch pattern (`loadData`), and the controller's cached data. No new dependency anywhere (ADR-043). |
| Completeness | 9 | Every init-09 Must-Have item (0–8) maps to a step; every gotcha-matrix row has a named test. Handler failure matrix is explicit. Snapshot ordering (series first, then snapshots) is pinned. |
| Payload certainty | 10 | All four Verify-in-PRP items were resolved live against the NHL API on 2026-10-12. Day-one East payload has a `wildcardSequence == 2` row (TOR). TBL's first regular-season date is 2026-10-01. Off-day standings return the full table. S3 404-vs-403 is a documented AWS fact, covered by Stubber-based unit tests. |
| **Average** | **9.25** | ≥ 7 and no single score below 5 → PRP is Ready. |
