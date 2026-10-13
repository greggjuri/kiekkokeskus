"""Season series + daily snapshots (ADR-042, ADR-007).

The series file lives at `data/kiekkokeskus/history/{season}/series.json` and holds one
point per calendar date from Tampa's first regular-season game to `dataDate`. The collector
reads the file on each run, fills any missing dates from dated `standings/{d}` (ADR-009),
and writes it back.

Reads use a two-step `list_objects_v2` → `get_object` dance (PRP-09 review): GetObject
doesn't carry `s3:prefix`, so a prefix-conditioned ListBucket grant doesn't make GetObject
on a missing key return 404 — it still returns 403, which is indistinguishable from a real
IAM failure. ListObjectsV2 *does* carry `s3:prefix`, so our conditioned grant allows it;
`KeyCount == 0` (or a prefix hit on a stray `.bak`) means "no series yet".

Daily snapshots are copies of this run's `bolts.json`/`leijonat.json` under
`history/{dataDate}/`. No page reads them yet; they're insurance for undated stats (ADR-007).
`history/index.json` is deferred until a page lists snapshots (ADR-042).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from kiekkokeskus import nhl
from kiekkokeskus.archive import (
    Manifest,
    PutObject,
    make_request_row,
    write_raw,
)
from kiekkokeskus.parse import series as series_parse

log = logging.getLogger(__name__)

MAX_GAP = 200
SERIES_SCHEMA_VERSION = 1
TEAM = "TBL"
CONFERENCE = "E"


class SeriesGapTooLarge(RuntimeError):
    """Raised when more than 200 dates are missing. Can only happen if the file is lost
    late in the season; the fix is a manual invoke after investigating (ADR-042)."""


# --- gap planning -----------------------------------------------------------


def plan_gap(
    *,
    stored_last_date: date | None,
    first_game_date: date,
    data_date: date,
) -> list[date]:
    """Return the ascending list of dates to fetch (empty if up to date).

    `data_date` itself is NEVER in the returned list — this run already fetched that
    payload in the main phase (`bodies["standings"]`). The gap ends at the day before.

    Raises SeriesGapTooLarge if len > MAX_GAP.
    """
    start = first_game_date if stored_last_date is None else stored_last_date + timedelta(days=1)
    if start >= data_date:
        return []
    out: list[date] = []
    d = start
    while d < data_date:
        out.append(d)
        d += timedelta(days=1)
    if len(out) > MAX_GAP:
        raise SeriesGapTooLarge(f"series gap is {len(out)} dates (> {MAX_GAP})")
    return out


# --- S3 read ----------------------------------------------------------------


def read_series(s3: Any, bucket: str, key: str) -> dict[str, Any] | None:
    """Two-step read. Returns the parsed JSON if the exact key exists, else None.

    PRP-09 review:
    1. list_objects_v2(Bucket, Prefix=key, MaxKeys=1) — carries s3:prefix, so our
       prefix-conditioned ListBucket statement allows it. Treat the file as present ONLY
       when Contents[0].Key equals the exact key — a prefix hit on `.../series.json.bak`
       or a tempfile would wrongly match otherwise.
    2. get_object(Bucket, Key) — only called when step 1 proved exact-key presence.

    AccessDenied (or any ClientError) on either call propagates. The caller re-raises as
    RuntimeError so the series phase skips and the run alarms.
    """
    resp = s3.list_objects_v2(Bucket=bucket, Prefix=key, MaxKeys=1)
    contents = resp.get("Contents") or []
    if not contents or contents[0].get("Key") != key:
        return None
    obj = s3.get_object(Bucket=bucket, Key=key)
    body = obj["Body"].read()
    return json.loads(body)


# --- first-game lookup ------------------------------------------------------


def first_game_date(club_schedule_payload: dict[str, Any]) -> date:
    """Earliest regular-season (gameType == 2) game date, parsed to a date object."""
    dates = [
        g.get("gameDate")
        for g in club_schedule_payload.get("games") or []
        if g.get("gameType") == 2 and g.get("gameDate")
    ]
    if not dates:
        raise ValueError("no regular-season games in club-schedule payload")
    return date.fromisoformat(min(dates))


# --- series build -----------------------------------------------------------


def build_series(
    *,
    stored: dict[str, Any] | None,
    gap_payloads: dict[date, dict[str, Any]],
    current_standings: dict[str, Any],
    data_date: date,
    season: str,
    now_iso: str,
) -> dict[str, Any]:
    """Compose stored (same season only) + gap-day points + today's point.

    Ascending by date, deduped by date (today replaces any stored point at that date — the
    same-day re-run idempotency rule in ADR-042).
    """
    by_date: dict[str, dict[str, Any]] = {}

    if stored is not None and stored.get("season") == season:
        for p in stored.get("points") or []:
            d = p.get("date")
            if isinstance(d, str):
                by_date[d] = p

    for gap_date, payload in gap_payloads.items():
        p = series_parse.point_for_date(
            standings_payload=payload,
            data_date=gap_date.isoformat(),
            team=TEAM,
            conference=CONFERENCE,
        )
        by_date[p["date"]] = p

    today = series_parse.point_for_date(
        standings_payload=current_standings,
        data_date=data_date.isoformat(),
        team=TEAM,
        conference=CONFERENCE,
    )
    by_date[today["date"]] = today

    points = [by_date[d] for d in sorted(by_date)]
    return {
        "schemaVersion": SERIES_SCHEMA_VERSION,
        "generatedAt": now_iso,
        "season": season,
        "team": TEAM,
        "points": points,
    }


# --- writes -----------------------------------------------------------------


def write_series(
    *,
    put: PutObject,
    prefix: str,
    season: str,
    series_obj: dict[str, Any],
) -> str:
    key = f"{prefix}history/{season}/series.json"
    body = json.dumps(series_obj, separators=(",", ":")).encode()
    put(key, body, "application/json", "public, max-age=300", None)
    return key


def write_snapshots(
    *,
    put: PutObject,
    prefix: str,
    data_date: date,
    outputs: dict[str, dict[str, Any]],
) -> list[str]:
    """Copy each built page's current JSON under history/{dataDate}/.

    No readers today (ADR-042). Written at the same Cache-Control as the current state
    (ADR-022) — they're small and future readers may want them hot.
    """
    keys: list[str] = []
    for name in sorted(outputs):
        key = f"{prefix}history/{data_date.isoformat()}/{name}.json"
        body = json.dumps(outputs[name], separators=(",", ":")).encode()
        put(key, body, "application/json", "public, max-age=300", None)
        keys.append(key)
    return keys


# --- orchestration ----------------------------------------------------------


def run_series_phase(
    *,
    s3: Any,
    put: PutObject,
    bucket: str,
    prefix: str,
    run_date: date,
    data_date: date,
    season: str,
    now_iso: str,
    bodies: dict[str, Any],
    outputs: dict[str, dict[str, Any]],
    manifest: Manifest,
    fetch_fn: Callable[..., Any] = nhl.fetch,
) -> dict[str, int]:
    """Single seam the handler calls. Read → plan → fetch gaps → build → write → snapshots.

    Appends one manifest row per gap fetch into `manifest.requests` as it happens, so the
    handler's `finally` manifest overwrite captures them even when this function raises
    (ADR-032). Returns `{gapFilled: int, points: int}` for the summary log line.
    """
    key = f"{prefix}history/{season}/series.json"

    stored = read_series(s3, bucket, key)
    if stored is not None and stored.get("season") != season:
        stored = None

    stored_last: date | None = None
    if stored is not None:
        last = (stored.get("points") or [{}])[-1].get("date")
        if isinstance(last, str):
            stored_last = date.fromisoformat(last)

    first = first_game_date(bodies["club-schedule"])
    missing = plan_gap(
        stored_last_date=stored_last,
        first_game_date=first,
        data_date=data_date,
    )

    gap_payloads: dict[date, dict[str, Any]] = {}
    for d in missing:
        payload = _fetch_gap(
            put=put,
            run_date=run_date,
            now_iso=now_iso,
            slug=f"standings__{d.isoformat()}",
            url=nhl.url_standings(d),
            manifest=manifest,
            fetch_fn=fetch_fn,
        )
        if payload is None:
            raise RuntimeError(f"gap-fill standings fetch failed for {d}")
        gap_payloads[d] = payload

    series_obj = build_series(
        stored=stored,
        gap_payloads=gap_payloads,
        current_standings=bodies["standings"],
        data_date=data_date,
        season=season,
        now_iso=now_iso,
    )
    write_series(put=put, prefix=prefix, season=season, series_obj=series_obj)
    write_snapshots(put=put, prefix=prefix, data_date=data_date, outputs=outputs)

    return {"gapFilled": len(missing), "points": len(series_obj["points"])}


def _fetch_gap(
    *,
    put: PutObject,
    run_date: date,
    now_iso: str,
    slug: str,
    url: str,
    manifest: Manifest,
    fetch_fn: Callable[..., Any],
) -> dict[str, Any] | None:
    """Fetch one gap standings payload and archive it raw. Append a manifest row either way.

    Returns the parsed JSON on success, or None on fetch / parse failure. Mirrors
    handler._fetch_and_archive — kept here instead of imported to keep the series phase a
    single self-contained module (ADR-034: handler stays small).
    """
    try:
        r = fetch_fn(url)
    except Exception as e:  # noqa: BLE001
        manifest.requests.append(
            make_request_row(
                slug=slug,
                url=url,
                final_url="",
                status=0,
                body=None,
                sha=None,
                fetched_at=now_iso,
                attempts=0,
                error=str(e),
            )
        )
        return None
    _, sha, _ = write_raw(put=put, run_date=run_date, slug=slug, body=r.body)
    manifest.requests.append(
        make_request_row(
            slug=slug,
            url=url,
            final_url=r.final_url,
            status=r.status,
            body=r.body,
            sha=sha,
            fetched_at=now_iso,
            attempts=r.attempts,
            error=None,
        )
    )
    try:
        return json.loads(r.body)
    except json.JSONDecodeError:
        return None
