"""Fetch orchestration helpers shared across the handler.

- `_fetch_and_archive`: single-request fetch + raw-archive + manifest-row append.
- `_paginate_stats_rest`: multi-page stats REST fetch with dedupe (ADR-044).
- `StatsRestPageOverlap`: raised on a cross-page dedupe collision.

Kept out of handler.py so the handler stays under the 500-line limit (ADR-034).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from kiekkokeskus import nhl
from kiekkokeskus.archive import PutObject, iso_z, make_request_row, write_raw

# ADR-044: stats REST paginates at 100 rows per page. Rows can shift between page fetches
# when live data changes (a game finishing mid-run re-ranks by points), so we dedupe on the
# per-report primary key and fail loudly on a cross-page collision — same posture as
# BiosDuplicateError (ADR-011).
STATS_REST_MAX_PAGES = 10


class StatsRestPageOverlap(Exception):
    """Raised when a row appears on more than one page (cross-page dedupe collision)."""


_DEDUPE_KEY_BY_PATH: dict[str, str] = {
    "team/summary": "teamId",
    # Everything else keys on playerId.
}


def _dedupe_key_for(path: str) -> str:
    return _DEDUPE_KEY_BY_PATH.get(path, "playerId")


def _fetch_and_archive(
    *,
    put: PutObject,
    now: Callable[[], datetime],
    run_date,
    slug: str,
    url: str,
    requests: list,
    fetch_fn=nhl.fetch,
) -> dict[str, Any] | None:
    """Returns the parsed JSON payload, or None on fetch failure. Appends a manifest row."""
    try:
        r = fetch_fn(url)
    except Exception as e:  # noqa: BLE001
        requests.append(
            make_request_row(
                slug=slug,
                url=url,
                final_url="",
                status=0,
                body=None,
                sha=None,
                fetched_at=iso_z(now()),
                attempts=0,
                error=str(e),
            )
        )
        return None
    _, sha, _ = write_raw(put=put, run_date=run_date, slug=slug, body=r.body)
    requests.append(
        make_request_row(
            slug=slug,
            url=url,
            final_url=r.final_url,
            status=r.status,
            body=r.body,
            sha=sha,
            fetched_at=iso_z(now()),
            attempts=r.attempts,
            error=None,
        )
    )
    try:
        return json.loads(r.body)
    except json.JSONDecodeError:
        return None


def paginate_stats_rest(
    *,
    put: PutObject,
    now: Callable[[], datetime],
    run_date,
    slug_base: str,
    path: str,
    sort: list[tuple[str, str]],
    terms: dict[str, int | str],
    season: str,
    requests: list,
    fetch_fn=nhl.fetch,
) -> dict[str, Any] | None:
    """Fetch 100-row pages until total reached, max STATS_REST_MAX_PAGES (ADR-044).

    Returns a single merged payload: {"data": [...all rows...], "total": T}. Dedupes on
    the per-report key (playerId / teamId); records the overlap in the last manifest row
    and returns None if a duplicate appears across pages. Returns None on any page fetch
    failure (the row's error field already carries the fetch error text).
    """
    key = _dedupe_key_for(path)
    merged_data: list[dict[str, Any]] = []
    seen: set[Any] = set()
    total: int = 0

    for page in range(STATS_REST_MAX_PAGES):
        slug = f"{slug_base}__{season}" if page == 0 else f"{slug_base}__{season}__p{page}"
        url = nhl.url_stats_rest(
            path=path, sort=sort, terms=terms, season=season, start=page * 100, limit=100
        )
        payload = _fetch_and_archive(
            put=put,
            now=now,
            run_date=run_date,
            slug=slug,
            url=url,
            requests=requests,
            fetch_fn=fetch_fn,
        )
        if payload is None:
            return None

        page_rows = payload.get("data") or []
        total = payload.get("total", 0) or 0

        for row in page_rows:
            k = row.get(key)
            if k is None:
                merged_data.append(row)
                continue
            if k in seen:
                requests[-1].error = (
                    f"StatsRestPageOverlap: {slug}: {key}={k} appeared on >1 page "
                    "(rows shifted between page fetches)"
                )
                return None
            seen.add(k)
            merged_data.append(row)

        if len(merged_data) >= total or not page_rows:
            break
    else:
        requests[-1].error = (
            f"StatsRestTruncated: {slug_base}__{season}: {len(merged_data)} rows after "
            f"{STATS_REST_MAX_PAGES} pages but total={total}; raise limit or paginate"
        )
        return None

    return {"data": merged_data, "total": total}
