# Kiekkokeskus - Architecture Decisions

Append-only. A reversed decision keeps its entry and is marked Superseded, with a link.
Numbering is global. ADR numbers match the original D-nn numbering from the planning chat
(D-14 → ADR-014).

Split by subject, so neither file passes 500 lines:
- **This file:** scope, architecture, hosting, deploy, tooling, UI (ADR-001–009, 020+)
- **[DECISIONS-DATA.md](DECISIONS-DATA.md):** NHL data definitions and payload gotchas
  (ADR-010–019). **Read it before touching any parser.**

New ADRs go in whichever file fits the subject and take the next global number.

Unless an entry says otherwise, every payload claim is from a real response fetched 2026-10-02.

---

## ADR-001: Two static pages on jurigregg.com, refreshed daily

**Date**: 2026-10-02
**Status**: Accepted

### Context
The project needs Lightning coverage and Finnish-player coverage without becoming a live-score app.

### Decision
`/bolts` (Tampa Bay Lightning) and `/leijonat` (Finns across the NHL) are standalone pages,
separate from `/sports`. Data refreshes once a day. There are no live scores and no intra-game
updates.

### Consequences
**Positive:** one scheduled job, static output, nothing to scale.
**Negative:** "last night" is up to ~9 h old when a visitor wakes up. That's acceptable.

---

## ADR-002: Republishing NHL data on a public page is a deliberate call

**Date**: 2026-10-02
**Status**: Accepted (confirmed by owner 2026-10-02)

### Context
The NHL endpoints are undocumented and publish no terms for third-party use.

### Decision
Republish anyway, under three conditions: personal site, no ads or commercial use, and a "not
affiliated with the NHL" disclaimer on both pages **and** in the repo README.

### Rationale
This is a judgment, not a permission. It's recorded so it stays visible.

### Consequences
**Negative:** if the NHL ever objects, the response is to take the pages down. No argument.

---

## ADR-003: The browser never talks to the NHL

**Date**: 2026-10-02
**Status**: Accepted

### Decision
EventBridge Scheduler → Lambda → S3 JSON → static page. Pages read only same-origin JSON.

### Rationale
- CORS on `api-web.nhle.com` is unverified, and this design makes it irrelevant.
- Rate limits stay off the visitor's path.
- An NHL schema change breaks one Lambda run, not every page load.

### Alternatives Considered
| Option | Pros | Cons | Verdict |
|--------|------|------|---------|
| Browser fetches NHL directly | No backend | CORS unknown, churn hits visitors | Rejected |
| Lambda + S3 JSON | Isolates churn, cacheable | One small backend | Selected |

---

## ADR-004: Not hosted on debian-dev

**Date**: 2026-10-02
**Status**: Accepted

### Context
debian-dev is triple-boot and goes dark whenever it's in another OS.

### Decision
The job runs in AWS. A flaky host is fine for a LAN dashboard and not fine for a public page.

---

## ADR-005: Schedule in America/New_York, not UTC

**Date**: 2026-10-02
**Status**: Accepted

### Decision
Run at 10:00 ET using EventBridge **Scheduler** with `ScheduleExpressionTimezone`, not a classic UTC
cron rule.

### Rationale
- Late West Coast games end around 01:30 ET, which leaves a wide margin.
- Classic rules drift an hour at each DST change. The season crosses DST: `easternUTCOffset` goes
  from `-04:00` to `-05:00` in the schedule payload on 2026-11-01.

---

## ADR-006: Store raw responses before parsing

**Date**: 2026-10-02
**Status**: Accepted

### Decision
Gzipped raw JSON goes to `raw/YYYY-MM-DD/` before any parsing (Tilastokeskus D-20).

### Rationale
The endpoints are community-reverse-engineered and change without notice. With raw stored, a
parse bug costs a re-parse, not a lost day.

---

## ADR-007: History is dated JSON in S3, not a database

**Date**: 2026-10-02
**Status**: Accepted

### Decision
Each run writes `history/YYYY-MM-DD/{bolts,leijonat}.json`. Trend charts read N small files.

### Consequences
**Positive:** no database, no cost, and everything is inspectable with `aws s3 cp`.
**Negative:** a chart covering a full season reads about 200 files. Revisit only if that hurts.
ADR-009 reduces how much depends on snapshots.

---

## ADR-008: Use dated endpoints, not `/now`

**Date**: 2026-10-02
**Status**: Accepted. **Partially superseded by ADR-033** on the season **source** only
(payload field `currentSeason` isn't present in `schedule/{date}` — use `games[].season` /
`standings[0].seasonId` instead). The method (resolve from payload, dated URLs, never `/now`) still holds.

### Context
`/now` URLs are 307 redirects:

| Requested | Resolves to |
|---|---|
| `standings/now` | `standings/2026-10-02` |
| `club-stats/TBL/now` | `club-stats/TBL/20262027/2` |
| `club-schedule-season/TBL/now` | `club-schedule-season/TBL/20262027` |

### Decision
Resolve the season once from a dated payload, then request explicit URLs so every raw archive
records exactly what was asked for. Season is **never computed**. (Field: see ADR-033.)

---

## ADR-009: Standings history is backfillable by date

**Date**: 2026-10-02
**Status**: Accepted (re-verified from raw 2026-10-03)

### Context
`standings/{YYYY-MM-DD}` exists. The question was whether a past date returns standings as of that
date.

### Decision
Yes. `standings/2026-04-01` returns season `20252026` with TBL at 74 GP and 98 pts (46-22-6), which
is as of that date, not the final state. `standings/2026-10-01` has TBL at 1 GP, so a date includes
that date's games.

### Re-verified 2026-10-03 (raw diff)
Captured fixtures `standings-{2026-04-01,2026-10-01,2026-10-02}__2026-10-03.json.gz` match the
summarizing fetch: 2026-04-01 → `20252026`, TBL 74 GP, 98 pts (46-22-6); 2026-10-01/02 →
`20262027`, TBL 1 GP. Caveat removed.

### Consequences
**Positive:** rank and points-pace history, including the cut line, can be rebuilt for any date or
past season, and a missed run is a re-fetch. ADR-007 snapshots remain for data with no dated
endpoint (player and club stats).

---

## ADR-020: Pages and data live in the existing site bucket

**Date**: 2026-10-02
**Status**: Accepted

### Context
jurigregg.com is S3 bucket `jurigregg-static-site` (us-east-1, REST endpoint, `server: AmazonS3`)
behind CloudFront `E1ZSW9COVAPN92`, with DNS in Route 53. Account `490004610151`.

### Decision
Write into that bucket and create no new bucket, distribution, or DNS record.

| Prefix | Owner | Contents |
|---|---|---|
| `bolts/`, `leijonat/` | deploy | pages |
| `kiekkokeskus/` | deploy | shared JS, CSS, i18n |
| `data/kiekkokeskus/{bolts,leijonat}.json` | Lambda | current state |
| `data/kiekkokeskus/history/YYYY-MM-DD/` | Lambda | ADR-007 snapshots |
| `data/kiekkokeskus/raw/YYYY-MM-DD/` | Lambda | ADR-006 archive |

The Lambda role gets `s3:PutObject` on `data/kiekkokeskus/*` only.

### Consequences
**Positive:** zero new hosting, same origin, existing TLS.
**Negative:** `raw/` is publicly readable through CloudFront. That's harmless, since it is the
NHL's own public data. If that ever matters, move it to a non-served bucket.

---

## ADR-021: Clean URLs come from the existing `add-index-html` function

**Date**: 2026-10-02
**Status**: Accepted

### Context
The site's viewer-request CloudFront Function appends `index.html` to URIs ending in `/`, and
`/index.html` to URIs with no `.`.

### Decision
`/bolts` and `/bolts/` both resolve to `bolts/index.html`. JSON paths contain a `.` and pass through
untouched. Never modify the function, because it serves the whole site.

---

## ADR-022: Current-state JSON sets its own Cache-Control

**Date**: 2026-10-02
**Status**: Accepted

### Context
Site objects carry no `Cache-Control`, so CloudFront applies the cache policy default (24 h if
`CachingOptimized`).

### Decision
The Lambda writes `{bolts,leijonat}.json` and `history/index.json` with
`Cache-Control: public, max-age=300`. History and raw objects are write-once and cached long.

### Alternatives Considered
| Option | Pros | Cons | Verdict |
|--------|------|------|---------|
| Invalidate after each run | Works with any TTL | Extra API call, extra IAM | Rejected |
| Per-object Cache-Control | No extra calls | None | Selected |

### Verified 2026-10-03
Distribution `E1ZSW9COVAPN92` uses the **legacy TTL config** (no `CachePolicyId`): `MinTTL=0`,
`DefaultTTL=3600`, `MaxTTL=86400`. Origin `max-age=300` wins; live `_health.json` through
CloudFront advertises `cache-control: public, max-age=300`.

---

## ADR-023: Expire noncurrent versions on the data prefix

**Date**: 2026-10-02
**Status**: Accepted

### Context
Bucket versioning is on (`x-amz-version-id` present). Daily overwrites would pile up versions
forever.

### Decision
A lifecycle rule on `data/kiekkokeskus/` expires noncurrent versions after 7 days. It is applied
per ADR-027.

---

## ADR-024: Deploys are prefix-scoped, and nothing runs `--delete` at bucket root

**Date**: 2026-10-02
**Status**: Accepted

### Decision
Pages live in this repo and deploy independently, e.g.
`aws s3 sync site/bolts/ s3://jurigregg-static-site/bolts/ --profile default`.

### Rationale
A root-level `s3 sync --delete` from the main site's repo would wipe `bolts/`, `leijonat/`,
`kiekkokeskus/`, and all Lambda data. The same rule therefore goes into the main site repo's
CLAUDE.md.

---

## ADR-025: AWS profile is `default`, always stated explicitly

**Date**: 2026-10-02
**Status**: Accepted

### Decision
The MacBook's only profile is `default` (IAM user `juri-dev`), which is the intended dev identity.
Every script and IaC config still names it (`--profile default` / `AWS_PROFILE=default`), so
nothing relies on ambient credentials and it stays greppable.

---

## ADR-026: IaC is CDK v2 in TypeScript, matching Pulsar

**Date**: 2026-10-02
**Status**: Accepted

### Context
Pulsar is the only personal project confirmed to use IaC. It uses CDK v2 TS in `infra/` with its
own package.json, one stack, and a deploy script. Metronome and ghost are probably console-built.

### Decision
Use the same shape: a single `KiekkokeskusStack` holding the collector Lambda (Python 3.13, arm64),
its role, the `kiekkokeskus-daily` schedule (`ScheduleExpressionTimezone: America/New_York`), log
retention, and an error alarm. The account is already CDK-bootstrapped in us-east-1. The collector
stays Python, and TypeScript exists only in `infra/`.

The site bucket and distribution are **imported** (`Bucket.fromBucketName`) and never owned, so
`cdk destroy` can't touch the site.

### Alternatives Considered
| Option | Pros | Cons | Verdict |
|--------|------|------|---------|
| CDK TS | Matches Pulsar, known workflow | Two languages in repo | Selected |
| CDK Python | One language | Diverges from Pulsar | Rejected |
| SAM | Small, native ScheduleV2 | New tool for this account | Rejected |

---

## ADR-027: The ADR-023 lifecycle rule is applied by a merging script, not by CDK

**Date**: 2026-10-02
**Status**: Accepted

### Context
CDK can't manage an imported bucket's lifecycle, and `PutBucketLifecycleConfiguration` **replaces
the whole rule set**. A naive put silently deletes any existing site rules.

### Decision
`scripts/apply_lifecycle.py` reads the current configuration, upserts our rule by ID, and puts the
merged result back. It is idempotent and safe to re-run.

---

## ADR-028: EN/FI toggle on both pages

**Date**: 2026-10-02
**Status**: Accepted (supersedes ADR-019)

### Decision
Each page has an EN | FI toggle at the top, built as one shared module.
- **Names:** FI renders `name.fi ?? name.default`. EN renders `name.default`.
- **UI strings:** come from a per-language dictionary. Nothing is hardcoded in markup.
- **Numbers and dates:** use `Intl` with `en-US` / `fi-FI`. Hockey conventions (`.915` vs
  `91,5 %`) are settled in the page specs.
- **Choosing a language:** `?lang=fi|en` wins, then the stored choice (`localStorage`), then
  `navigator.language` (`fi*` gives FI), then EN.
- `<html lang>` updates on toggle.

### Consequences
**Positive:** shareable links in either language. Kucherov stays Kucherov in English.
**Negative:** every UI string needs two translations, which is accepted.

---

## ADR-029: Init specs and PRPs are numbered `init-nn-*` / `prp-nn-*`

**Date**: 2026-10-02
**Status**: Accepted

### Decision
- Specs are `initials/init-nn-{slug}.md`, with a two-digit running number starting at `01`.
- Each PRP takes its spec's number and slug: `init-04-bolts-json.md` → `prps/prp-04-bolts-json.md`.
- Numbers are never reused or renumbered. A spec that is dropped keeps its number (mark it in TASK.md),
  and a spec added later takes the next free number, whatever phase it belongs to.
- Templates are exempt: `initials/template/init-template.md` and `prps/template/prp-template.md`.

### Rationale
- `ls` gives build order for free.
- Init and PRP pair up at a glance, and commits and TASK.md can say "04" unambiguously.

### Consequences
**Negative:** number order stops matching phase order once specs get inserted later. Accepted;
PLANNING.md phases are the source of truth for grouping.

---

## ADR-030: Player tables are sortable and filterable in the browser

**Date**: 2026-10-02
**Status**: Accepted

### Decision
- Both pages show player tables that the visitor can **filter by position** and **sort by any
  column**.
- Sorting and filtering are client-side over the full rows in the JSON, with no extra requests.
- **Builders emit full player rows, not pre-cut "leader" lists.** Every rostered skater and goalie
  with this season's stats goes in. Top-N views are a page concern.
- Each row carries `positionCode` (`C`/`L`/`R`/`D`/`G`). The filter groups are All / F (C+L+R) /
  D. Goalies are a separate table with their own columns.
- **Both pages use the same column set.** `/leijonat` adds a team column, which `/bolts` hides.
  - Skaters: GP, G, A, P, +/-, PIM, TOI/GP, PPG, PPP, SHG, GWG, SOG, S%, FO% (blank for non-faceoff
    takers), hits, blocks.
  - Goalies: GP, GS, W, L, OTL, SV%, GAA, SO, TOI.
  - Which endpoint supplies each field is settled in init-04/05. Hits and blocks are expected from
    the stats REST `realtime` reports and are **unverified**. If a field can't be sourced, it is
    dropped here explicitly, not silently.
- Sort and filter state lives in the URL (`?pos=D&sort=toi&dir=desc`), alongside `?lang=`, so a
  view can be shared.

### Rationale
The data is small: about 30 TBL skaters, and roughly 60 Finns before goalies. Shipping full rows
costs a few KB and leaves every view question to the page.

### Consequences
**Positive:** new views and columns need no collector change, provided the field is already in the
row.
**Negative:** the builder specs must list every column the pages might sort on, because missing
fields need a collector change and a `schemaVersion` bump.

---

## ADR-031: Python tooling is hatchling + ruff + pytest, pinned to 3.13

**Date**: 2026-10-02
**Status**: Accepted

### Decision
- **Build**: hatchling, `src/` layout, editable installs.
- **Lint + format**: ruff, one tool for both. Rules `E`, `F`, `W`, `I`, `UP`, `B`, `SIM`;
  `line-length = 100`; `target-version = "py313"`. `extend-exclude = ["*.md"]` so ruff 0.16's
  default behavior of reformatting Python inside markdown doesn't rewrite the illustrative
  snippets in CLAUDE.md and `prps/template/prp-template.md`.
- **Tests**: pytest + pytest-cov, with `fail_under = 80` on `src/kiekkokeskus/`.
- **Pin**: `.python-version` holds `3.13`, matching the Lambda runtime.
- **CI**: GitHub Actions runs `ruff check`, `ruff format --check`, and `pytest`. Workflow top
  declares `permissions: contents: read`; it never holds AWS credentials.

### Alternatives Considered
| Option | Pros | Cons | Verdict |
|---|---|---|---|
| setuptools | ubiquitous | heavier config for no gain in a tiny stdlib package | Rejected |
| black + flake8 + isort | mature, familiar | three tools where ruff does the job | Rejected |

### References
initials/init-01-repo-scaffold.md, prps/prp-01-repo-scaffold.md

---

## ADR-032: Operational baseline — health file, alarms, no async retries, deploy gate

**Date**: 2026-10-03
**Status**: Accepted

### Decision
- **`_health.json` is ops-only** (ADR-002 posture). Carries `schemaVersion`, `generatedAt`,
  `status`, `version`, `trigger`, `dataDate`, `rawCount`. Not read by pages; written on success
  only.
- **Alarms** (CW → SNS `kiekkokeskus-alerts` → greggjuri@gmail.com):
  `kiekkokeskus-collector-errors` (`Errors Sum ≥ 1` / 5 min, missing = not-breaching) +
  `kiekkokeskus-collector-missed` (`Invocations Sum < 1` / 24 h, missing = breaching — catches a
  schedule that stops firing silently).
- **Lambda async retries = 0** (`CfnEventInvokeConfig MaximumRetryAttempts: 0`). The collector
  owns HTTP retries; Lambda's default would triple failing runs and alarm emails.
- **Scheduler Target `Input='{"source":"scheduled"}'`.** Handler reads
  `event.get("source") == "scheduled"` → `trigger="schedule"`. Live-captured in
  `tests/fixtures/scheduler-event__2026-10-04.json`: AWS passes Input verbatim, no envelope.
- **Deploy gate**: `scripts/deploy.py` runs `cdk diff` and exits by default; `--approved` runs
  `cdk deploy --require-approval never`. Gate lives in the human workflow, not CDK's TTY prompt
  (which doesn't survive subprocess invocation).

### Verified live (2026-10-04)
Forced-error invoke raised `RuntimeError`; errors alarm OK → ALARM within 2 min; SNS email
delivered; alarm returned to OK after one period.

### References
initials/init-02-infra.md, prps/prp-02-infra.md

---

## ADR-034: 500-line limit applies to code only, not docs

**Date**: 2026-10-09
**Status**: Accepted

### Decision
The 500-line-per-file limit applies to **code**: `src/`, `scripts/`, `infra/`, `site/`, `tests/`
(and any future code directory). Docs (`*.md` anywhere) are **exempt**. Docs still split by
subject when it helps a reader — the DECISIONS / DECISIONS-DATA split stays, and future splits
should follow that rule rather than a line count.

### Rationale
Earlier PRPs trimmed well-structured ADRs down just to stay under 500 lines, which weakened the
record. The limit was always about keeping code modules reviewable; docs trade length for
completeness. The split-by-subject rule already handles docs that genuinely grow unwieldy.

### References
PROJECT-INSTRUCTIONS.md, CLAUDE.md Rule 4, .claude/commands/{generate,execute}-prp.md,
prps/template/prp-template.md

---

## ADR-038: Stat display conventions (EN/FI)

**Date**: 2026-10-11
**Status**: Accepted (settles the TASK.md "FI save % format" Open Question)

### Decision
- FI follows liiga.fi, EN follows NHL.com. Evidence: liiga.fi player and goalie tables and its
  glossary (`/fi/tilastot/sanasto`), read 2026-10-11. Liiga shows `T%` as `95,68`, `KA` as
  `1,06`, `L%` as `14,3`, and time on ice as `18.18`.
- Save % and point %: EN `.915`, FI `91,57` (a percentage with two decimals and no sign).
  Neither of the earlier candidates (`,915` or `91,5 %`) is what Finnish readers see on Liiga.
- Shooting %, faceoff %, PP%, PK% in tables: one decimal, no `%` in the cell, in both
  languages. The `%` appears only in headers and in standalone tiles (`14,3 %` with NBSP
  U+00A0 in FI).
- TOI: EN `MM:SS`, FI `MM.SS`.
- Minus is **U+2212 MINUS SIGN** in both languages. Intl's `fi-FI` emits U+2212 naturally;
  `en-US` emits U+002D hyphen-minus, so the formatter normalizes EN. Null is `–` (U+2013).
- FI abbreviations: from the Liiga glossary (`O`, `PO`, `M`, `S`, `P`, `R`, `L`, `L%`, `YV`,
  `YVP`, `AV`, `VM`, `A%`, `V`, `H`, `T%`, `KA`, `NP`, `Aika`, `PP`, positions `KH`/`VL`/`OL`/
  `P`/`MV`). Ours, because Liiga has no equivalent: `Aika/O`, `TAK`, `BL`, `AK`, `JH`.
- Watch-outs from the glossary: `T` is **ties** in Liiga, not losses (losses are `H`); `PO` is
  games actually played by a goalie, which matches the NHL's goalie GP, while `O` counts
  lineup appearances.
- URL sort values are JSON field names (`sort=toiPerGame`, `gsort=svPct`), not display
  abbreviations. ADR-030's `sort=toi` example reads as `toiPerGame` for skaters.

### Verified live 2026-10-11
Harness + Node Intl: `signed(-1, 'en')` → `−1` (U+2212), `signed(-1, 'fi')` → `−1` (U+2212);
`rate3(0.9157, 'en')` → `.916`, `rate3(0.9157, 'fi')` → `91,57`; `pct1(0.143, {en,fi})` → `14.3`
/ `14,3`; `toi(10552, {en,fi})` → `175:52` / `175.52`; `date('2026-10-02', en)` under
`TZ=America/Los_Angeles` → `Oct 2, 2026` (UTC-noon parse holds west of UTC); `gameTime('2026-10-10T23:30:00Z', 'fi')`
under `TZ=Europe/Helsinki` → `su 11.10. klo 02.30` (day rolls over for Finnish viewer — the
whole reason `gameTime` uses the viewer's timezone).

### Consequences
**Positive:** each language matches the format its readers already know; sorting uses raw
values so precision choice doesn't affect order.
**Negative:** FI and EN show different precision for save % (`91,57` vs `.915`). Accepted.

### References
initials/init-06-shared-ui.md, prps/prp-06-shared-ui.md, site/kiekkokeskus/format.js,
site/kiekkokeskus/columns.js

---

## ADR-039: Shared page assets deploy with their own Cache-Control

**Date**: 2026-10-11
**Status**: Accepted

### Context
Site objects without `Cache-Control` get the distribution's **legacy** `DefaultTTL=3600`
(ADR-022 verified note). A JS fix would take up to an hour to reach visitors, and module files
can go out of sync with each other during that window (one new, one old) because they are
loaded independently.

### Decision
`scripts/deploy.py:page_sync()` syncs `site/kiekkokeskus/` to `s3://jurigregg-static-site/kiekkokeskus/`
with `--cache-control "public, max-age=300"` and a prefix-scoped `--delete`. Three excludes keep
tests, the dev harness, and any `package.json` marker out of the deploy: `*.test.js`, `_dev/*`,
`package.json`. Page HTML (init-07/08) uses the same header. **No cache-busting query strings
and no invalidations.**

The call reuses `_subprocess_env()` so `AWS_PROFILE=default` (ADR-025) and the Node 22 PATH
prefix are set the same way `cdk_diff` / `cdk_deploy` do — one place to change if any of those
move.

### Verified live 2026-10-11
First deploy: 10 objects uploaded to `kiekkokeskus/`, 0 deletes, 35.9 KiB total; `curl -sI`
confirmed `cache-control: public, max-age=300` and the right `content-type` for both `kk.css`
(`text/css`) and `i18n.js` (`text/javascript`) through CloudFront. AWS CLI v2's native mime map
delivered both correctly — no `--content-type` second-pass was needed (spec Verify item 2
resolved).

### Consequences
**Positive:** a deploy is fully visible within about 5 minutes. One place sets the header.
**Negative:** a visitor inside that 5-minute window might get a mixed set of old and new
modules. Accepted for a personal site; revisit only if a deploy ever breaks a page for that
window.

### References
initials/init-06-shared-ui.md, prps/prp-06-shared-ui.md, scripts/deploy.py,
tests/test_deploy_shared.py, ADR-022, ADR-024

---

## ADR-040: Page hero art

**Date**: 2026-10-11
**Status**: Accepted

### Decision
- Each page has one decorative hero drawn by Juri: `/bolts` is the storm-over-Tampa skyline
  with the monogram, `/leijonat` (init-08) will be the lion in the "SUOMI" ring.
- **All-blue treatment**: the pencil sketch is converted offline to pale lines on `--kk-bg`
  navy and saved as a flattened WebP (no alpha) at 900 px wide. That's about 40–55 KB,
  against 100–140 KB with an alpha channel.
- The skyline needed an extra pass. Inverting the tones makes the white lightning dark, so
  the bolts were traced separately and laid back on top as the brightest strokes with a
  slight glow.
- Original photos are kept in `art/` (not deployed; it sits outside `site/`), so the
  conversion can be redone.
- Rejected: a navy-to-paper gradient showing the original drawing in its own colours (too
  harsh against the dark page); the earlier wordmark sketches ("Tampa Bay Lightning
  Hockey", "Leijonat Suomi Hockey"), which read as official team branding next to an
  ADR-002 disclaimer.

### Rendering rules
- Rendered via `chrome.renderHeader`'s new optional `hero: { src, width, height, alt }`
  param. Decorative, so `alt=""`. `width` + `height` set to avoid layout shift.
  `decoding="async"`. **Not** lazy-loaded (above the fold).
- Desktop: sits in a dedicated grid column between the title block and the EN|FI toggle,
  height-capped at 140 px.
- Below 600 px: switches to a background layer behind the title (`position: absolute; inset:
  0; opacity: 0.25`), centered via `object-fit: contain`. The title stays fully legible.
- The image is pre-flattened onto `--kk-bg`, so **it must sit on the page background,
  never on a `.kk-card` surface**.

### Verified live 2026-10-11
`https://jurigregg.com/bolts/hero.webp` serves 200, `content-type: image/webp`,
`cache-control: public, max-age=300`. Visually confirmed on Chrome desktop (hero right of
title) and 500 px wide (hero behind title at 25% opacity). No layout shift observed.

### Consequences
- The heroes only work on the page background colour, never on a card surface.
- A redraw means re-running the conversion. It's a manual step, not part of the build.
- `art/` is committed to git so the source stays with the project, but excluded from every
  deploy because it sits outside `site/`.

### References
initials/init-07-bolts-page.md, prps/prp-07-bolts-page.md,
site/kiekkokeskus/chrome.js, site/kiekkokeskus/kk.css,
site/bolts/hero.webp, art/bolts-hero-source.jpg

---

## ADR-042: Season series in S3, gap-filled by the collector

**Date**: 2026-10-12 · **Status**: Accepted · extends ADR-007, uses ADR-009

### Decision
- Trend data lives in one file per season, `data/kiekkokeskus/history/{season}/series.json`,
  not in N daily snapshots read by the browser. One fetch for the chart instead of ~200
  (ADR-007's noted downside).
- The collector reads the file, fills any missing dates from `standings/{date}` (ADR-009),
  and writes it back. First run builds the season so far; missed runs heal on the next run.
  A gap larger than 200 dates fails the run (`SeriesGapTooLarge`).
- **Cut line is the Eastern Conference `wildcardSequence == 2` row**, which is different
  from ADR-036's `playoffLine` reference (which switches between wildcardSequence 2 and 3
  depending on whether Tampa is in). A chart needs one stable line.
- Daily snapshots of `bolts.json` and `leijonat.json` are still written under
  `history/{dataDate}/` (ADR-007 insurance for undated stats). `history/index.json` is
  deferred until a page lists snapshots.

### Reading the file: two-step list + get, exact-key match

The collector role gains `s3:GetObject` on `data/kiekkokeskus/history/*` **and**
`s3:ListBucket` with a `StringLike s3:prefix = data/kiekkokeskus/history/*` condition.

**Existence is checked via `list_objects_v2(Bucket, Prefix=key, MaxKeys=1)`, then
`get_object(Bucket, Key=key)`.** The file counts as present ONLY when `Contents[0].Key`
equals the series key exactly — a prefix hit on `series.json.bak` or any other object whose
key starts with the series key is treated as absent so a stray backup is never merged into
"stored series".

`AccessDenied` on either call fails the run. There is **no** "missing key is a clean 404"
posture: a `GetObject` request carries no `s3:prefix`, so a prefix-conditioned `ListBucket`
grant does NOT make `GetObject` on a missing key return 404 — it still returns 403,
indistinguishable from a real IAM failure. The `ListObjectsV2` call does carry `s3:prefix`,
so the conditioned grant allows it; that is what the existence check uses.

### Rationale (PRP-09 review)
The init draft described the old "missing key is a clean 404" mechanism. The PRP review
caught that `GetObject` + a prefix-conditioned `ListBucket` cannot distinguish "no file
yet" from "role lost GetObject permission" — both return 403 — so a one-step `GetObject`
posture would silently rebuild the full season every day under IAM drift. The two-step
read with an exact-key assertion fixes this and is also robust against stray prefix hits.

### Consequences
**Positive:** the browser makes two requests on `/bolts` (one lazy — ADR-030 fetch-once
contract preserved). The collector now reads from S3, a first for this project, scoped to
`history/`. Season rollover is painless because each season has its own file; last-season
overlay is just a second fetch later.
**Negative:** the collector role has three write/read statements now instead of one. The
scope is still narrow (`data/kiekkokeskus/history/*`), and infra tests pin all three.

### References
initials/init-09-history.md, prps/prp-09-history.md,
src/kiekkokeskus/history.py, src/kiekkokeskus/parse/series.py,
src/kiekkokeskus/handler.py, infra/lib/kiekkokeskus-stack.ts,
ADR-007, ADR-009, ADR-036

---

## ADR-043: Charts are hand-rolled SVG, no library

**Date**: 2026-10-12 · **Status**: Accepted · settles the PLANNING/TASK open question

### Decision
Charts are drawn as inline SVG from a small shared module (`site/kiekkokeskus/chart.js`)
with a pure `paceGeometry(points, options)` function tested in Node and a thin
`renderPaceChart(root, {geometry, lang, strings})` writing the SVG. No chart library.

### Rationale
The only planned chart is two step lines over dates. A library would be the first
third-party script in `site/`, add 40–200 KB against a 150 KB page budget, and need
vendoring and updates. The hand-rolled version is about 300 lines and matches the page's
own tokens (`--kk-text`, `--kk-muted`, `--kk-line-soft`).

### Revisit
If a future chart needs zoom, brushing, or many series.

### References
initials/init-09-history.md, prps/prp-09-history.md,
site/kiekkokeskus/chart.js, site/bolts/view.js (paceView),
site/bolts/main.js (renderPaceSection)

---

## Template for New Decisions

```markdown
## ADR-XXX: Title
**Date**: YYYY-MM-DD · **Status**: Proposed/Accepted/Deprecated/Superseded
### Context / Decision / Rationale / Alternatives (optional) / Consequences / References
```

Status values: **Proposed**, **Accepted**, **Deprecated**, **Superseded** (link the replacement).
Numbers never reused. Create an ADR when choosing between valid approaches, making a hard-to-reverse
call, setting a pattern, or learning a payload fact that later code must respect.

## Key Principles

1. **Real payloads first.** Every data rule here came from a fetched response, never from docs.
2. **Raw before parse.** Undocumented endpoints change, and the archive makes that survivable.
3. **The browser never calls the NHL.** Same-origin JSON only.
4. **Never touch what we don't own.** Import the site bucket and distribution, write only under our
   prefixes, and never `--delete` at root.
5. **Formatting happens once, in the page.** Data stays raw units: fractions, seconds, localized
   name objects.
