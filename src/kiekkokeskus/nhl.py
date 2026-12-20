"""NHL fetch + URL builders. stdlib only (ADR-003 constraint on no runtime deps).

Policies:
- Sequential, 250ms post-pause (`PAUSE_S`).
- 3 attempts total on 429, 5xx, or network error. Exponential backoff (1, 2, 4s) + jitter.
  Honor `Retry-After` when present.
- Non-429 4xx fails immediately (no retry).
- Dated URLs only (ADR-008/ADR-033). URL builders never produce "/now".
- Defensive gzip decode on the response body (future-proofing; today's endpoints return plain).
"""

from __future__ import annotations

import gzip
import json
import logging
import random
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from kiekkokeskus import __version__

log = logging.getLogger(__name__)

USER_AGENT = f"kiekkokeskus/{__version__} (+https://jurigregg.com; personal, non-commercial)"
PAUSE_S = 0.25
TIMEOUT_S = 20.0
MAX_ATTEMPTS = 3
BACKOFF_S = (1.0, 2.0, 4.0)

_API_WEB = "https://api-web.nhle.com/v1"
_STATS = "https://api.nhle.com/stats/rest/en"


@dataclass(frozen=True)
class Endpoint:
    slug: str
    url: str


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status: int
    body: bytes
    attempts: int
    headers: dict[str, str]


class FetchError(Exception):
    """Raised when fetch gives up after retries, or on a non-retryable client error."""


# --- URL builders -----------------------------------------------------------


def _assert_no_now(url: str) -> str:
    """Guards ADR-008: never emit a URL containing 'now' as a path segment."""
    for seg in url.split("/"):
        if seg == "now":
            raise ValueError(f"URL builder would emit a /now segment: {url}")
    return url


def url_schedule(data_date: date) -> str:
    return _assert_no_now(f"{_API_WEB}/schedule/{data_date.isoformat()}")


def url_standings(data_date: date) -> str:
    return _assert_no_now(f"{_API_WEB}/standings/{data_date.isoformat()}")


def url_club_schedule_season(team: str, season: str) -> str:
    return _assert_no_now(f"{_API_WEB}/club-schedule-season/{team}/{season}")


def url_club_stats(team: str, season: str) -> str:
    # /2 = gameType regular season (ADR-014)
    return _assert_no_now(f"{_API_WEB}/club-stats/{team}/{season}/2")


def url_boxscore(game_id: int) -> str:
    return _assert_no_now(f"{_API_WEB}/gamecenter/{game_id}/boxscore")


# --- stats REST canonical builder (ADR-044) ---------------------------------
#
# From 2026-12-17 the api.nhle.com/stats/rest endpoints reject any query not shaped like
# NHL.com's own stats pages send, returning `400 {"message":"Unsupported request (X)"}`
# where X ∈ {SEASON, TEAM, GAME_TYPE, CANONICAL_ORDER, PAGINATION, PARAM, SORT, VALUE}.
# One builder owns all 12 stats REST requests. Call sites drop their hand-rolled URLs.
# See ADR-044 (DECISIONS-DATA.md).

TBL_FRANCHISE_ID = 31  # ADR-044 supersedes teamAbbrevs="TBL" (ADR-035)
STATS_REST_MAX_LIMIT = 100

# Sort whitelists per report. The API accepts ONLY these exact sort shapes; playerId is a
# required tiebreaker on every skater report and teamId on team-summary. Goalie reports
# need the three-key form (two-key `wins`+`savePct` returns 400 SORT — verified 2026-12-19).
SORT_POINTS = [("points", "DESC"), ("playerId", "ASC")]
SORT_HITS = [("hits", "DESC"), ("playerId", "ASC")]
SORT_FACEOFFS = [("totalFaceoffs", "DESC"), ("playerId", "ASC")]
SORT_TEAM_SUMMARY = [("points", "DESC"), ("teamId", "ASC")]
SORT_GOALIE = [("wins", "DESC"), ("savePct", "DESC"), ("playerId", "ASC")]
SORT_SKATER_BIOS = [("lastName", "ASC_CI"), ("skaterFullName", "ASC_CI"), ("playerId", "ASC")]
SORT_GOALIE_BIOS = [("lastName", "ASC_CI"), ("goalieFullName", "ASC_CI"), ("playerId", "ASC")]


def _encode_canonical(raw: str) -> str:
    """Percent-encode to match NHL.com's own requests byte-for-byte.

    Encodes space, <, >, ", [, {, }, ]. Leaves =, :, , unchanged (NHL.com leaves them raw
    inside sort and cayenneExp). urllib's urlencode uses + for space, which the API
    rejects as PARAM.
    """
    return (
        raw.replace("%", "%25")  # safety: no raw % in our inputs, but be defensive
        .replace(" ", "%20")
        .replace("<", "%3C")
        .replace(">", "%3E")
        .replace('"', "%22")
        .replace("[", "%5B")
        .replace("]", "%5D")
        .replace("{", "%7B")
        .replace("}", "%7D")
    )


def _format_term(key: str, value: int | str) -> str:
    """Render one filter term. ints bare, strs quoted (NHL.com convention)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{key}={value}"
    return f'{key}="{value}"'


def _format_sort(sort: list[tuple[str, str]]) -> str:
    """Render the sort array as JSON then percent-encode. Keeps unencoded =, :, , inside."""
    items = [{"property": prop, "direction": direction} for prop, direction in sort]
    # separators=(',', ':') so JSON doesn't insert extra spaces; the API reads only the
    # exact shape NHL.com sends.
    j = json.dumps(items, separators=(",", ":"))
    return _encode_canonical(j)


def url_stats_rest(
    *,
    path: str,
    sort: list[tuple[str, str]],
    terms: dict[str, int | str],
    season: str,
    start: int = 0,
    limit: int = 100,
) -> str:
    """Build a canonical stats REST URL (ADR-044).

    Params are emitted in exactly this order: isAggregate=false, isGame=false, sort, start,
    limit, cayenneExp. `terms` keys are sorted alphabetically; the season range
    (`seasonId<=X and seasonId>=X`) is always appended last. Ints go bare, strings quoted.
    Raises ValueError if `limit > STATS_REST_MAX_LIMIT` (API would return 400 PAGINATION).
    """
    if limit > STATS_REST_MAX_LIMIT:
        raise ValueError(f"limit {limit} exceeds stats REST cap of {STATS_REST_MAX_LIMIT}")

    cayenne_parts: list[str] = []
    for key in sorted(terms):
        cayenne_parts.append(_format_term(key, terms[key]))
    cayenne_parts.append(f"seasonId<={season}")
    cayenne_parts.append(f"seasonId>={season}")
    cayenne = _encode_canonical(" and ".join(cayenne_parts))

    sort_str = _format_sort(sort)

    qs = (
        f"isAggregate=false&isGame=false&sort={sort_str}"
        f"&start={start}&limit={limit}&cayenneExp={cayenne}"
    )
    return _assert_no_now(f"{_STATS}/{path}?{qs}")


# --- Fetch -------------------------------------------------------------------

Opener = Callable[[urllib.request.Request, float], Any]
SleepFn = Callable[[float], None]


def _default_opener(req: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 — trusted NHL hosts


def _is_retryable(status: int) -> bool:
    return status == 429 or 500 <= status < 600


def _parse_retry_after(headers: dict[str, str]) -> float | None:
    val = headers.get("retry-after") or headers.get("Retry-After")
    if val is None:
        return None
    try:
        return max(0.0, float(val))
    except ValueError:
        return None


def _maybe_gunzip(body: bytes, headers: dict[str, str]) -> bytes:
    enc = (headers.get("content-encoding") or headers.get("Content-Encoding") or "").lower()
    if "gzip" in enc:
        return gzip.decompress(body)
    return body


def fetch(
    url: str,
    *,
    opener: Opener | None = None,
    sleep: SleepFn = time.sleep,
    rand: Callable[[], float] = random.random,
) -> FetchResult:
    """Fetch with retries. See module docstring for policy."""
    opener = opener or _default_opener
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    last_error: str | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = opener(req, TIMEOUT_S)
            # Normalize headers to a plain dict (case-insensitive via .get)
            headers = {k.lower(): v for k, v in resp.headers.items()}
            status = getattr(resp, "status", 200)
            final_url = getattr(resp, "url", url)
            body = resp.read()
            body = _maybe_gunzip(body, headers)
            if final_url != url:
                log.warning(json.dumps({"event": "redirect", "from": url, "to": final_url}))
            if status >= 400:
                raise urllib.error.HTTPError(url, status, "status", resp.headers, None)
            sleep(PAUSE_S)  # always pause after a successful request (politeness)
            return FetchResult(
                url=url,
                final_url=final_url,
                status=status,
                body=body,
                attempts=attempt,
                headers=headers,
            )
        except urllib.error.HTTPError as e:
            headers = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
            if not _is_retryable(e.code):
                last_error = f"HTTP {e.code}"
                # Read the body once (urllib HTTPError is a file-like) and truncate to
                # 200 chars; needed so the manifest shows "Unsupported request (TEAM)"
                # instead of just "400" (ADR-044).
                body_snippet = ""
                try:
                    raw_body = e.read()
                    if raw_body:
                        body_snippet = raw_body.decode("utf-8", errors="replace")[:200]
                except Exception:  # noqa: BLE001  - defensive; body may already be consumed
                    body_snippet = ""
                suffix = f" body={body_snippet!r}" if body_snippet else ""
                raise FetchError(f"non-retryable {e.code} for {url}{suffix}") from e
            last_error = f"HTTP {e.code}"
            if attempt == MAX_ATTEMPTS:
                raise FetchError(f"gave up after {attempt} attempts on {url}: {last_error}") from e
            delay = _parse_retry_after(headers) or (BACKOFF_S[attempt - 1] + rand() * 0.25)
            sleep(delay)
        except urllib.error.URLError as e:
            last_error = f"network: {e.reason}"
            if attempt == MAX_ATTEMPTS:
                raise FetchError(f"gave up after {attempt} attempts on {url}: {last_error}") from e
            delay = BACKOFF_S[attempt - 1] + rand() * 0.25
            sleep(delay)

    raise FetchError(f"unreachable fallthrough on {url}: {last_error}")
