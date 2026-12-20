"""ADR-011: paginate bios until `total`. Uses real p0 fixture with a fake opener + small limit.

ADR-044 (2026-12): bios URLs now come from url_stats_rest, same canonical builder as every
other stats REST report. Limit cap is 100; the tests here use smaller limits to exercise
multi-page paths against the 26-row fixture.
"""

from __future__ import annotations

import gzip
import json
import pathlib
from typing import Any
from urllib.parse import parse_qs, urlparse

from kiekkokeskus.nhl import SORT_GOALIE_BIOS, SORT_SKATER_BIOS, fetch, url_stats_rest

FX = pathlib.Path(__file__).parent / "fixtures"


def _all_rows() -> list[dict]:
    payload = json.loads(
        gzip.decompress((FX / "skater-bios-FIN__20262027__p0__2026-10-03.json.gz").read_bytes())
    )
    return payload["data"]


class PagedBiosOpener:
    """Serves `limit`/`start` slices of a fixed row list, with the real `total` field."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.calls: list[tuple[int, int]] = []  # (start, limit) per request

    def __call__(self, req: Any, timeout: float) -> Any:  # noqa: ARG002
        qs = parse_qs(urlparse(req.full_url).query)
        start = int(qs.get("start", ["0"])[0])
        limit = int(qs.get("limit", ["1000"])[0])
        self.calls.append((start, limit))
        slice_ = self.rows[start : start + limit]
        body = json.dumps({"data": slice_, "total": len(self.rows)}).encode()

        class R:
            def __init__(self, body: bytes) -> None:
                self._body = body
                self.status = 200
                self.url = req.full_url
                self.headers = {"content-type": "application/json"}

            def read(self) -> bytes:
                return self._body

        return R(body)


def _url(path: str, sort, season: str, *, start: int, limit: int) -> str:
    return url_stats_rest(
        path=path,
        sort=sort,
        terms={"gameTypeId": 2, "nationalityCode": "FIN"},
        season=season,
        start=start,
        limit=limit,
    )


def _paginate(path: str, sort, season: str, *, limit: int, opener) -> list[dict]:
    """Minimal paginator — the real one lives in handler.py but exercises the same contract."""
    rows: list[dict] = []
    start = 0
    while True:
        url = _url(path, sort, season, start=start, limit=limit)
        r = fetch(url, opener=opener, sleep=lambda _s: None)
        payload = json.loads(r.body)
        rows.extend(payload["data"])
        total = payload["total"]
        if start + len(payload["data"]) >= total or not payload["data"]:
            return rows
        start += len(payload["data"])


def test_pagination_in_three_pages_with_limit_10() -> None:
    rows = _all_rows()
    assert len(rows) == 26  # sanity: today's FIN skater count from the Oct-10 fixture
    opener = PagedBiosOpener(rows)

    collected = _paginate("skater/bios", SORT_SKATER_BIOS, "20262027", limit=10, opener=opener)
    assert len(collected) == 26
    # Three pages: (0,10), (10,10), (20,10) → returns 10, 10, 6
    assert opener.calls == [(0, 10), (10, 10), (20, 10)]
    # No duplicates
    ids = [r["playerId"] for r in collected]
    assert len(ids) == len(set(ids))


def test_pagination_single_page_when_limit_at_cap() -> None:
    """ADR-044: stats REST limit cap is 100. 26 rows fit on one page."""
    rows = _all_rows()
    opener = PagedBiosOpener(rows)
    collected = _paginate("skater/bios", SORT_SKATER_BIOS, "20262027", limit=100, opener=opener)
    assert len(collected) == 26
    assert opener.calls == [(0, 100)]


def test_pagination_stops_on_empty_data() -> None:
    """Guard against infinite loop when the server returns empty data unexpectedly."""

    class EmptyOpener:
        def __call__(self, req: Any, timeout: float) -> Any:  # noqa: ARG002
            class R:
                status = 200
                url = req.full_url
                headers = {"content-type": "application/json"}

                def read(self) -> bytes:
                    return json.dumps({"data": [], "total": 100}).encode()

            return R()

    collected = _paginate(
        "skater/bios", SORT_SKATER_BIOS, "20262027", limit=10, opener=EmptyOpener()
    )
    assert collected == []


def test_goalie_bios_canonical_url() -> None:
    """Goalie bios uses SORT_GOALIE_BIOS (goalieFullName instead of skaterFullName)."""
    u = _url("goalie/bios", SORT_GOALIE_BIOS, "20262027", start=0, limit=10)
    assert "/goalie/bios?" in u
    assert "goalieFullName" in u
    assert "skaterFullName" not in u
