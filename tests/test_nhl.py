from __future__ import annotations

import gzip
import io
import urllib.error
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

from kiekkokeskus import nhl
from kiekkokeskus.nhl import (
    FetchError,
    fetch,
    url_boxscore,
    url_club_schedule_season,
    url_club_stats,
    url_schedule,
    url_standings,
)

# NOTE: the 10 old stats REST URL builders were superseded by url_stats_rest (ADR-044).
# Their tests moved to tests/test_nhl_stats_rest.py.


class FakeResp:
    def __init__(
        self,
        status: int = 200,
        body: bytes = b'{"ok":true}',
        headers: dict[str, str] | None = None,
        url: str = "https://api-web.nhle.com/v1/schedule/2026-10-02",
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {"content-type": "application/json"}
        self.url = url

    def read(self) -> bytes:
        return self._body


class FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, s: float) -> None:
        self.calls.append(s)


# --- URL builders ------------------------------------------------------------


def test_api_web_url_builders_use_dated_values_and_no_now() -> None:
    d = date(2026, 10, 2)
    urls = [
        url_schedule(d),
        url_standings(d),
        url_club_schedule_season("TBL", "20262027"),
        url_club_stats("TBL", "20262027"),
        url_boxscore(2026020010),
    ]
    for u in urls:
        # path segment check (not just substring): "/now" and "now/" shouldn't appear
        segs = u.split("/")
        assert "now" not in segs, f"'now' segment in {u}"
    assert "2026-10-02" in urls[0]
    assert "/club-stats/TBL/20262027/2" in urls[3]


# --- Fetch -------------------------------------------------------------------


def test_fetch_200_returns_body_and_pauses() -> None:
    def opener(req: Any, timeout: float) -> FakeResp:
        return FakeResp()

    sleep = FakeSleep()
    r = fetch("https://api-web.nhle.com/v1/schedule/2026-10-02", opener=opener, sleep=sleep)
    assert r.status == 200
    assert r.body == b'{"ok":true}'
    assert r.attempts == 1
    assert sleep.calls == [nhl.PAUSE_S]  # one post-success pause


def test_fetch_retries_on_429_then_200(monkeypatch: pytest.MonkeyPatch) -> None:
    responses: Iterator[Any] = iter(
        [
            urllib.error.HTTPError(
                "u",
                429,
                "throttle",
                {"Retry-After": "7"},
                io.BytesIO(b""),
            ),
            FakeResp(),
        ]
    )

    def opener(req: Any, timeout: float) -> Any:
        v = next(responses)
        if isinstance(v, Exception):
            raise v
        return v

    sleep = FakeSleep()
    r = fetch("https://x", opener=opener, sleep=sleep, rand=lambda: 0.0)
    assert r.attempts == 2
    # Retry-After=7 honored (not default backoff 1), then one post-success pause
    assert sleep.calls == [7.0, nhl.PAUSE_S]


def test_fetch_500_three_times_raises() -> None:
    def opener(req: Any, timeout: float) -> Any:
        raise urllib.error.HTTPError("u", 500, "boom", {}, io.BytesIO(b""))

    sleep = FakeSleep()
    with pytest.raises(FetchError, match="gave up after 3"):
        fetch("https://x", opener=opener, sleep=sleep, rand=lambda: 0.0)
    assert sleep.calls == [1.0, 2.0]  # two retry delays, no final pause


def test_fetch_404_fails_immediately_without_retry() -> None:
    def opener(req: Any, timeout: float) -> Any:
        raise urllib.error.HTTPError("u", 404, "nope", {}, io.BytesIO(b""))

    sleep = FakeSleep()
    with pytest.raises(FetchError, match="non-retryable 404"):
        fetch("https://x", opener=opener, sleep=sleep)
    assert sleep.calls == []  # no delays


def test_fetch_400_body_in_error_text() -> None:
    """ADR-044: on a non-retryable HTTPError, the body (first 200 chars) ends up in the
    FetchError message so the handler's manifest row names what the NHL rejected."""
    body = b'{"message":"Unsupported request (TEAM)"}'

    def opener(req: Any, timeout: float) -> Any:
        raise urllib.error.HTTPError("u", 400, "bad request", {}, io.BytesIO(body))

    sleep = FakeSleep()
    with pytest.raises(FetchError) as excinfo:
        fetch("https://x", opener=opener, sleep=sleep)
    msg = str(excinfo.value)
    assert "non-retryable 400" in msg
    assert "Unsupported request (TEAM)" in msg


def test_fetch_400_body_truncated_to_200_chars() -> None:
    """Pathological-long 400 bodies must not bloat the manifest."""
    long_body = b'{"message":"' + b"X" * 500 + b'"}'

    def opener(req: Any, timeout: float) -> Any:
        raise urllib.error.HTTPError("u", 400, "bad request", {}, io.BytesIO(long_body))

    with pytest.raises(FetchError) as excinfo:
        fetch("https://x", opener=opener, sleep=FakeSleep())
    msg = str(excinfo.value)
    # The snippet appears as a quoted repr() of the str, so leading `'` is part of the output.
    # Find the body='...' chunk and assert it stays ≤ ~200 chars of content.
    assert "body=" in msg
    body_part = msg.split("body=", 1)[1]
    # Strip the outer quote characters; count the inner content length.
    inner = body_part.strip("'").strip('"')
    assert len(inner) <= 200, f"body snippet {len(inner)} chars exceeds 200"


def test_fetch_records_redirect() -> None:
    def opener(req: Any, timeout: float) -> FakeResp:
        return FakeResp(url="https://api-web.nhle.com/v1/schedule/2026-10-02")

    r = fetch(
        "https://api-web.nhle.com/v1/schedule/some-redirecting-url",
        opener=opener,
        sleep=FakeSleep(),
    )
    assert r.url != r.final_url


def test_fetch_defensive_gunzip_on_gzip_encoding() -> None:
    original = b'{"gzipped":true}'
    body = gzip.compress(original)

    def opener(req: Any, timeout: float) -> FakeResp:
        return FakeResp(body=body, headers={"content-encoding": "gzip"})

    r = fetch("https://x", opener=opener, sleep=FakeSleep())
    assert r.body == original


def test_fetch_backoff_sequence_without_retry_after() -> None:
    def opener(req: Any, timeout: float) -> Any:
        raise urllib.error.HTTPError("u", 503, "down", {}, io.BytesIO(b""))

    sleep = FakeSleep()
    with pytest.raises(FetchError):
        fetch("https://x", opener=opener, sleep=sleep, rand=lambda: 0.5)
    # Base backoff 1 + 0.5*0.25 = 1.125; then 2 + 0.125 = 2.125; no 3rd (we raised)
    assert sleep.calls == [pytest.approx(1.125), pytest.approx(2.125)]
