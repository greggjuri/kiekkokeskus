"""Parser tests for `parse.series.point_for_date` (ADR-042)."""

from __future__ import annotations

import gzip
import json
import pathlib

import pytest

from kiekkokeskus.parse import series

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    with gzip.open(FIXTURES / name) as fh:
        return json.load(fh)


def test_wc2_populated_day1_toronto():
    """Day one of the 2026-27 season has TOR at Eastern Conference wildcardSequence==2."""
    payload = _load("standings__2026-10-01__2026-10-03.json.gz")
    p = series.point_for_date(standings_payload=payload, data_date="2026-10-01")
    assert p["date"] == "2026-10-01"
    assert p["gp"] == 1
    assert p["pts"] == 0
    assert p["cutTeam"] == "TOR"
    assert p["cutGp"] == 2
    assert p["cutPts"] == 2


def test_wc2_null_when_absent_variant():
    """Hand variant with the East wildcardSequence==2 row stripped → cut fields all None."""
    payload = _load("standings__2026-10-10__2026-10-11__no-wildcard2.json.gz")
    p = series.point_for_date(standings_payload=payload, data_date="2026-10-10")
    assert p["cutTeam"] is None
    assert p["cutGp"] is None
    assert p["cutPts"] is None
    # gp/pts still populated from the TBL row.
    assert isinstance(p["gp"], int)
    assert isinstance(p["pts"], int)


def test_cut_is_tbl_when_tbl_at_wc2():
    """If TBL itself holds wildcardSequence==2, cutTeam == 'TBL' (honest single-line)."""
    payload = {
        "standings": [
            {
                "teamAbbrev": {"default": "TBL"},
                "gamesPlayed": 3,
                "points": 4,
                "conferenceAbbrev": "E",
                "divisionAbbrev": "A",
                "divisionSequence": 4,
                "wildcardSequence": 2,
            },
            {
                "teamAbbrev": {"default": "OTT"},
                "gamesPlayed": 3,
                "points": 6,
                "conferenceAbbrev": "E",
                "divisionAbbrev": "A",
                "divisionSequence": 1,
                "wildcardSequence": 0,
            },
        ],
    }
    p = series.point_for_date(standings_payload=payload, data_date="2026-11-15")
    assert p["cutTeam"] == "TBL"
    assert p["cutGp"] == 3
    assert p["cutPts"] == 4


def test_tbl_missing_raises():
    """A standings payload without TBL is a schema break; raise loudly."""
    payload = {
        "standings": [
            {
                "teamAbbrev": {"default": "OTT"},
                "gamesPlayed": 3,
                "points": 6,
                "conferenceAbbrev": "E",
            }
        ]
    }
    with pytest.raises(ValueError, match="TBL row missing"):
        series.point_for_date(standings_payload=payload, data_date="2026-11-15")


def test_off_day_payload_still_has_tbl():
    """Off-day: 2026-10-02 has 1 completed TBL game, point repeats the previous gp/pts."""
    payload = _load("standings__2026-10-02__2026-10-03.json.gz")
    p = series.point_for_date(standings_payload=payload, data_date="2026-10-02")
    assert p["gp"] == 1
    assert p["pts"] == 0


def test_wc2_populated_later_in_week():
    """2026-10-05 has MTL at wildcardSequence==2 (verified live during PRP generation)."""
    payload = _load("standings__2026-10-05__2026-10-12.json.gz")
    p = series.point_for_date(standings_payload=payload, data_date="2026-10-05")
    assert p["cutTeam"] == "MTL"
    assert isinstance(p["cutGp"], int)
    assert isinstance(p["cutPts"], int)
