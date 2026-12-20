# PRP-11: Stats REST Canonical Requests

**Created**: 2026-12-19
**Initial**: `initials/init-11-stats-rest-canonical.md`
**Status**: Complete (2026-12-20)
**ADRs relied on**: ADR-003, 008, 015, 029, 033, 034, 035, 037
**New ADRs this PRP will add**: **ADR-044** in `docs/DECISIONS-DATA.md` (stats REST canonical
query form; supersedes the request shapes in ADR-035 and ADR-037). The init draft called it
ADR-045 against a different numbering baseline; adopt **044** since 043 is the latest and
this is the next free ADR number (ADR-029).

---

## Overview

### Problem Statement
From 2026-12-17 onward every `api.nhle.com/stats/rest` request returns `400
{"message":"Unsupported request (X)"}` where X names the broken rule (`SEASON`, `TEAM`,
`GAME_TYPE`, `CANONICAL_ORDER`, `PAGINATION`, `PARAM`, `SORT`, `VALUE`). The 12 stats REST
URLs the collector sends are byte-identical to what returned 200 on 2026-12-16; NHL.com has
tightened its API to accept only queries shaped like the ones its own stats pages send. The
collector counts 12 errored requests and aborts at `handler.py:439`. The Dec-17, Dec-18
and Dec-19 scheduled runs all failed; their intended `dataDate`s were Dec-16, Dec-17 and
Dec-18. The last green run was 2026-12-16 10:05 ET writing `dataDate: 2026-12-15`.
`bolts.json`, `leijonat.json` and `history/20262027/series.json` have been stale ever since.

`api-web.nhle.com` is unaffected (standings, schedule, boxscore, club-schedule-season,
club-stats all return 200).

### Proposed Solution
Route every stats REST request through one canonical URL builder in `src/kiekkokeskus/nhl.py`.
The builder owns the param order, the alphabetical term order, the `<=`/`>=` season range,
the `limit=100` pagination, the quoted `isRookie="1"`, the whitelisted sort, and the exact
percent-encoding NHL.com uses (`%20` for space, `%3C`/`%3E` for `<`/`>`, `%22` for quote,
unencoded `=`/`:`/`,` inside `sort` and `cayenneExp`). Call sites drop their hand-rolled URLs
and use `url_stats_rest(...)`. The fetch layer records the 400 body (truncated to 200 chars)
in `manifest.requests[].error` so the next time the shape tightens, the manifest names what
was rejected.

Tampa is filtered by `franchiseId=31` (verified live to return 29 rows, all `teamAbbrevs ==
"TBL"`) instead of `teamAbbrevs="TBL"` — which is now a `TEAM`-rejected form.

Pagination moves to `limit=100` for every stats REST report (`PAGINATION`-rejected otherwise).
Today's row counts (39 FIN skaters, 8 FIN goalies, 6 FIN rookies, 29 TBL skaters, 32 teams,
0 FIN goalie rookies) all fit on page 0, so the multi-page path must be unit-tested.

### Success Criteria
- [ ] pytest green (≥ 80% coverage on `src/kiekkokeskus/`) with every builder gotcha row
      covered → `test_nhl_stats_rest.py` + updated `test_handler.py` + new
      `test_stats_rest_shape_parity.py` (Oct-10 vs Dec-19 field-name/type match). Existing
      `test_build_bolts.py` / `test_build_leijonat.py` goldens stay unchanged.
- [ ] `node --test` green across all three site globs — no site code changes, but a safety net.
- [ ] `cd infra && npm test` green — only the alarm description changes (P1.2), verified by
      a new assertion.
- [ ] `cdk diff` shows two changes only: (1) Lambda code asset hash, (2) `AlarmDescription`
      text on `kiekkokeskus-collector-errors`. Nothing else.
- [ ] After manual invoke: 0 errored requests; `bolts.json`/`leijonat.json` carry
      `dataDate: 2026-12-18` (yesterday's ET date); series log line `gapFilled: 2` (Dec 16
      + Dec 17 healed; `gapFilled` does NOT count today's `dataDate`, confirmed from
      PRP-09's first run which showed `gapFilled: 10, points: 11`).
- [ ] Next scheduled run green; the error alarm transitions OK → ALARM → OK already fired
      on 17/18/19, and stays OK after this deploy.
- [ ] `/bolts` and `/leijonat` in Chrome show today's data (compare live JSON `dataDate` +
      spot-check a skater row against NHL.com).
- [ ] ADR-044 in DECISIONS-DATA.md; TESTING.md gotcha-matrix rows added; TASK.md updated,
      including the two lost snapshot dates `history/2026-12-16/` and `history/2026-12-17/`.
      (Today's run writes `history/2026-12-18/` correctly, since no Dec-19 games have been
      played and `dataDate = 2026-12-18`.)
- [ ] No code file over 500 lines (`handler.py` is 490 today; the URL builder lands in
      `nhl.py` and the 100-item-page loop is extracted into a `_paginate_stats_rest` helper
      so handler.py stays flat).

---

## Context

### Related Documentation
- `docs/PLANNING.md`: architecture (stdlib-only collector; no runtime deps).
- `docs/DECISIONS.md`: ADR-003 (same-origin), ADR-008/033 (dated URLs, season from payload),
  ADR-029 (init/PRP numbering), ADR-034 (500-line code limit; docs exempt).
- `docs/DECISIONS-DATA.md`: ADR-035 (bolts field sources, team-filtered stats REST,
  pagination guard, `faceoffPct` rule), ADR-037 (leijonat field sources, nationality-filtered
  stats REST, rookie flag). This PRP **supersedes the request shapes** in both ADRs but
  leaves the field semantics intact. ADR-044 records the new request form.
- `docs/TESTING.md`: Layer 1 (parse contract), Layer 2 (builder goldens), Layer 3
  (orchestration + manifest shape), Layer 4 (infra alarm description).

### Dependencies
- **Required**: init-03 (fetch + raw archive, retry policy); init-04 (bolts builder);
  init-05 (leijonat builder); init-09 (series phase — consumes `bodies["standings"]`, not
  stats REST, but the series log line is a success-criterion check).
- **Optional**: none.

### Files to Modify/Create

```
# Core — URL builder + 400-body capture
src/kiekkokeskus/nhl.py                       # UPDATE: url_stats_rest(...) + delete the 10
                                              # old stats REST builders; fetch() captures body
                                              # on non-retryable HTTPError (first 200 chars)
tests/test_nhl_stats_rest.py                  # NEW: byte-identical reference URL + rules
tests/test_nhl.py                             # UPDATE: 400-body carries into FetchError text

# Handler — new pagination loop + merged payloads
src/kiekkokeskus/handler.py                   # UPDATE: _paginate_stats_rest helper replaces
                                              # single-page stats REST calls; bios loop also
                                              # switches to limit=100 (same new builder)
tests/test_handler.py                         # UPDATE: paging gotcha; manifest-error carries
                                              # "Unsupported request (TEAM)"

# No builder changes. TBL_FRANCHISE_ID lives only in src/kiekkokeskus/nhl.py (used by the
# URL builder). build_bolts.py doesn't need it — the response rows still carry
# `teamAbbrevs == "TBL"` so the join is unchanged.

# Fixtures — add 2026-12-19 captures ALONGSIDE the existing Oct fixtures. All 14 existing
# stats REST fixtures stay in place and remain the input to the builder goldens (`tests/
# golden/{bolts,leijonat}.json` stay unchanged). The new fixtures drive a shape-parity test:
# for each report, field names + types must match the Oct 10 shapes. This catches a NHL
# rename (e.g. savePct → savePercentage) at the source without composing meaningless
# goldens from two months of mixed data.
tests/fixtures/skater-summary-TBL__20262027__2026-12-19.json.gz     # NEW (companion to 10-09)
tests/fixtures/skater-realtime-TBL__20262027__2026-12-19.json.gz    # NEW
tests/fixtures/skater-faceoff-TBL__20262027__2026-12-19.json.gz     # NEW
tests/fixtures/team-summary__20262027__2026-12-19.json.gz           # NEW
tests/fixtures/skater-summary-FIN__20262027__2026-12-19.json.gz     # NEW
tests/fixtures/skater-realtime-FIN__20262027__2026-12-19.json.gz    # NEW
tests/fixtures/skater-faceoff-FIN__20262027__2026-12-19.json.gz     # NEW
tests/fixtures/goalie-summary-FIN__20262027__2026-12-19.json.gz     # NEW
tests/fixtures/skater-rookies-FIN__20262027__2026-12-19.json.gz     # NEW
tests/fixtures/goalie-rookies-FIN__20262027__2026-12-19.json.gz     # NEW (0 rows today)
tests/fixtures/skater-bios-FIN__20262027__p0__2026-12-19.json.gz    # NEW
tests/fixtures/goalie-bios-FIN__20262027__p0__2026-12-19.json.gz    # NEW

# Rejection-body fixtures (gzipped raw-body JSON for consistency with Fixtures rule 5 —
# captured live from the actual NHL responses on 2026-12-19, one per rejection class)
tests/fixtures/stats-rest-400__SEASON__2026-12-19.json.gz
tests/fixtures/stats-rest-400__TEAM__2026-12-19.json.gz
tests/fixtures/stats-rest-400__CANONICAL_ORDER__2026-12-19.json.gz
tests/fixtures/stats-rest-400__PAGINATION__2026-12-19.json.gz

# Synthetic paging fixture (TESTING.md variant rule: documented hand edit for a gotcha the
# live NHL never hits in-season, since totals are under 100)
tests/fixtures/skater-summary-TBL__20262027__2026-12-19__total-150.json.gz

# Nothing deleted. The Oct 10 fixtures stay as the authoritative golden inputs.

# Infra (P1.2) — alarm description
infra/lib/kiekkokeskus-stack.ts               # UPDATE: AlarmDescription on errors alarm
infra/test/kiekkokeskus-stack.test.ts         # UPDATE: assertion

# Docs
docs/DECISIONS-DATA.md                        # ADR-044
docs/TESTING.md                               # new gotcha rows (init-11 additions block)
docs/TASK.md                                  # move init-11 to Recently Completed; note the
                                              # three lost snapshot dates; bump next free to 12
```

**Line budgets** (ADR-034): `nhl.py` is 300 lines today; the new builder + 400-body capture
add ~100 and the 10 obsolete URL functions go, so it lands near 250-280. `handler.py` is
490; refactoring the four stats REST loops into one `_paginate_stats_rest(...)` helper
removes duplication and should net **below** 490.

---

## Verification of Unconfirmed Facts

All four Verify-in-PRP items resolved live against `api.nhle.com/stats/rest` on 2026-12-19.

| Assumption | Checked how | Result | Follow-up |
|---|---|---|---|
| The reference URL in init §"Observed rules" returns 200 with 29 TBL rows. | `curl` from `/tmp/prp11-verify/`. | **Confirmed.** 200, 29 rows, `teamAbbrevs` set is `{"TBL"}`, `points` descending — sort works. `total == 29`. | None. |
| `franchiseId=31` returns TBL-only rows (P0.4). | Same payload. | **Confirmed.** All 29 rows carry `teamAbbrevs == "TBL"`. | Mid-season trade *in* re-verification is still an open item on ADR-035 (`teamAbbrevs` could become `"XYZ,TBL"` on a traded player, as `franchiseId` matches historical franchise, not current team). **No code change this PRP**; record in ADR-044 under "open" and on the ADR-035 Known Issues row. |
| `sort=[hits DESC, playerId ASC]` works for FIN realtime (init Verify-in-PRP item 1a). | `curl`. | **Confirmed.** 200, 39 rows. | None. |
| `sort=[totalFaceoffs DESC, playerId ASC]` works for FIN faceoffpercentages (init Verify-in-PRP item 1b). | `curl`. | **Confirmed.** 200, 39 rows. | None. |
| `sort=[wins DESC, savePct DESC]` works for goalie summary + rookies (init Verify-in-PRP item 2). | `curl`. | **Rejected — `400 Unsupported request (SORT)`.** The two-key `wins`+`savePct` form that the init spec table prescribed is NOT on the whitelist. The three-key form `wins DESC, savePct DESC, playerId ASC` returns 200. The two-key `wins DESC, playerId ASC` also returns 200 and is consistent with the single-stat-plus-`playerId` pattern used by the four skater reports. **Adopt the three-key form for goalie reports** so the ADR/table keeps `wins` + `savePct` as the primary sort (matches NHL.com's own goalie pages), with `playerId ASC` as a required tiebreaker. Code a single sort constant per report. | ADR-044 goalie-sort row says: `[wins DESC, savePct DESC, playerId ASC]`. Init table's two-key entry is a drafting error — the PRP review caught it. Report calls this out. |
| `franchiseId=31` on a Finn traded *in* mid-season (ADR-037 Known Issue). | No mid-season trade has occurred for an FIN player this season. | **Deferred.** No blocker. | ADR-044 records the open item alongside ADR-035's existing one. Re-verify at the first such trade. |
| 400 bodies carry the rejection class in a stable JSON shape (P0.7). | `curl` of four crafted bad URLs (SEASON/TEAM/CANONICAL_ORDER/PAGINATION). | **Confirmed.** Each returns `{"message":"Unsupported request (X)"}` with X ∈ {`SEASON`, `TEAM`, `CANONICAL_ORDER`, `PAGINATION`}. All four bodies captured to `/tmp/prp11-verify/` for Step 0 fixture copy. | None. |
| The fetch layer can read the 400 body. | In Python's `urllib.error.HTTPError`, the error instance is a file-like; `e.read()` returns the body bytes until EOF. Need to read it in the `except HTTPError` arm of `nhl.fetch` **before** raising `FetchError`. | **Confirmed by reading the stdlib docs.** Implementation is in Step 2 below. | None. |

### Surprises to flag back to Claude.ai

1. **Goalie sort needs the `playerId` tiebreaker.** Init's canonical table listed `wins` + `savePct` for goalie summary/rookies; that returns `400 SORT`. The whitelist requires either the two-key `wins`+`playerId ASC` form (same pattern as the skater reports) or the three-key `wins`+`savePct`+`playerId ASC` form. The PRP adopts the three-key form so the sort is as informative as NHL.com's own pages; this needs a note on ADR-044.
2. **Goalie rookies today returns `KeyCount: 0`.** With `sort=[wins, savePct, playerId]` + `isRookie="1"` + `nationalityCode="FIN"`, the response is `{"data": [], "total": 0}` on 2026-12-19. No goalie rookie Finn has appeared this season yet (bios list 8 FIN goalies, none rookie). The fixture is captured anyway so the parser code path stays tested.

---

## Technical Specification

### Output Schema
**No changes.** Every output field keeps its current source report and JSON path. `schemaVersion`
stays at `1` for `bolts.json`, `leijonat.json`, and `history/{season}/series.json`. S3 keys and
`Cache-Control` headers are unchanged.

### Module Design

**New URL builder** in `src/kiekkokeskus/nhl.py`:

```python
TBL_FRANCHISE_ID = 31   # ADR-044 (supersedes teamAbbrevs="TBL" from ADR-035)

# Alphabetical among filter keys; paired with "<=" / ">=" for seasonId by url_stats_rest.
# Type of value tells the builder how to encode (int → bare, str → quoted).
StatsRestTerms = dict[str, int | str]

def url_stats_rest(
    *,
    path: str,                    # e.g. "skater/summary"
    sort: list[tuple[str, str]],  # whitelisted per report; direction is "ASC"/"DESC"/"ASC_CI"
    terms: StatsRestTerms,        # e.g. {"franchiseId": 31, "gameTypeId": 2, "nationalityCode": "FIN"}
    season: str,                  # "20262027"
    start: int = 0,
    limit: int = 100,
) -> str:
    """Build a canonical stats REST URL (ADR-044).

    Rules (verified 2026-12-19):
    - Params emitted in EXACTLY this order: isAggregate=false, isGame=false, sort, start,
      limit, cayenneExp. `sort` is JSON array of `{property, direction}` objects.
    - `terms` keys sorted alphabetically, joined by " and " with the season range
      "seasonId<=X and seasonId>=X" appended at the alphabetical position (after rNames,
      before anything > "s"). Since `seasonId<=` and `seasonId>=` both sort after every
      plain term the API uses (franchiseId, gameTypeId, isRookie, nationalityCode), they
      land last.
    - Int values go bare (franchiseId=31, gameTypeId=2). String values go quoted
      (nationalityCode="FIN", isRookie="1").
    - Percent-encoding (byte-match NHL.com's own requests):
        space → %20   (NOT +)
        <     → %3C
        >     → %3E
        "     → %22
        = , : stay unencoded inside sort and cayenneExp
      Implemented with a hand-rolled quoter, NOT urllib.parse.urlencode.
    - `limit` > 100 raises ValueError locally (caught in tests; the API would return
      400 PAGINATION anyway, but failing early is cleaner).
    """
```

**Sort constants** (one per report, defined at module scope so the handler doesn't rebuild
them on every page fetch):

```python
# Single-stat + playerId tiebreaker (the whitelist for the four skater reports and the
# team-summary report).
SORT_POINTS   = [("points", "DESC"), ("playerId", "ASC")]
SORT_HITS     = [("hits", "DESC"), ("playerId", "ASC")]
SORT_FACEOFFS = [("totalFaceoffs", "DESC"), ("playerId", "ASC")]
SORT_TEAM_SUMMARY = [("points", "DESC"), ("teamId", "ASC")]

# Three-key for goalie summary + goalie rookies (verified; two-key wins+savePct → 400 SORT).
SORT_GOALIE = [("wins", "DESC"), ("savePct", "DESC"), ("playerId", "ASC")]

# Bios reports use ASC_CI on the name fields.
SORT_SKATER_BIOS = [("lastName", "ASC_CI"), ("skaterFullName", "ASC_CI"), ("playerId", "ASC")]
SORT_GOALIE_BIOS = [("lastName", "ASC_CI"), ("goalieFullName", "ASC_CI"), ("playerId", "ASC")]
```

**Reference URL byte-match**: a test asserts
```
url_stats_rest(
    path="skater/summary",
    sort=SORT_POINTS,
    terms={"franchiseId": TBL_FRANCHISE_ID, "gameTypeId": 2},
    season="20262027",
    start=0,
    limit=100,
) == "https://api.nhle.com/stats/rest/en/skater/summary?isAggregate=false&isGame=false&sort=%5B%7B%22property%22:%22points%22,%22direction%22:%22DESC%22%7D,%7B%22property%22:%22playerId%22,%22direction%22:%22ASC%22%7D%5D&start=0&limit=100&cayenneExp=franchiseId=31%20and%20gameTypeId=2%20and%20seasonId%3C=20262027%20and%20seasonId%3E=20262027"
```
(from the init spec's reference URL; **confirmed to return 200 live** on 2026-12-19 from the
Mac with plain `curl` and no extra headers).

**Pagination helper** in `handler.py`:

```python
class StatsRestPageOverlap(Exception):
    """Raised when a row appears on more than one page (dedupe-key collision across pages).

    Row ordering is not stable across requests when the underlying data shifts between
    fetches (a game finishing mid-run can re-rank by `points`). The bios loop already
    treats a duplicate `playerId` as a hard error (ADR-011, BiosDuplicateError); this
    helper applies the same posture to the other stats REST reports so a missed row and a
    double-counted row both fail loudly instead of silently corrupting the merged payload.
    """


# Per-report dedupe key. teamId for team-summary (teamFullName is unique but teamId is the
# stable primary); everything else keys on playerId.
_DEDUPE_KEY_BY_PATH = {
    "team/summary": "teamId",
    # All other paths default to "playerId".
}


def _paginate_stats_rest(
    *,
    put, now, run_date, fetch_fn, manifest,
    slug_base: str,          # e.g. "skater-summary-TBL"
    path: str,               # e.g. "skater/summary"
    sort, terms, season,
) -> dict[str, Any] | None:
    """Fetch pages of 100 until total reached or 10 pages hit (ADR-035 pagination guard).

    Slug for page 0 is `{slug_base}__{season}` (bios: already `__{season}__p0`). Pages 1+
    append `__p{n}`. Returns a single merged payload: {"data": [...all rows...], "total": T}.
    The parsers (`stats_rest.by_player_id`, `stats_rest.team_rows`) index by `data[]`, so
    they see the merged payload unchanged.

    **Dedupes across pages on the per-report key** (playerId / teamId; see
    _DEDUPE_KEY_BY_PATH). If the same key appears on two pages — which happens when rows
    shift ranking between page fetches — raise StatsRestPageOverlap. Matches ADR-011's
    posture for bios (BiosDuplicateError) so a race never silently double-counts a row.

    Fails loudly (same posture as `_fetch_and_archive`) if any page errors. Pagination guard
    mirrors ADR-035: after 10 pages or if `total` can't be reached, mark the last manifest
    row as errored with "StatsRestTruncated".
    """
```

**Bios loop** stays — bios builders in `parse/bios.py` already walk a list of pages and
raise `BiosDuplicateError` on repeated IDs; the handler just switches to `limit=100` via
the new URL builder, keeping the existing slug shape `{family}__{season}__p{n}`.

### 400-body capture

In `nhl.py::fetch`:

```python
except urllib.error.HTTPError as e:
    headers = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
    if not _is_retryable(e.code):
        last_error = f"HTTP {e.code}"
        # Read the body once (urllib HTTPError is a file-like) and truncate to 200 chars.
        # Needed so the manifest shows "Unsupported request (TEAM)" instead of just "400".
        body_snippet = ""
        try:
            raw_body = e.read()
            if raw_body:
                body_snippet = raw_body.decode("utf-8", errors="replace")[:200]
        except Exception:  # noqa: BLE001  — defensive; body may have been consumed
            body_snippet = ""
        suffix = f" body={body_snippet!r}" if body_snippet else ""
        raise FetchError(f"non-retryable {e.code} for {url}{suffix}") from e
```

Handler already wraps this in `str(e)` at `_fetch_and_archive`:144 → the manifest row's
`error` field becomes `non-retryable 400 for https://... body='{"message":"Unsupported
request (TEAM)"}'`. 200-char cap keeps the manifest from bloating under a pathological body.

### Page Changes
**None.** Site stays as-is. `bolts.json` and `leijonat.json` keep their shape, so `view.js`
+ `paceView` + `main.js` + `chart.js` don't change. Field-name/type parity between the
Oct-10 and Dec-19 stats REST responses is enforced by the new shape-parity test (Step 5),
which fails before a live deploy if the NHL has silently renamed anything.

### Infra Changes (P1.2)

```typescript
const errorsAlarm = new cloudwatch.Alarm(this, 'CollectorErrorsAlarm', {
  alarmName: 'kiekkokeskus-collector-errors',
  // NEW: the email body shows this; it names the first debug check.
  alarmDescription:
    'Collector run raised an exception. First check: data/kiekkokeskus/raw/{date}/_manifest.json for errored requests (ADR-032).',
  metric: collector.metricErrors({ period: cdk.Duration.minutes(5), statistic: 'Sum' }),
  ...
});
```

**Expected `cdk diff`**: `CollectorErrorsAlarm.AlarmDescription` added; Lambda code asset hash
changes. Nothing else. No resource created/replaced/deleted.

Infra test:

```typescript
test('errors alarm has a debug-hint description (ADR-044)', () => {
  t.hasResourceProperties('AWS::CloudWatch::Alarm', Match.objectLike({
    AlarmName: 'kiekkokeskus-collector-errors',
    AlarmDescription: Match.stringLikeRegexp('_manifest.json'),
  }));
});
```

---

## Implementation Steps

Each step is one validated commit: `{type}(11): {description}`.

### Step 0: Pre-flight + bump next-free + rename init heading
**Files**: `docs/TASK.md`, `initials/init-11-stats-rest-canonical.md`,
`prps/prp-11-stats-rest-canonical.md` (this file).

- `docs(11): start` moves init-11 to In Progress; bumps TASK.md's "next free number" from
  `11` to `12` (ADR-029, P0.0 of the init).
- Rename the init heading to match its filename (ADR-029 source of truth): the first line
  `# init-12: Stats REST Canonical Requests` becomes `# init-11: Stats REST Canonical
  Requests`, and the `**ADRs**` line changes `adds ADR-045` to `adds ADR-044`. The init's
  own "Number check" directive at the top instructed this renumber; applying it in the
  start commit keeps the init file consistent with the filename + TASK.md.
- Confirm `git status` clean (apart from new PRP + init); venv active; `.venv/bin/pytest -q`
  green on the pre-change code (baseline).

**Validation**:
- [ ] `grep -n "next free number" docs/TASK.md` shows `12`.
- [ ] `head -1 initials/init-11-stats-rest-canonical.md` reads `# init-11: Stats REST Canonical Requests`.
- [ ] `grep -n "ADR-045\|init-12" initials/init-11-stats-rest-canonical.md` returns empty.
- [ ] Working tree has only the three staged files (TASK.md, init-11, prp-11).

**Commit**: `docs(11): start`.

### Step 1: Capture 4 real 400 bodies + 1 synthetic paging fixture
**Files**: `tests/fixtures/*.json.gz`, `tests/fixtures/README.md`.

Step 1 captures the 4 × real 400 bodies plus 1 synthetic paging fixture. The 12 real
2026-12-19 fixtures come later in Step 3, once the canonical URL builder exists (that way
the captures use the actual production builder output, not hand-crafted URLs).

`fetch_fixture.py` stays as-is — no new flag. The 400 bodies come from plain `curl`
(mapped to filenames one by one, since the Mac's `/bin/bash` is 3.2 and the
`${name,,}` lowercase substitution would silently fail).

1. Capture 4 × real 400 bodies via `curl`. The URLs that produce each rejection are listed
   in the Verification table above (they exist in `/tmp/prp11-verify/` on the dev machine
   from PRP generation; otherwise re-run them):
   ```bash
   gzip -c /tmp/prp11-verify/400-season.json > tests/fixtures/stats-rest-400__SEASON__2026-12-19.json.gz
   gzip -c /tmp/prp11-verify/400-team.json   > tests/fixtures/stats-rest-400__TEAM__2026-12-19.json.gz
   gzip -c /tmp/prp11-verify/400-order.json  > tests/fixtures/stats-rest-400__CANONICAL_ORDER__2026-12-19.json.gz
   gzip -c /tmp/prp11-verify/400-page.json   > tests/fixtures/stats-rest-400__PAGINATION__2026-12-19.json.gz
   ```
2. Build the synthetic `__total-150` variant from `skater-summary-TBL`'s shape (TESTING.md
   Fixtures rule 3 — documented hand edit for a gotcha that live 2026-27 doesn't exercise).
   The input is the existing Oct-10 TBL-summary fixture so the shape is the current one:
   - Load `skater-summary-TBL__20262027__2026-10-09.json.gz`.
   - Change `total` to 150 so `_paginate_stats_rest` thinks more rows are coming.
   - Save as `skater-summary-TBL__20262027__2026-12-19__total-150.json.gz`.
   - Add README row: `variant_of = total mutated to 150`, `ADR = ADR-035`.

**Validation**:
- [ ] All 5 new fixture files present, gzipped, valid JSON.
- [ ] Each 400 body decompresses to `{"message":"Unsupported request (X)"}`.
- [ ] `tests/fixtures/README.md` has one provenance row per new fixture.

**Commit**: `test(11): capture 400 rejection bodies + synthetic paging fixture`.

### Step 2: URL builder + 400-body capture in fetch layer
**Files**: `src/kiekkokeskus/nhl.py`, `tests/test_nhl_stats_rest.py` (new),
`tests/test_nhl.py`.

Replace the 10 ad-hoc stats REST URL builders with one `url_stats_rest(...)` function plus
the sort constants (see Technical Specification). Add `TBL_FRANCHISE_ID = 31` constant.
Delete:
- `url_skater_summary`, `url_skater_realtime`, `url_skater_faceoff` (TBL overloads)
- `url_team_summary`
- `url_skater_summary_nationality`, `url_skater_realtime_nationality`,
  `url_skater_faceoff_nationality`, `url_goalie_summary_nationality`
- `url_skater_rookies_nationality`, `url_goalie_rookies_nationality`
- `_bios_url`, `url_skater_bios`, `url_goalie_bios` (collapsed into `url_stats_rest` with
  `SORT_SKATER_BIOS`/`SORT_GOALIE_BIOS`)

In `fetch(url, ...)` → `except HTTPError` arm: read `e.read()`, truncate to 200 chars,
append `body={snippet!r}` to the `FetchError` message. Keep the retry/backoff logic for
429/5xx intact.

**Tests** (all new in `tests/test_nhl_stats_rest.py`):
- `test_reference_url_byte_match` — asserts the init's reference URL matches exactly.
- `test_terms_sorted_alphabetically` — pass terms in `{"gameTypeId": 2, "franchiseId": 31}`
  order → URL has `franchiseId=31 and gameTypeId=2 and seasonId<=...`.
- `test_quoted_vs_bare_values` — int goes bare, str goes quoted.
- `test_season_range` — exactly `seasonId<=X and seasonId>=X` (no bare `seasonId=X`).
- `test_quoted_isRookie` — `isRookie="1"` not `isRookie=1`.
- `test_limit_cap` — `limit=200` raises `ValueError`.
- `test_sort_whitelist_shape` — sort emitted as the exact JSON blob the API expects.
- `test_encoding_bytes` — spaces → `%20` (not `+`), `<` → `%3C`, `>` → `%3E`, `"` → `%22`,
  `=`/`:`/`,` unencoded inside sort/cayenneExp.
- One test per report family building its canonical URL (skater-bios, goalie-bios,
  skater-summary-TBL, skater-realtime-TBL, skater-faceoff-TBL, team-summary,
  summary/realtime/faceoff/goalie-summary FIN, rookies-skater/goalie) with snapshot-style
  expected strings.

**Tests updated** (`tests/test_nhl.py`):
- `test_fetch_400_body_in_error_text` — fake opener returns an HTTPError whose `.read()`
  gives `b'{"message":"Unsupported request (TEAM)"}'`. Assert the raised `FetchError`
  message contains `Unsupported request (TEAM)`.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_nhl.py tests/test_nhl_stats_rest.py -q` green.
- [ ] `grep -n '_stats_rest_team_url\|_stats_rest_nationality_url\|_bios_url\|url_skater_summary\|url_team_summary\|url_goalie_summary_nationality' src/kiekkokeskus/` returns empty — all old builders are gone.
- [ ] `wc -l src/kiekkokeskus/nhl.py` well under 500.

**Commit**: `feat(11): url_stats_rest — canonical NHL.com query form; 400 body in manifest error`.

### Step 3: Capture 12 real fixtures via the new builder
**Files**: `tests/fixtures/*.json.gz`, `tests/fixtures/README.md`.

With the builder in place, a one-off Python script (not committed; a brief inline block in
the commit's body for provenance) captures each of the 12 reports into
`tests/fixtures/{slug}__2026-12-19.json.gz`:

```bash
.venv/bin/python - <<'PY'
import gzip, json, pathlib, urllib.request
from kiekkokeskus import nhl
from kiekkokeskus.nhl import (
    url_stats_rest, SORT_POINTS, SORT_HITS, SORT_FACEOFFS, SORT_TEAM_SUMMARY,
    SORT_GOALIE, SORT_SKATER_BIOS, SORT_GOALIE_BIOS, TBL_FRANCHISE_ID,
)
# ... one capture per (slug, builder-call) tuple from the 12-row table in the init spec.
PY
```

The Oct-10 fixtures stay in place — they remain the authoritative inputs for the builder
goldens (Step 5 rationale). Bios is now a single-page fetch because 47 total < 100, so
only `__p0` exists per family; that matches today's Oct-10 bios fixtures which are also
`__p0`.

**Validation**:
- [ ] All 12 new fixtures present, gzipped, valid JSON, status 200.
- [ ] `tests/fixtures/README.md` has one provenance row per new fixture.
- [ ] `git log --name-status` on this commit shows 12 additions and zero deletions.
- [ ] Oct-10 fixtures untouched: `ls tests/fixtures/*__2026-10-{09,10}* | wc -l` matches
      pre-commit count.

**Commit**: `test(11): capture 12 canonical stats REST fixtures (2026-12-19)`.

### Step 4: Handler — paginate at 100, consume merged payloads
**Files**: `src/kiekkokeskus/handler.py`, `tests/test_handler.py`.

Extract `_paginate_stats_rest(...)` (single-loop replacement for the three current stats
REST loops — TBL, team-summary, FIN, FIN-rookies). Signature per Technical Specification.
Bios stays as its own loop because the builder still consumes bios as a list of pages.

Call sites changed:
- `bodies["skater-summary"] = _paginate_stats_rest(... path="skater/summary", sort=SORT_POINTS, terms={"franchiseId": TBL_FRANCHISE_ID, "gameTypeId": 2}, season=season)`
- …and analogues for the remaining 9 stats REST reports.
- Bios loop keeps its `limit=100` while iterating pages; `url_stats_rest(path="skater/bios",
  sort=SORT_SKATER_BIOS, terms={"gameTypeId": 2, "nationalityCode": "FIN"}, season=season,
  start=start, limit=100)` replaces `_bios_url(...)`.

**Tests added** to `tests/test_handler.py`:
- `test_stats_rest_pagination` — handler fed a synthetic page-0 response with `total=150`
  (the `__total-150` fixture) and a page-1 response with 50 rows: assert two fetches,
  slugs `skater-summary-TBL__20262027` and `skater-summary-TBL__20262027__p1`, merged
  payload has 150 rows.
- `test_stats_rest_400_body_in_manifest_error` — fake fetch_fn raises a `FetchError`
  containing `Unsupported request (TEAM)`; manifest row's `error` field contains that
  string (truncated `<=` 200 chars).
- `test_pagination_guard_over_10_pages` — fake fetch_fn returns a page with `total=10_000`;
  handler stops after 10 pages, marks the last manifest row as errored with
  `StatsRestTruncated`.
- `test_stats_rest_page_overlap_raises` — fake fetch_fn returns page 0 with `playerId 100`
  present and `total=200`, page 1 with `playerId 100` present too (row shifted between
  fetches). Assert `StatsRestPageOverlap` raised; manifest row errored; no merged payload
  returned.

Existing happy-path handler tests update their fetch stubs to match the new URL shape (they
substring-match on the URL anyway, so changing `teamAbbrevs="TBL"` → `franchiseId=31` is a
mechanical rename).

**Validation**:
- [ ] `.venv/bin/pytest tests/test_handler.py -q` green with the three new tests.
- [ ] `wc -l src/kiekkokeskus/handler.py` — under 500.

**Commit**: `feat(11): handler — paginate stats REST at 100 via _paginate_stats_rest helper`.

### Step 5: Parse-contract shape check — Dec-19 fixtures match Oct-10 field names + types
**Files**: `tests/test_stats_rest_shape_parity.py` (new).

**No golden regeneration.** Composing goldens from Dec-19 stats REST + Oct-10 api-web
(standings, club-stats, club-schedule, boxscores) would mix two months apart: December
stat lines joined onto an October roster. The golden would still pass a key-parity test
and be meaningless. The response shapes haven't changed (observed 2026-12-19), so the
builders don't need new inputs.

Instead, add one parse-contract test file that reads **each pair** of (Oct-10 fixture,
Dec-19 fixture) and asserts: for every row, the set of top-level keys is identical and
each shared key's Python type matches. That is a direct test of "the NHL didn't rename
anything" — a `savePct` → `savePercentage` change would fail here before it ever reaches
a live deploy.

```python
# tests/test_stats_rest_shape_parity.py
"""Shape-parity check for the stats REST reports after the 2026-12-19 canonical-query
switch (ADR-044). Oct-10 fixtures remain the authoritative builder golden inputs; Dec-19
fixtures are compared only for row-level key names + types."""

PAIRS = [
    ("skater-summary-TBL__20262027__2026-10-09.json.gz",
     "skater-summary-TBL__20262027__2026-12-19.json.gz"),
    ("skater-realtime-TBL__20262027__2026-10-09.json.gz",
     "skater-realtime-TBL__20262027__2026-12-19.json.gz"),
    # ... 10 more pairs, one per report
]

def _row_shape(row: dict) -> dict[str, type]:
    return {k: type(v) for k, v in row.items() if v is not None}

@pytest.mark.parametrize("old_name,new_name", PAIRS)
def test_report_shape_unchanged(old_name, new_name):
    old = _load(old_name)["data"]
    new = _load(new_name)["data"]
    # Union of shapes across all rows (fields can be absent on some rows per ADR-015).
    old_shape = {}
    new_shape = {}
    for row in old:
        for k, t in _row_shape(row).items():
            old_shape.setdefault(k, set()).add(t)
    for row in new:
        for k, t in _row_shape(row).items():
            new_shape.setdefault(k, set()).add(t)
    # Compare: same key set, same observed-type set per key.
    assert set(old_shape) == set(new_shape), (
        f"{new_name}: keys differ — removed {set(old_shape) - set(new_shape)}, "
        f"added {set(new_shape) - set(old_shape)}"
    )
    for k in old_shape:
        assert old_shape[k] == new_shape[k], (
            f"{new_name}: key {k} type mismatch — old {old_shape[k]} vs new {new_shape[k]}"
        )
```

Row counts between Oct and Dec fixtures will differ (29 TBL skaters today, ~24 in early
October). That's fine — the test walks the union of keys observed across all rows in each
file, so it's robust to row count changes and to per-row absent fields (ADR-015). It fails
only when a field disappears, appears, or changes type between the two captures. That is
the narrow guarantee this test is making: "the NHL didn't rename anything in response
fields". The builder-level check "every TBL row has `teamAbbrevs == 'TBL'`" moves to this
file too, reading the Dec-19 fixture directly (it's a fixture-contract test, not a builder
test).

```python
def test_dec19_tbl_rows_all_have_tbl_abbrev():
    """franchiseId=31 returned TBL-only rows on 2026-12-19 (ADR-044 verification). Guards
    the ADR-035 known-issue: traded Finn could introduce other-team rows."""
    for name in [
        "skater-summary-TBL__20262027__2026-12-19.json.gz",
        "skater-realtime-TBL__20262027__2026-12-19.json.gz",
        "skater-faceoff-TBL__20262027__2026-12-19.json.gz",
    ]:
        data = _load(name)["data"]
        teams = {r.get("teamAbbrevs") for r in data}
        assert teams == {"TBL"}, f"{name}: teamAbbrevs set {teams} not {{'TBL'}}"
```

**TBL_FRANCHISE_ID stays only in `nhl.py`.** The builder doesn't use it — this PRP already
notes that `teamAbbrevs == "TBL"` on every response row keeps the builder join unchanged.
Defining it twice is clutter; `build_bolts.py` stays as-is.

**Validation**:
- [ ] `.venv/bin/pytest tests/test_stats_rest_shape_parity.py -q` green with 12 pairs + 1
      TBL-abbrev check.
- [ ] `git status` does **not** list `tests/golden/bolts.json` or `tests/golden/leijonat.json`
      — goldens are untouched.
- [ ] `grep -n 'TBL_FRANCHISE_ID' src/kiekkokeskus/` finds exactly one definition (nhl.py).

**Commit**: `test(11): stats REST shape-parity Oct-10 vs Dec-19 — guards against NHL field renames`.

### Step 6: Infra — alarm description (P1.2)
**Files**: `infra/lib/kiekkokeskus-stack.ts`, `infra/test/kiekkokeskus-stack.test.ts`.

Separate commit (`infra(11)`) because it's infra-only.

**Validation**:
- [ ] `cd infra && npm test` green including the new assertion.
- [ ] `cd infra && AWS_PROFILE=default npx cdk diff` shows **only**
      `AlarmDescription` added to `kiekkokeskus-collector-errors` and the Lambda code asset
      hash. Nothing else.

**Commit**: `infra(11): errors alarm description names first debug step`.

### Step 7: Pre-deploy inspection
```bash
.venv/bin/pytest -q
cd infra && PATH="/opt/homebrew/opt/node@22/bin:$PATH" npm test
node --test "site/kiekkokeskus/*.test.js"
node --test "site/bolts/*.test.js"
node --test "site/leijonat/*.test.js"
cd infra && PATH="/opt/homebrew/opt/node@22/bin:$PATH" AWS_PROFILE=default npx cdk diff
```

Read the diff. Expected: only `CollectorErrorsAlarm.AlarmDescription` and the Lambda code
asset. Any other change → STOP.

**No commit.** Human gate (ADR-032 posture).

### Step 8: Deploy + manual invoke
```bash
.venv/bin/python scripts/deploy.py --approved
aws lambda invoke --function-name kiekkokeskus-collector --profile default --region us-east-1 out.json && cat out.json
aws logs tail /aws/lambda/kiekkokeskus-collector --since 5m --profile default --region us-east-1 | grep -E 'series|health_written|ERROR'
.venv/bin/python scripts/smoke.py
```

**Validation**:
- [ ] Lambda response `{"status":"ok", "rawCount": N, "built": ["bolts","leijonat"]}`
      with N in the 24–45 range in-season (12 stats REST + 1 schedule + 1 standings +
      1 club-schedule + 1 club-stats + boxscores + club-stats fan-out). Today's manual
      invoke on 2026-12-19 writes `dataDate: 2026-12-18`.
- [ ] CloudWatch log line `{"event":"series","gapFilled":2,"points":N}` — Dec 16 + Dec 17
      healed from dated standings. `gapFilled` does NOT count today's `dataDate` point
      (PRP-09 precedent: `gapFilled: 10, points: 11` on 11-day first run).
- [ ] `aws s3 ls s3://jurigregg-static-site/data/kiekkokeskus/ --profile default` shows
      `bolts.json`/`leijonat.json`/`_health.json` all with today's timestamp.
- [ ] `aws s3 ls s3://jurigregg-static-site/data/kiekkokeskus/history/ --profile default`
      shows a new `2026-12-18/` prefix (today's snapshot). `2026-12-16/` and `2026-12-17/`
      stay missing — those snapshot days are unrecoverable.
- [ ] `smoke.py` returns 0 — including the series block checking `lastPoint.date ==
      bolts.dataDate` (both `2026-12-18`).
- [ ] CloudWatch alarm `kiekkokeskus-collector-errors` returns to `OK` and the next
      scheduled run (tomorrow 10:05 ET writing `dataDate: 2026-12-19`) stays quiet.

**No commit** (operational step).

### Step 9: Browser pass on live `/bolts` + `/leijonat`
Manual (TESTING.md Layer 7), both desktop + 375 px:
- [ ] Both pages' `data-slot="header"` footer shows today's `generatedAt`.
- [ ] `performance.getEntriesByType('resource')` lists **2** data requests for `/bolts`
      (`bolts.json` + `history/20262027/series.json`) and **1** for `/leijonat`
      (`leijonat.json`) — fetch-once contract (ADR-030) preserved.
- [ ] Spot-check: top skater's stats line (e.g. GP/G/A/P) matches NHL.com's own TBL stats
      page.
- [ ] Pace chart on `/bolts` fills to today's `dataDate` with no gaps (series.json healed
      12/16–12/18).
- [ ] EN ⇄ FI toggles every string.

### Step 10: Documentation
**Files**: `docs/DECISIONS-DATA.md` (ADR-044), `docs/TESTING.md` (new gotcha rows block),
`docs/TASK.md` (move init-11 to Recently Completed; note lost snapshot dates;
`last updated: 2026-12-19`).

ADR-044 body (goes in DECISIONS-DATA.md since it is a payload fact):
- Title: *Stats REST requests use NHL.com's canonical query form*.
- Supersedes the request shapes in ADR-035 and ADR-037; the field semantics in those ADRs
  still hold.
- Decision block names the 8 rules (params order, limit ≤ 100 + `start` paging,
  `seasonId<=`/`>=` range, `gameTypeId=2` everywhere, `franchiseId=31` for Tampa,
  terms in alphabetical order, `isRookie="1"` quoted, whitelisted sort per report with
  `playerId` as the universal tiebreaker, NHL.com's exact percent-encoding).
- Verified live block names the four 400 classes reproduced with crafted queries and the
  canonical URL that returns 200.
- Open-items block carries the ADR-035 traded-player question forward: `franchiseId=31`
  behavior on a Finn traded in mid-season is unverified; `teamAbbrevs` in multi-team
  responses is also unverified; re-verify at the first such trade.

TESTING.md additions under a `#### init-11 additions (ADR-044)` block cover the new
gotcha-matrix rows listed in Testing Requirements below.

TASK.md: move init-11 to Recently Completed with a one-line outcome noting the two
irrecoverable snapshot dates: `history/2026-12-16/{bolts,leijonat}.json` and
`history/2026-12-17/` — these snapshots are **not** backfillable because the player-stat
endpoints that feed them have no dated form. Today's run writes `history/2026-12-18/`
correctly. The series file **is** backfillable (ADR-009; Dec 16 + Dec 17 points healed
automatically in the first green run).

**Validation**:
- [ ] `grep -n "ADR-044" docs/DECISIONS-DATA.md` finds the heading.
- [ ] `grep -n "init-11" docs/TASK.md` finds the Recently Completed block.
- [ ] `grep -c "next free number is \`12\`" docs/TASK.md` — 1.
- [ ] `.venv/bin/pytest -q` still green.

**Commit**: `docs(11): ADR-044, TESTING matrix rows, TASK complete`.

---

## Testing Requirements

| Layer (TESTING.md) | Tests | Fixture / Gotcha row |
|---|---|---|
| 1 Parse contract | `parse/stats_rest` unchanged (field semantics stable); the merge path is in `_paginate_stats_rest` and tested at Layer 3. | — |
| 1 URL builder | `tests/test_nhl_stats_rest.py`: `test_reference_url_byte_match`, `test_terms_sorted_alphabetically`, `test_quoted_vs_bare_values`, `test_season_range`, `test_quoted_isRookie`, `test_limit_cap`, `test_sort_whitelist_shape`, `test_encoding_bytes` + 12 per-report snapshot tests | ADR-044 |
| 1 Fetch error path | `tests/test_nhl.py::test_fetch_400_body_in_error_text` | `stats-rest-400__{SEASON,TEAM,CANONICAL_ORDER,PAGINATION}__2026-12-19.json.gz` (ADR-044) |
| 2 Builder goldens | `tests/test_build_bolts.py` / `test_build_leijonat.py` — unchanged (goldens stay the same; Oct-10 fixtures remain the authoritative inputs). | — |
| 2 Fixture shape | `tests/test_stats_rest_shape_parity.py` — each Oct-10 ↔ Dec-19 pair has identical row key set + matching observed types; Dec-19 TBL rows all have `teamAbbrevs == "TBL"` | 12 × Dec-19 fixtures + ADR-044 |
| 3 Orchestration | `tests/test_handler.py::test_stats_rest_pagination` (synthetic `__total-150` fixture → 2 fetches, merged 150 rows, `__p1` slug) | ADR-035 pagination guard ties in |
| 3 Orchestration | `tests/test_handler.py::test_stats_rest_400_body_in_manifest_error` | `stats-rest-400__TEAM` fixture |
| 3 Orchestration | `tests/test_handler.py::test_pagination_guard_over_10_pages` | synthetic |
| 4 Infra | `kiekkokeskus-stack.test.ts::errors alarm has a debug-hint description` | — |
| 6 Smoke | existing series/bolts checks already cover the live state after deploy | — |
| 7 Manual | browser pass on `/bolts` + `/leijonat` (desktop + 375 px) | — |

### New gotcha-matrix rows (append to `docs/TESTING.md`)

| ADR | Layer | Gotcha | Input | Assert |
|---|---|---|---|---|
| 044 | 1 fetch | canonical URL | builder call matching init's reference | output byte-equal |
| 044 | 1 fetch | term order | `{"gameTypeId": 2, "franchiseId": 31, "nationalityCode": "FIN"}` passed in that order | emitted alphabetically: `franchiseId … and gameTypeId … and nationalityCode …` |
| 044 | 1 fetch | encoding | terms with spaces/`<`/`>`/`"` | emitted bytes: `%20`, `%3C`, `%3E`, `%22` (not `+`) |
| 044 | 1 fetch | quoted rookie | `terms={"isRookie": "1"}` (str) | `isRookie=%221%22` |
| 044 | 1 fetch | bare int | `terms={"franchiseId": 31}` | `franchiseId=31` (no quotes) |
| 044 | 1 fetch | season range | `season="20262027"` | `seasonId%3C=20262027%20and%20seasonId%3E=20262027` |
| 044 | 1 fetch | limit cap | `limit=200` | `ValueError` |
| 044 | 1 fetch | goalie sort | `SORT_GOALIE` | 3-key `wins DESC, savePct DESC, playerId ASC` (NOT 2-key) |
| 044 | 1 fetch | 400 body in error | opener returns `HTTPError` with body `{"message":"Unsupported request (TEAM)"}` | `FetchError` message contains `Unsupported request (TEAM)` and the body is truncated to ≤ 200 chars |
| 044 | 3 handler | stats REST paging | synthetic `__total-150` | 2 fetches; slugs `…__{season}` and `…__{season}__p1`; merged payload has 150 rows |
| 044 | 3 handler | pagination guard | synthetic `total=10_000` | handler stops at page 9 inclusive (10 pages), last manifest row errored with `StatsRestTruncated` |
| 044 | 3 handler | page overlap on `playerId` | synthetic 2-page with the same `playerId` on both pages | `StatsRestPageOverlap` raised; manifest row errored; no merged payload (same posture as `BiosDuplicateError`, ADR-011) |
| 044 | 3 handler | 400 body in manifest | fake fetch raises `FetchError` with `Unsupported request (TEAM)` | manifest row `error` contains that string (≤ 200 chars) |
| 044 | 2 fixture | TBL rows via franchiseId | 2026-12-19 fixture | every row `teamAbbrevs == "TBL"` |
| 044 | 2 fixture | shape parity Oct-10 vs Dec-19 | each paired fixture | identical top-level key set per row; matching observed Python types per key (catches NHL field rename at source) |
| 044 | 4 infra | alarm description | synth stack | `AlarmDescription` contains `_manifest.json` |

---

## Error Handling and Edge Cases

| Case | Source | Handling | Test |
|---|---|---|---|
| 400 Unsupported request (X) | NHL tightens the API | `nhl.fetch` reads `e.read()`, appends `body={snippet!r}` (≤ 200 chars) to `FetchError`; handler records the full message in `manifest.requests[].error`; `had_error` branch in handler raises; alarm fires. | `test_fetch_400_body_in_error_text`, `test_stats_rest_400_body_in_manifest_error` |
| `limit > 100` in code | caller mistake | builder raises `ValueError` locally | `test_limit_cap` |
| Terms passed in wrong alphabetical order | caller convenience | builder sorts them by key | `test_terms_sorted_alphabetically` |
| Goalie rookies returns 0 rows | no FIN goalie rookies in-season yet | parser path still runs; `_rookie_id_set(bodies.get("goalie-rookies-FIN"))` returns `set()`; `rookie` flag stays `False` on every goalie | fixture capture at Step 3 validates this is a 200 + empty response |
| `franchiseId=31` returns a row whose `teamAbbrevs` is not `"TBL"` (e.g. Finn traded in) | ADR-035 Known Issue (carried forward to ADR-044) | out of scope for this PRP; builders still `teamAbbrevs`-check via `club-stats-by-team`; `test_build_bolts_rows_carry_tbl_abbrev` asserts the current fixture holds | — |
| Lost snapshots 2026-12-16..18 | 3-day outage | `history/{dataDate}/{bolts,leijonat}.json` are not backfillable (undated endpoints); accept and note in TASK.md | — |
| 10-page pagination guard trips | NHL ever returns `total >> expected` | manifest row errored with `StatsRestTruncated`; `had_error` raises; no partial writes | `test_pagination_guard_over_10_pages` |
| 400 body is truncated (>200 chars) | long NHL body | `body_snippet = raw_body.decode('utf-8', errors='replace')[:200]`; manifest row carries the prefix | implicit in `test_fetch_400_body_in_error_text` (fed a 500-char body) |

---

## Cost Impact

Marginally **lower** in requests/run: instead of 12 single-page stats REST fetches, in-season
today's row counts (29 TBL, 39 FIN, 8 FIN goalies, 6 FIN rookies, 32 teams, all FIN + rookie
reports under 40) all fit on **one** 100-row page each. Only if a report total ever grows
past 100 (e.g. 100+ FIN skaters across franchises in a future season) will a second page
fire. Storage per raw object is slightly smaller (100-row page instead of 1000-row page).

No new per-month costs.

---

## Rollback Plan

1. **Code**: `git revert` the init-11 commits in reverse order (docs → infra → goldens →
   handler → fixtures step 3 → builder → fixtures step 1 → start), then
   `.venv/bin/python scripts/deploy.py --approved`. The collector reverts to the pre-11
   URL builders — which the NHL rejects — so this is only useful if post-rollback the NHL
   restores its pre-tightening behavior.
2. **Data**: `bolts.json`/`leijonat.json` from before the first green init-11 run can be
   restored from S3 noncurrent versions (ADR-023 keeps 7 days). The series file is always
   rebuilt by the next run from dated standings (ADR-009), so rollback doesn't risk losing
   it. Snapshots lost 2026-12-16..18 are already unrecoverable — rollback doesn't change
   that.
3. **Verify**: `python scripts/smoke.py` + Chrome pass as per Step 9.
4. **IAM**: unchanged this PRP — no rollback needed on ADR-042's statements.

---

## Open Questions

(none — all three Verify-in-PRP items resolved. Two surprises recorded above and reflected
in the ADR-044 text: goalie sort needs the `playerId` tiebreaker; `franchiseId=31`
behavior on traded-in Finns is deferred until first trade.)

---

## Confidence Scores

| Dimension | Score (1-10) | Notes |
|-----------|--------------|-------|
| Clarity | 9 | Builder signature, sort constants, paging path, 400-body capture, fixture set all pinned. One subtlety (goalie sort = 3-key) is explicit in the spec and tests. |
| Feasibility | 9 | Stdlib-only (no new deps); reuses existing pagination pattern from bios; handler stays under 500 lines because the stats REST loop consolidates. Builder output unchanged, so builders don't need to change. |
| Completeness | 9 | Every init Must-Have maps to a step; every rejection class has a fixture; the 10-page guard + 400-body path have tests. Golden key-parity test locks the builder output against silent field renames. |
| Payload certainty | 10 | All four Verify-in-PRP items resolved live on 2026-12-19. The reference URL returns 200 and 29 TBL rows; all four 400 bodies reproduce exactly; FIN hits+totalFaceoffs sorts confirmed; goalie 2-key sort confirmed to fail and 3-key confirmed to succeed. |
| **Average** | **9.25** | ≥ 7 and no score below 5 → PRP is Ready. |
