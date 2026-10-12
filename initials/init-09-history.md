# init-09: Points Pace History

**Created**: 2026-10-12
**Phase**: 4 History
**Depends On**: init-03 (collector, raw archive), init-04 (`bolts.json`, standings parser), init-07
(`/bolts`, shared controller), init-10 (latest `bolts.json` shape)
**ADRs**: ADR-003, 006, 007, 009, 013, 014, 020, 022–024, 032, 033, 036, 039; adds ADR-042
(season series in S3) and ADR-043 (charts are hand-rolled SVG) in DECISIONS.md

---

## Problem Statement

`/bolts` shows where Tampa stands today, but not how it got there or whether the current pace
holds up against the playoff line. The NHL lets us fetch standings for any past date (ADR-009),
but nothing builds a season series from that yet, and the planned chart has an open rendering
question (TASK.md: "hand-rolled SVG vs. a single vendored library").

## Goal

The collector keeps one small per-season series file of Tampa's points and the playoff cut line,
one point per date. It fills in any missing dates by itself from dated standings. `/bolts` shows
a points-pace chart from that file plus an "82-game pace" figure. The chart is hand-rolled SVG,
with no library.

## Requirements

### Must Have (P0)

0. **Settle the open question.** Charts are hand-rolled SVG (ADR-043). Remove "Chart rendering"
   from TASK.md's Open Questions in the close-out commit, and update PLANNING.md's "Charts: OPEN"
   line to point at ADR-043.

1. **Series file.** `data/kiekkokeskus/history/{season}/series.json`, for example
   `history/20262027/series.json`. One file per season, so a future last-season overlay is just a
   second fetch.

   ```
   {
     "schemaVersion": 1,
     "generatedAt": "…Z",
     "season": "20262027",
     "team": "TBL",
     "points": [
       { "date": "2026-10-01", "gp": 1, "pts": 0, "cutTeam": "WSH", "cutGp": 1, "cutPts": 2 },
       …
     ]
   }
   ```

   - **One point per calendar date** from Tampa's first regular-season game date (from the club
     schedule already fetched, ADR-014) through `dataDate`, ascending, with no gaps. Off days
     repeat the previous values, so the chart steps.
   - `gp`, `pts`: Tampa's row in `standings/{date}` (ADR-009: a date includes that date's games).
   - **Cut line** = the team holding the conference's last playoff spot that day: the Eastern
     Conference row with `wildcardSequence == 2`. That's the team Tampa has to be level with to be
     in. `cutTeam` is its abbrev, plus that team's `gp` and `pts`. If Tampa is that team, `cutTeam`
     is `TBL`. This is deliberately **not** ADR-036's `playoffLine` reference, which switches
     between wildcard 2 and 3 depending on whether Tampa is in. A chart needs one stable line.
   - Cache-Control `public, max-age=300` (ADR-022), written on every successful run.

2. **Collector: read, gap-fill, write.** A new build step after `bolts.json`:
   1. Read the current season's `series.json` from S3.
   2. Work out the missing dates between the last stored point (or Tampa's first game date, if
      there's no file) and `dataDate`.
   3. For each missing date **before** `dataDate`, fetch `standings/{date}`, archived raw first
      (ADR-006) as `standings__{date}` under the run's raw folder. `dataDate` itself reuses the
      standings payload this run already fetched.
   4. Rebuild those points and write the file.

   - **Idempotent**: re-running on the same day replaces that day's point and nothing else.
   - **First run** builds the whole season so far, about 12 fetches today. A missed day
     self-heals on the next run. That's ADR-009's "a missed run is a re-fetch".
   - **Guard**: if more than 200 dates are missing, fail the run loudly instead of hammering the
     API (`SeriesGapTooLarge`). That can only happen if the file is lost late in the season; the
     fix is a manual invoke after investigating.
   - A failed standings fetch for a gap date fails the run, the same as every other fetch (ADR-032
     alarm). `bolts.json` and `leijonat.json` are already written earlier in the run, so the pages
     stay current. Only the series write is skipped.
   - A stored point whose `season` doesn't match the current season starts a new file, never mixes
     seasons.

3. **IAM** (CDK, the only infra change). The collector gets:
   - `s3:GetObject` on `arn:aws:s3:::jurigregg-static-site/data/kiekkokeskus/history/*`
   - `s3:ListBucket` on the bucket with a `s3:prefix` condition of `data/kiekkokeskus/history/*`

   With `ListBucket`, a missing key returns `404 NoSuchKey`, which means "no series yet, build from
   scratch". Without it, S3 returns `403` for a missing key, and a real permission error would
   silently trigger a full rebuild every day. So: `404` → build from scratch; `403` or anything
   else → fail the run. The existing `PutObject` grant stays. Nothing outside
   `data/kiekkokeskus/` is touched.

4. **Daily snapshots** (ADR-007, as planned): each run also writes
   `data/kiekkokeskus/history/{dataDate}/bolts.json` and `…/leijonat.json` (copies of what it
   just published, `public, max-age=300`). No page reads them yet. They're insurance for player
   and club stats, which have no dated endpoint. **No `history/index.json`** for now; it's added
   when a page needs to list snapshots (ADR-042 records the deferral).

5. **Page: pace section on `/bolts`**, between the card row and the skaters table, in a
   `.kk-card` titled `pace.title`.
   - **Lazy second fetch**: `/data/kiekkokeskus/history/{season}/series.json`, where `season`
     comes from the already-loaded `bolts.json`. It's requested after the main render, so
     `bolts.json` is still the only blocking request (PLANNING: "history charts lazy-load"). One
     fetch per page load; toggling, sorting and filtering never re-fetch either file.
   - **Schema check**: `schemaVersion !== 1` or a fetch failure shows `pace.unavailable` inside
     the card. The rest of the page is unaffected.
   - **Chart** (ADR-043):
     - x = date (season to date), y = points, two step lines
     - Tampa: solid, `--kk-text`
     - cut line: dashed, `--kk-muted`
     - a direct label at each line's right end (`Tampa Bay`, `pace.cutLabel` with the current
       `cutTeam`)
     - y ticks every 5 or 10 points (whichever gives 3–6 ticks)
     - x ticks at month starts, with the month name via `Intl` (`Oct` / `loka`)
     - no legend box
     - Responsive SVG (`viewBox`, width 100%), height 240 px desktop / 200 px under 600 px.
   - **Pace figure** above the chart: `pace.projection` with
     `n = round(pts / gp × 82)` once `gp ≥ 5`, otherwise `pace.early`.
   - **States**: fewer than 2 points → `pace.empty` instead of the chart (the projection line still
     follows the gp rule).
   - **Accessibility**: the `<svg>` has `role="img"` and an `aria-label` built from
     `pace.summary` (latest values). The chart has no interactive elements.

6. **Chart code** (`site/kiekkokeskus/chart.js`, shared, so `/leijonat` can use it later).
   - Pure `paceGeometry(points, { width, height, lang })` returns path `d` strings for both lines,
     tick positions and labels, and end-label positions. It's tested in Node with no DOM.
   - A thin `renderPaceChart(root, geometry)` writes the SVG. It's covered by the Chrome pass.
   - Under 250 lines; no dependencies.

7. **Strings** (`strings.js`; parity test applies):

   | Key | EN | FI |
   |---|---|---|
   | `pace.title` | Points pace | Pistetahti |
   | `pace.projection` | 82-game pace: {n} points | 82 ottelun tahti: {n} pistettä |
   | `pace.early` | Pace appears after five games. | Tahti näytetään viiden ottelun jälkeen. |
   | `pace.empty` | The chart fills in as the season goes. | Kaavio täyttyy kauden edetessä. |
   | `pace.unavailable` | Pace chart unavailable. | Pistetahtikaavio ei ole saatavilla. |
   | `pace.tblLabel` | Tampa Bay | Tampa Bay |
   | `pace.cutLabel` | Playoff line ({team}) | Pudotuspeliviiva ({team}) |
   | `pace.summary` | Tampa Bay: {pts} after {games}. Playoff line: {cutPts}. | Tampa Bay: {pts}, {games}. Pudotuspeliviiva: {cutPts}. |

   `{pts}` and `{cutPts}` use `tp('unit.pts', …)`, and `{games}` uses
   `tp('lastNight.games', …)`. Both already exist.

8. **Smoke** (`scripts/smoke.py`): the current season's
   `/data/kiekkokeskus/history/{season}/series.json` returns 200, valid JSON, `schemaVersion` 1,
   `max-age=300`, and its last point's `date` equals `bolts.json`'s `dataDate`. Read the season
   from the live `bolts.json`.

### Should Have (P1)

1. A one-line CloudWatch log per run: `{"event": "series", "gapFilled": n, "points": total}`, so
   a surprise rebuild is visible in the logs.

### Nice to Have (P2)

1. Hovering or tapping the chart shows the date and values. Skip unless it stays small; the end
   labels already carry the latest numbers.

## Output / Data Contract

| Field | Source → path | Units / type | Nullable |
|---|---|---|---|
| `schemaVersion`, `generatedAt`, `season`, `team` | envelope (`season` per ADR-033) | int, ISO Z, string, `"TBL"` | no |
| `points[].date` | the standings date requested | `YYYY-MM-DD` (ET game date) | no |
| `points[].gp`, `pts` | `standings/{date}` → TBL row `gamesPlayed`, `points` | int | no |
| `points[].cutTeam` | same payload → East row with `wildcardSequence == 2` → `teamAbbrev.default` | abbrev | yes (if no such row; verify) |
| `points[].cutGp`, `cutPts` | that row → `gamesPlayed`, `points` | int | yes (with `cutTeam`) |

- **schemaVersion**: new file, `1`. `bolts.json` and `leijonat.json` are unchanged.
- **S3 keys written**: `data/kiekkokeskus/history/{season}/series.json`,
  `data/kiekkokeskus/history/{dataDate}/{bolts,leijonat}.json`, plus gap-fill raw standings under
  `data/kiekkokeskus/raw/{runDate}/`. Page deploy: `kiekkokeskus/` (`chart.js`, `strings.js`,
  CSS) and `bolts/`.

## Fixtures and Gotchas

| Fixture to capture | Why | Gotcha rows (ADR) |
|---|---|---|
| raw `standings__2026-10-0{1..9}` and `standings__2026-10-10` from the production archive (copy, don't refetch) | builds a real season-to-date series in tests | 009, 042 |
| existing `standings__2026-04-01__2026-10-03` (previous season) | season-mismatch path starts a new file | 033, 042 |
| one of the above, variant `__no-wildcard2` (East row with `wildcardSequence == 2` removed) | `cut*` → null, no crash | 015, 042 |

New gotcha-matrix rows:

| Layer | Gotcha | Assert |
|---|---|---|
| builder | no series yet (S3 404) | builds from TBL's first game date to `dataDate`, ascending, no gaps |
| builder | series up to date minus 3 days | fetches exactly 3 dated standings (the fourth date reuses this run's payload); old points untouched |
| builder | same-day re-run | replaces only that date's point; length unchanged |
| builder | S3 403 on read | run fails; nothing written; no gap fetches |
| builder | gap > 200 | `SeriesGapTooLarge`; no fetches |
| builder | stored file from a previous season | new file for the current season; old one untouched |
| builder | off day (no TBL game) | point repeats previous `gp`/`pts` |
| builder | TBL is wildcard 2 | `cutTeam == "TBL"` |
| builder | no East row with `wildcardSequence == 2` | `cutTeam`/`cutGp`/`cutPts` null |
| infra | CDK assertions | `GetObject` scoped to `data/kiekkokeskus/history/*`; `ListBucket` with the prefix condition; no other new statements |
| page | `gp < 5` | `pace.early`, no number |
| page | `gp ≥ 5` | `round(pts / gp × 82)` (e.g. 8 pts / 5 gp → `131`) |
| page | fewer than 2 points | `pace.empty`, no SVG |
| page | series fetch fails or wrong schema | `pace.unavailable`; rest of `/bolts` renders; `bolts.json` still fetched once |
| page | geometry | both paths start at the first date and end at the last; y domain covers max of both lines; 3–6 y ticks; month ticks localized |
| page | cut null on some points | cut line has a gap there (path break), no NaN in `d` |

## UI

- **Strings**: P0.7.
- **Placement**: `/bolts`, a new card between the three-card row and the skaters card.
- **Mobile**: card full width, chart height 200 px, end labels shrink to 12 px; no horizontal
  scroll.
- **States**: loading (card shows `table.loading` until the series arrives), empty, early,
  unavailable (P0.5).

## Ownership Check

- **AWS resources created or changed**: collector role gains `GetObject` and `ListBucket`
  (prefix-conditioned) on `data/kiekkokeskus/history/*`; Lambda code. Nothing else.
- **S3 prefixes written**: `data/kiekkokeskus/` (series, snapshots, raw), `kiekkokeskus/`,
  `bolts/`.
- **Touches anything owned by the main site?** No. The bucket stays imported; no bucket policy
  change (IAM is on our role).

## Success Criteria

- [ ] `pytest` (≥ 80%) green with every builder row above; `npm test` (infra) asserts the IAM scope
- [ ] `node --test` (all three globs) green with every page row above
- [ ] `cdk diff` shows only the role policy additions and the Lambda code asset. Review the policy
      text before `--approved`.
- [ ] After a manual invoke: `series.json` exists for `20262027`, starts at Tampa's first game
      date, ends at `dataDate`, has one point per date; raw folder shows the gap-fill standings;
      the log line shows `gapFilled`
- [ ] A second manual invoke the same day: `gapFilled: 0`, same point count
- [ ] `/bolts` in Chrome, desktop and 375 px (device emulation): chart matches the live
      `series.json` (last point's values in the end labels and the summary); pace figure correct;
      EN ⇄ FI; still exactly one `bolts.json` request plus one `series.json` request
- [ ] `smoke.py` green, including the series check
- [ ] ADR-042 and ADR-043 in DECISIONS.md; TESTING.md rows added; TASK.md and PLANNING.md updated
      (Open Question removed, Charts line points at ADR-043); init-09 complete
- [ ] No code file over 500 lines

## Out of Scope

- Last-season overlay (a second fetch of `history/20252026/series.json` later; the backfill for a
  past season is its own small spec)
- Any chart on `/leijonat`
- `history/index.json` and a snapshot browser
- Projections beyond the linear 82-game pace

## Verify in PRP

- [ ] The East conference has exactly one `wildcardSequence == 2` row in every captured standings
      payload, including the first days of the season. If day-one payloads have no wildcard
      sequencing, `cut*` is null for those points and the chart starts the cut line where it
      appears.
- [ ] A missing key returns `404 NoSuchKey` with the `ListBucket` grant (try it once against a
      scratch key under `history/` with the deployed role, or reason from the boto3 error
      shape in a unit test with Stubber).
- [ ] Tampa's first regular-season game date for 20262027 from the club schedule (expected
      2026-10-01).
- [ ] `standings/{date}` for a date with no games anywhere still returns the full table, so off
      days can be filled from a real payload. If it errors, the off-day point copies the previous
      point instead and ADR-042 says so.

## Open Questions

(none)

## Notes

### Draft ADR-042: Season series in S3, gap-filled by the collector

**Date**: 2026-10-12 · **Status**: Accepted · extends ADR-007, uses ADR-009

**Decision**
- Trend data lives in one file per season, `history/{season}/series.json`, not in N daily
  snapshots read by the browser. One fetch for the chart instead of ~200 (ADR-007's noted
  downside).
- The collector reads the file, fills any missing dates from `standings/{date}` (ADR-009), and
  writes it back. First run builds the season so far; missed runs heal on the next run. A gap
  larger than 200 dates fails the run.
- The collector role gains `s3:GetObject` on `data/kiekkokeskus/history/*` and a prefix-conditioned
  `s3:ListBucket`, so a missing key is a clean 404 and any 403 is a real error.
- The cut line is the conference's `wildcardSequence == 2` team, which is different from ADR-036's
  `playoffLine` reference because a chart needs one consistent line.
- Daily snapshots of `bolts.json` and `leijonat.json` are still written (insurance for undated
  stats). `history/index.json` is deferred until a page lists snapshots.

**Consequences**: the browser makes two requests on `/bolts` (one lazy). The collector now reads
from S3, a first for this project, scoped to `history/`.

### Draft ADR-043: Charts are hand-rolled SVG

**Date**: 2026-10-12 · **Status**: Accepted · settles the PLANNING/TASK open question

**Decision**: charts are drawn as inline SVG from a small shared module
(`site/kiekkokeskus/chart.js`) with a pure geometry function tested in Node. No chart library.

**Rationale**: the only planned chart is two step lines over dates. A library would be the first
third-party script in `site/`, add 40–200 KB against a 150 KB page budget, and need vendoring and
updates. The hand-rolled version is about 200 lines and matches the page's own tokens.

**Revisit** if a future chart needs zoom, brushing or many series.
