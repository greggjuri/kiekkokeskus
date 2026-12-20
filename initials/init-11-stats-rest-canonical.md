# init-11: Stats REST Canonical Requests

**Created**: 2026-12-19
**Phase**: Maintenance (hotfix)
**Depends On**: init-03 (fetch + raw archive), init-04 (`bolts.json`), init-05 (`leijonat.json`)
**ADRs**: ADR-003, 008, 029, 033, 035, 037; adds ADR-044 (DECISIONS-DATA.md)

> Renumbered from init-12 → init-11 during PRP generation: TASK.md's next-free was 11 at the time
> (ADR-029). ADR number matched (ADR-045 → ADR-044) since 043 was the latest existing ADR.

---

## Problem Statement

From 2026-12-17 onward, every `api.nhle.com/stats/rest` request returns **400** while every
`api-web.nhle.com` request still returns 200. The collector counts 12 errored requests and aborts
before writing anything (`handler.py:439`, `RuntimeError: collector run had 12 errored requests`).
The last good output is `dataDate` 2026-12-15, generated 2026-12-16 15:01Z. The URLs in the
2026-12-17 manifest are byte-identical to the 2026-12-16 ones, which returned 200.

The 400 bodies name what's rejected: `{"message":"Unsupported request (X)"}` with X in `SEASON`,
`TEAM`, `GAME_TYPE`, `CANONICAL_ORDER`, `PAGINATION`, `PARAM`, `SORT`, `VALUE`. The API now accepts
only queries shaped like the ones NHL.com's own stats pages send.

## Goal

All 12 stats REST requests succeed using the canonical form below. The collector writes
`bolts.json`, `leijonat.json` and the series again. Builder output is unchanged apart from the
fresh data, since the response fields are unchanged (observed 2026-12-19).

## Observed rules (2026-12-19, browser + plain curl from the Mac)

Captured from NHL.com's real requests, then varied one rule at a time. Plain `curl` with no extra
headers returned data for a canonical URL, so **no header requirements were observed**.

1. **Query params**: exactly these, in this order:
   `isAggregate=false&isGame=false&sort=<json>&start=<n>&limit=<n>&cayenneExp=<expr>`
   - `sort` omitted → `PARAM`.
2. **`limit` ≤ 100.** 100 is OK; 101, 200 and 1000 → `PAGINATION`. Page with `start`.
3. **Season**: `seasonId<=X and seasonId>=X`. Bare `seasonId=X` → `SEASON`.
4. **`gameTypeId=2` on every report**, bios included. Bios without it → `GAME_TYPE`.
5. **Team**: `franchiseId=31` for Tampa. `teamAbbrevs="TBL"` → `TEAM`. `franchiseId=31` returned 29
   skaters, all `teamAbbrevs == "TBL"`.
6. **Terms in alphabetical order**: `franchiseId`, `gameTypeId`, `isRookie`, `nationalityCode`,
   `seasonId<=`, `seasonId>=`. `gameTypeId … and franchiseId …` → `CANONICAL_ORDER`.
7. **Rookie**: `isRookie="1"` (quoted). `isRookie=1` → `VALUE`.
8. **`sort` is whitelisted per report** (`SORT` otherwise). Accepted:
   - summary / realtime / faceoffpercentages / goalie summary: one stat column `DESC`, then
     `playerId` `ASC` (e.g. `points`, `hits`, `totalFaceoffs`, `wins`+`savePct`)
   - skater bios: `lastName` `ASC_CI`, `skaterFullName` `ASC_CI`, `playerId` `ASC`
   - goalie bios: `lastName` `ASC_CI`, `goalieFullName` `ASC_CI`, `playerId` `ASC`
     (`playerId DESC` alone → `SORT`)
   - team summary: `points` `DESC`, `teamId` `ASC`
9. **Encoding**: NHL.com sends spaces as `%20`, `<`/`>` as `%3C`/`%3E`, quotes as `%22`, and leaves
   `=`, `:` and `,` inside `sort` and `cayenneExp` unencoded. Match that byte-for-byte; don't trust
   `urlencode` defaults (`+` for spaces was what we sent before).

Reference URL (returned 200 from plain curl):
```
https://api.nhle.com/stats/rest/en/skater/summary?isAggregate=false&isGame=false&sort=%5B%7B%22property%22:%22points%22,%22direction%22:%22DESC%22%7D,%7B%22property%22:%22playerId%22,%22direction%22:%22ASC%22%7D%5D&start=0&limit=100&cayenneExp=franchiseId=31%20and%20gameTypeId=2%20and%20seasonId%3C=20262027%20and%20seasonId%3E=20262027
```

## Requirements

### Must Have (P0)

0. **Spec number.** Bump TASK.md's next free number in the first commit (ADR-029).

1. **One URL builder** for stats REST, a single function in the fetch layer. Inputs: report path,
   sort spec, filter terms (dict), page `start`. It owns the param order, the alphabetical term
   order, the season range and the encoding. No call site builds a stats REST URL by hand.

2. **The 12 requests**, same slugs as today (raw archive continuity):

   | Slug | Report | Filter terms (alphabetical) | Sort |
   |---|---|---|---|
   | `skater-bios-FIN__{s}__p{n}` | `skater/bios` | `gameTypeId=2`, `nationalityCode="FIN"`, season | bios (skater) |
   | `goalie-bios-FIN__{s}__p{n}` | `goalie/bios` | same | bios (goalie) |
   | `skater-summary-TBL__{s}` | `skater/summary` | `franchiseId=31`, `gameTypeId=2`, season | `points` |
   | `skater-realtime-TBL__{s}` | `skater/realtime` | same | `hits` |
   | `skater-faceoff-TBL__{s}` | `skater/faceoffpercentages` | same | `totalFaceoffs` |
   | `team-summary__{s}` | `team/summary` | `gameTypeId=2`, season | `points`, `teamId` |
   | `skater-summary-FIN__{s}` | `skater/summary` | `gameTypeId=2`, `nationalityCode="FIN"`, season | `points` |
   | `skater-realtime-FIN__{s}` | `skater/realtime` | same | `hits` |
   | `skater-faceoff-FIN__{s}` | `skater/faceoffpercentages` | same | `totalFaceoffs` |
   | `goalie-summary-FIN__{s}` | `goalie/summary` | same | `wins`, `savePct` |
   | `skater-rookies-FIN__{s}` | `skater/summary` | `gameTypeId=2`, `isRookie="1"`, `nationalityCode="FIN"`, season | `points` |
   | `goalie-rookies-FIN__{s}` | `goalie/summary` | same with `isRookie` | `wins`, `savePct` |

   The parsers must not depend on row order. Sort is only there to satisfy the whitelist; if any
   parser relied on the old server order, fix that.

3. **Pagination at 100 for every report**, not just bios. Fetch `start=0`; if `total > len(rows so
   far)`, fetch `start=100`, and so on. Page 0 keeps today's slug; page n ≥ 1 appends `__p{n}`
   (bios already has `__p0`). Keep ADR-035's pagination guard: cap pages (10) and fail if
   `total` isn't reached. Today: 39 FIN skaters, 8 FIN goalies, 6 FIN rookies, 29 TBL skaters,
   32 teams, so everything fits on page 0 and the paging path must be unit-tested.

4. **`franchiseId` constant.** `TBL_FRANCHISE_ID = 31`, next to the existing team constants, with
   a comment citing ADR-045. Verify against a fixture: every row's `teamAbbrevs == "TBL"`.

5. **Fixtures.** Capture all 12 real responses with the new URLs (TESTING.md rule 5, no hand
   edits) and replace the old stats REST fixtures. Add a gotcha fixture for each rejection type,
   built from real 400 bodies (one per `SEASON`, `TEAM`, `CANONICAL_ORDER`, `PAGINATION`), so the
   fetch layer's 400 path stays tested.

6. **Goldens.** Regenerate `bolts.json` / `leijonat.json` goldens from the new fixtures. Review the
   diff: values change (new data), keys and types must not. Any key-level diff is a bug.

7. **400 stays non-retryable**, but the manifest `error` must include the response body (truncated
   to 200 chars), so the next change like this shows `Unsupported request (X)` in the manifest
   itself.

8. **Deploy and backfill.** `cdk diff` should show the Lambda code asset only. After deploy, run a
   manual invoke and expect:
   - 0 errored requests
   - `bolts.json` / `leijonat.json` with today's `dataDate`
   - the series log line with `gapFilled ≥ 3` (Dec 16–18 healed from dated standings)

   History snapshots for 2026-12-16..18 aren't recoverable. Accept that and note it in TASK.md.

### Should Have (P1)

1. **URL-builder unit tests** asserting the exact reference URL above byte-for-byte, plus one
   assertion per rule (term order, quoted rookie, range season, `%20`).
2. **Error alarm description.** The alarm description is empty. Set it to name the likely first
   check ("check raw/{date}/_manifest.json for errored requests"). This is an infra-only change,
   so a separate `infra(12)` commit.

## Output / Data Contract

No output field changes. Every field keeps its current source report and JSON path. Only the
request URLs change.

- **schemaVersion change?** No.
- **S3 keys written**: unchanged.

## Fixtures and Gotchas

| Fixture | Why | Gotcha rows (ADR) |
|---|---|---|
| 12 × new stats REST responses (live capture) | replace old shapes | 035, 037, 045 |
| 4 × real 400 bodies (`SEASON`/`TEAM`/`CANONICAL_ORDER`/`PAGINATION`) | 400 path + manifest error text | 045 |
| synthetic `total: 150` page-0 response | pagination path | 035 |

New gotcha-matrix rows:

| Layer | Gotcha | Assert |
|---|---|---|
| fetch | canonical URL | builder output == reference URL byte-for-byte |
| fetch | term order | terms sorted alphabetically regardless of input order |
| fetch | paging | `total` 150 → two requests, `start=0` and `start=100`, slugs `…` and `…__p1` |
| fetch | 400 body | manifest `error` contains `Unsupported request (TEAM)` |
| builder | franchise filter | every TBL row has `teamAbbrevs == "TBL"` |

## Ownership Check

- **AWS resources created or changed**: Lambda code (plus the alarm description, P1.2).
- **S3 prefixes written**: `data/kiekkokeskus/` only.
- **Touches anything owned by the main site?** No.

## Success Criteria

- [ ] pytest green (≥ 80%), with the new rows; golden diff shows values only
- [ ] Manual invoke: 0 errored requests; live JSON `dataDate` current; series gap-filled
- [ ] Next scheduled run green; alarm returns to OK and stays quiet
- [ ] `/bolts` and `/leijonat` in Chrome show today's data (compare against the live JSON)
- [ ] ADR-045 recorded; TASK.md updated, including the lost snapshot dates
- [ ] No code file over 500 lines (`handler.py` is at ~490: the URL builder goes in the fetch
      module, not the handler)

## Out of Scope

- Moving stats REST fields to `api-web` sources. A worthwhile hedge if the NHL keeps tightening,
  but a separate spec.
- Settling ADR-035/037 traded-player semantics. `franchiseId` keeps the same open question as
  `teamAbbrevs`: re-verify at the first trade.

## Verify in PRP

- [ ] Sort columns `hits` (realtime) and `totalFaceoffs` (faceoffpercentages) are accepted for both
      the TBL and FIN filters. `hits` was observed for both; for faceoffs only the TBL filter was
      observed.
- [ ] Goalie rookies: `goalie/summary` with `isRookie="1"` and `wins`/`savePct` sort (skater
      rookies observed; goalie not).
- [ ] Whether `franchiseId=31` returns TBL-only rows for a player traded *in*. No trade yet, so
      record it as an open item on ADR-035, not a blocker.

## Open Questions

(none)

## Notes

### Draft ADR-045: Stats REST requests use NHL.com's canonical query form

**Date**: 2026-12-19 · **Status**: Accepted · supersedes the request shapes in ADR-035 and ADR-037

**Context**: on 2026-12-17 `api.nhle.com/stats/rest` began rejecting any query not shaped like
NHL.com's own requests, with `400 {"message":"Unsupported request (X)"}`. That took the collector
down for three days.

**Decision**
- Every stats REST request goes through one builder that emits NHL.com's form: params
  `isAggregate, isGame, sort, start, limit, cayenneExp` in that order; `limit` ≤ 100 with
  `start` paging; season as a `<=`/`>=` range; `gameTypeId=2` everywhere; filter terms in
  alphabetical order; `isRookie="1"`; a whitelisted `sort`; NHL.com's exact percent-encoding.
- Tampa is filtered by `franchiseId=31`, not `teamAbbrevs`.
- 400 bodies are recorded in the manifest.

**Consequences**: the NHL can tighten this again without notice. The manifest now names what was
rejected, and the builder is the single place to change. If it keeps happening, move these fields
to `api-web` endpoints (separate spec).
