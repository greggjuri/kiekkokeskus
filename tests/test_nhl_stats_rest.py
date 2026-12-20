"""Canonical stats REST URL builder tests (ADR-044).

Byte-for-byte reference URL match, plus one rule per API constraint (term order, quoted
rookie, season range, encoding, limit cap, whitelisted sort).
"""

from __future__ import annotations

import pytest

from kiekkokeskus.nhl import (
    SORT_FACEOFFS,
    SORT_GOALIE,
    SORT_GOALIE_BIOS,
    SORT_HITS,
    SORT_POINTS,
    SORT_SKATER_BIOS,
    SORT_TEAM_SUMMARY,
    STATS_REST_MAX_LIMIT,
    TBL_FRANCHISE_ID,
    url_stats_rest,
)

# Live reference URL that returned 200 from plain curl on 2026-12-19 and 2026-12-20.
REFERENCE_URL = (
    "https://api.nhle.com/stats/rest/en/skater/summary"
    "?isAggregate=false&isGame=false"
    "&sort=%5B%7B%22property%22:%22points%22,%22direction%22:%22DESC%22%7D,"
    "%7B%22property%22:%22playerId%22,%22direction%22:%22ASC%22%7D%5D"
    "&start=0&limit=100"
    "&cayenneExp=franchiseId=31%20and%20gameTypeId=2"
    "%20and%20seasonId%3C=20262027%20and%20seasonId%3E=20262027"
)


def test_reference_url_byte_match() -> None:
    """The one URL that is known to return 200 from the live API. Any drift = 400."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": TBL_FRANCHISE_ID, "gameTypeId": 2},
        season="20262027",
        start=0,
        limit=100,
    )
    assert out == REFERENCE_URL


def test_terms_sorted_alphabetically_regardless_of_input_order() -> None:
    """Pass terms in reverse alphabetical order; URL must emit them alphabetically."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"nationalityCode": "FIN", "gameTypeId": 2, "franchiseId": 31},
        season="20262027",
    )
    # Alphabetical: franchiseId < gameTypeId < nationalityCode < seasonId
    cayenne = out.split("cayenneExp=", 1)[1]
    pos_franchise = cayenne.find("franchiseId=31")
    pos_game = cayenne.find("gameTypeId=2")
    pos_nat = cayenne.find("nationalityCode=")
    pos_season = cayenne.find("seasonId%3C=")
    assert 0 <= pos_franchise < pos_game < pos_nat < pos_season


def test_int_value_is_bare_string_value_is_quoted() -> None:
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": 31, "nationalityCode": "FIN"},
        season="20262027",
    )
    assert "franchiseId=31%20" in out  # bare int
    assert "nationalityCode=%22FIN%22" in out  # quoted str


def test_season_range_not_bare_equals() -> None:
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": 31, "gameTypeId": 2},
        season="20262027",
    )
    assert "seasonId%3C=20262027%20and%20seasonId%3E=20262027" in out
    # The one shape the API rejects as SEASON must not appear.
    assert "seasonId=20262027" not in out


def test_quoted_rookie_value() -> None:
    """isRookie must be quoted (string "1"), not bare. API rejects isRookie=1 as VALUE."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"gameTypeId": 2, "isRookie": "1", "nationalityCode": "FIN"},
        season="20262027",
    )
    assert "isRookie=%221%22" in out
    assert "isRookie=1%20" not in out


def test_limit_cap_raises_on_over_100() -> None:
    with pytest.raises(ValueError, match="exceeds stats REST cap"):
        url_stats_rest(
            path="skater/summary",
            sort=SORT_POINTS,
            terms={"franchiseId": 31, "gameTypeId": 2},
            season="20262027",
            limit=200,
        )


def test_limit_100_accepted() -> None:
    """Exactly 100 is fine; only >100 raises."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": 31, "gameTypeId": 2},
        season="20262027",
        limit=100,
    )
    assert "limit=100" in out
    assert STATS_REST_MAX_LIMIT == 100


def test_encoding_bytes_space_lt_gt_quote() -> None:
    """NHL.com sends spaces as %20 (NOT +), < as %3C, > as %3E, " as %22. Match byte-for-byte."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": 31, "nationalityCode": "FIN"},
        season="20262027",
    )
    # Space between terms must be %20, never +.
    assert "+" not in out.split("cayenneExp=", 1)[1]
    assert "%20and%20" in out
    assert "%3C=" in out  # <=
    assert "%3E=" in out  # >=
    assert "%22FIN%22" in out  # quoted "FIN"


def test_param_order_strict() -> None:
    """Params must appear in exactly: isAggregate, isGame, sort, start, limit, cayenneExp."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": 31, "gameTypeId": 2},
        season="20262027",
    )
    qs = out.split("?", 1)[1]
    positions = [
        qs.find("isAggregate="),
        qs.find("isGame="),
        qs.find("sort="),
        qs.find("start="),
        qs.find("limit="),
        qs.find("cayenneExp="),
    ]
    assert all(p >= 0 for p in positions)
    assert positions == sorted(positions), f"params out of order: {positions}"


def test_sort_whitelist_shape_skater_points() -> None:
    """Sort is a JSON array of {property, direction} with unencoded = and :."""
    out = url_stats_rest(
        path="skater/summary",
        sort=SORT_POINTS,
        terms={"franchiseId": 31, "gameTypeId": 2},
        season="20262027",
    )
    sort_part = out.split("sort=", 1)[1].split("&start=", 1)[0]
    # JSON braces and commas stay; `:` inside the JSON object stays; property names quoted.
    assert sort_part.startswith("%5B%7B")  # [{ opening
    assert sort_part.endswith("%7D%5D")  # }] closing
    assert "%22property%22" in sort_part
    assert "%22direction%22" in sort_part
    assert "points" in sort_part
    assert "DESC" in sort_part
    assert "playerId" in sort_part
    assert "ASC" in sort_part


def test_sort_constants_cover_every_report() -> None:
    """Every canonical sort constant renders without error and contains a playerId or
    teamId tiebreaker (the API rejects sorts without one as SORT)."""
    for name, sort in [
        ("SORT_POINTS", SORT_POINTS),
        ("SORT_HITS", SORT_HITS),
        ("SORT_FACEOFFS", SORT_FACEOFFS),
        ("SORT_TEAM_SUMMARY", SORT_TEAM_SUMMARY),
        ("SORT_GOALIE", SORT_GOALIE),
        ("SORT_SKATER_BIOS", SORT_SKATER_BIOS),
        ("SORT_GOALIE_BIOS", SORT_GOALIE_BIOS),
    ]:
        # Build a URL — if the sort shape is bad it still renders, but any sort without
        # a playerId or teamId tiebreaker would be rejected live.
        out = url_stats_rest(
            path="skater/summary",
            sort=sort,
            terms={"franchiseId": 31, "gameTypeId": 2},
            season="20262027",
        )
        assert ("playerId" in out) or ("teamId" in out), f"{name} missing tiebreaker"


def test_goalie_sort_is_three_key_with_playerId() -> None:
    """ADR-044 goalie-sort row. Live verified: 2-key `wins`+`savePct` returns 400 SORT."""
    assert SORT_GOALIE == [("wins", "DESC"), ("savePct", "DESC"), ("playerId", "ASC")]


def test_pagination_terms_through_start() -> None:
    """Pagination param flows through verbatim; limit=100 cap enforced elsewhere."""
    out = url_stats_rest(
        path="skater/bios",
        sort=SORT_SKATER_BIOS,
        terms={"gameTypeId": 2, "nationalityCode": "FIN"},
        season="20262027",
        start=100,
        limit=100,
    )
    assert "&start=100&limit=100&" in out
