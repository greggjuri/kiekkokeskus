"""Tests for `kiekkokeskus.history` (ADR-042)."""

from __future__ import annotations

import gzip
import json
import pathlib
from datetime import date
from typing import Any

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from kiekkokeskus import history
from kiekkokeskus.archive import Manifest

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    with gzip.open(FIXTURES / name) as fh:
        return json.load(fh)


# --- plan_gap ---------------------------------------------------------------


def test_plan_gap_no_stored_returns_everything_before_data_date():
    out = history.plan_gap(
        stored_last_date=None,
        first_game_date=date(2026, 10, 1),
        data_date=date(2026, 10, 12),
    )
    assert out[0] == date(2026, 10, 1)
    assert out[-1] == date(2026, 10, 11)
    assert len(out) == 11
    assert date(2026, 10, 12) not in out  # data_date reuses this run's payload


def test_plan_gap_stored_three_days_behind_returns_three():
    out = history.plan_gap(
        stored_last_date=date(2026, 10, 8),
        first_game_date=date(2026, 10, 1),
        data_date=date(2026, 10, 12),
    )
    assert out == [date(2026, 10, 9), date(2026, 10, 10), date(2026, 10, 11)]


def test_plan_gap_same_day_rerun_returns_empty():
    out = history.plan_gap(
        stored_last_date=date(2026, 10, 12),
        first_game_date=date(2026, 10, 1),
        data_date=date(2026, 10, 12),
    )
    assert out == []


def test_plan_gap_up_to_date_returns_empty():
    out = history.plan_gap(
        stored_last_date=date(2026, 10, 11),
        first_game_date=date(2026, 10, 1),
        data_date=date(2026, 10, 12),
    )
    assert out == []


def test_plan_gap_over_200_raises():
    with pytest.raises(history.SeriesGapTooLarge):
        history.plan_gap(
            stored_last_date=None,
            first_game_date=date(2026, 1, 1),
            data_date=date(2026, 12, 31),
        )


# --- read_series ------------------------------------------------------------

BUCKET = "jurigregg-static-site"
KEY = "data/kiekkokeskus/history/20262027/series.json"


def _make_stubbed_client() -> tuple[Any, Stubber]:
    import boto3

    client = boto3.client("s3", region_name="us-east-1")
    stubber = Stubber(client)
    return client, stubber


def test_read_series_keycount_zero_returns_none():
    s3, stubber = _make_stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 0, "Contents": []},
        {"Bucket": BUCKET, "Prefix": KEY, "MaxKeys": 1},
    )
    with stubber:
        assert history.read_series(s3, BUCKET, KEY) is None


def test_read_series_exact_key_calls_get_object():
    s3, stubber = _make_stubbed_client()
    payload = {"schemaVersion": 1, "season": "20262027", "team": "TBL", "points": []}
    body = json.dumps(payload).encode()
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 1, "Contents": [{"Key": KEY}]},
        {"Bucket": BUCKET, "Prefix": KEY, "MaxKeys": 1},
    )
    stubber.add_response(
        "get_object",
        {"Body": _BytesReader(body)},
        {"Bucket": BUCKET, "Key": KEY},
    )
    with stubber:
        out = history.read_series(s3, BUCKET, KEY)
    assert out == payload


def test_read_series_prefix_hit_bak_file_treated_as_absent():
    s3, stubber = _make_stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 1, "Contents": [{"Key": f"{KEY}.bak"}]},
        {"Bucket": BUCKET, "Prefix": KEY, "MaxKeys": 1},
    )
    with stubber:
        # No get_object stubbed — proves it's not called.
        assert history.read_series(s3, BUCKET, KEY) is None


def test_read_series_list_access_denied_propagates():
    s3, stubber = _make_stubbed_client()
    stubber.add_client_error(
        "list_objects_v2",
        service_error_code="AccessDenied",
        service_message="Access Denied",
        http_status_code=403,
        expected_params={"Bucket": BUCKET, "Prefix": KEY, "MaxKeys": 1},
    )
    with stubber, pytest.raises(ClientError):
        history.read_series(s3, BUCKET, KEY)


def test_read_series_get_access_denied_propagates():
    s3, stubber = _make_stubbed_client()
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 1, "Contents": [{"Key": KEY}]},
        {"Bucket": BUCKET, "Prefix": KEY, "MaxKeys": 1},
    )
    stubber.add_client_error(
        "get_object",
        service_error_code="AccessDenied",
        service_message="Access Denied",
        http_status_code=403,
        expected_params={"Bucket": BUCKET, "Key": KEY},
    )
    with stubber, pytest.raises(ClientError):
        history.read_series(s3, BUCKET, KEY)


class _BytesReader:
    """Minimal file-like for StreamingBody-style reads inside the stub."""

    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


# --- first_game_date --------------------------------------------------------


def test_first_game_date_filters_to_regular_season():
    payload = {
        "games": [
            {"gameType": 1, "gameDate": "2026-09-25"},  # preseason
            {"gameType": 2, "gameDate": "2026-10-03"},
            {"gameType": 2, "gameDate": "2026-10-01"},
        ]
    }
    assert history.first_game_date(payload) == date(2026, 10, 1)


def test_first_game_date_raises_when_no_regular_season():
    with pytest.raises(ValueError, match="no regular-season games"):
        history.first_game_date({"games": [{"gameType": 1, "gameDate": "2026-09-25"}]})


# --- build_series -----------------------------------------------------------


def _std(team_abbrev: str, gp: int, pts: int, wild_seq: int | None = None) -> dict:
    """Make a minimal standings row dict for synthetic tests."""
    row = {
        "teamAbbrev": {"default": team_abbrev},
        "gamesPlayed": gp,
        "points": pts,
        "conferenceAbbrev": "E",
        "divisionAbbrev": "A",
    }
    if wild_seq is not None:
        row["wildcardSequence"] = wild_seq
    return row


def _std_payload(*rows: dict) -> dict:
    return {"standings": list(rows)}


def test_build_series_no_stored_season_to_date():
    current = _std_payload(
        _std("TBL", 5, 8),
        _std("OTT", 5, 10, wild_seq=0),
        _std("DET", 4, 6, wild_seq=2),
    )
    gaps = {
        date(2026, 10, 1): _std_payload(
            _std("TBL", 1, 0),
            _std("TOR", 2, 2, wild_seq=2),
        ),
        date(2026, 10, 2): _std_payload(
            _std("TBL", 1, 0),
            _std("NJD", 1, 2, wild_seq=2),
        ),
    }
    out = history.build_series(
        stored=None,
        gap_payloads=gaps,
        current_standings=current,
        data_date=date(2026, 10, 3),
        season="20262027",
        now_iso="2026-10-03T14:00:00Z",
    )
    assert out["schemaVersion"] == 1
    assert out["season"] == "20262027"
    assert out["team"] == "TBL"
    dates = [p["date"] for p in out["points"]]
    assert dates == ["2026-10-01", "2026-10-02", "2026-10-03"]
    assert out["points"][0]["cutTeam"] == "TOR"
    assert out["points"][1]["cutTeam"] == "NJD"
    assert out["points"][2]["cutTeam"] == "DET"
    assert out["points"][2]["pts"] == 8


def test_build_series_stored_merged_with_gaps_and_today():
    stored = {
        "schemaVersion": 1,
        "season": "20262027",
        "team": "TBL",
        "points": [
            {"date": "2026-10-01", "gp": 1, "pts": 0, "cutTeam": "TOR", "cutGp": 2, "cutPts": 2},
            {"date": "2026-10-02", "gp": 1, "pts": 0, "cutTeam": "NJD", "cutGp": 1, "cutPts": 2},
        ],
    }
    current = _std_payload(
        _std("TBL", 2, 2),
        _std("MTL", 2, 3, wild_seq=2),
    )
    gaps = {
        date(2026, 10, 3): _std_payload(
            _std("TBL", 2, 2),
            _std("CAR", 2, 2, wild_seq=2),
        ),
    }
    out = history.build_series(
        stored=stored,
        gap_payloads=gaps,
        current_standings=current,
        data_date=date(2026, 10, 4),
        season="20262027",
        now_iso="2026-10-04T14:00:00Z",
    )
    dates = [p["date"] for p in out["points"]]
    assert dates == ["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04"]
    assert out["points"][2]["cutTeam"] == "CAR"
    assert out["points"][3]["cutTeam"] == "MTL"


def test_build_series_same_day_rerun_replaces_last_point():
    stored = {
        "schemaVersion": 1,
        "season": "20262027",
        "team": "TBL",
        "points": [
            {"date": "2026-10-01", "gp": 1, "pts": 0, "cutTeam": "TOR", "cutGp": 2, "cutPts": 2},
            {"date": "2026-10-02", "gp": 1, "pts": 0, "cutTeam": "OLD", "cutGp": 9, "cutPts": 9},
        ],
    }
    current = _std_payload(
        _std("TBL", 1, 0),
        _std("NJD", 1, 2, wild_seq=2),
    )
    out = history.build_series(
        stored=stored,
        gap_payloads={},
        current_standings=current,
        data_date=date(2026, 10, 2),
        season="20262027",
        now_iso="2026-10-02T14:00:00Z",
    )
    assert len(out["points"]) == 2
    assert out["points"][1]["cutTeam"] == "NJD"  # today's data wins
    assert out["points"][1]["cutGp"] == 1


def test_build_series_season_mismatch_discards_stored():
    stored = {
        "schemaVersion": 1,
        "season": "20252026",  # previous season
        "team": "TBL",
        "points": [
            {"date": "2026-04-01", "gp": 74, "pts": 98, "cutTeam": "X", "cutGp": 0, "cutPts": 0},
        ],
    }
    current = _std_payload(
        _std("TBL", 1, 0),
        _std("TOR", 2, 2, wild_seq=2),
    )
    out = history.build_series(
        stored=stored,
        gap_payloads={},
        current_standings=current,
        data_date=date(2026, 10, 1),
        season="20262027",
        now_iso="2026-10-01T14:00:00Z",
    )
    dates = [p["date"] for p in out["points"]]
    assert dates == ["2026-10-01"]  # 2026-04-01 discarded


# --- write_series / write_snapshots -----------------------------------------


class _FakePut:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes, str, str, str | None]] = []

    def __call__(
        self, key: str, body: bytes, content_type: str, cache_control: str, enc: str | None
    ) -> None:
        self.calls.append((key, body, content_type, cache_control, enc))


def test_write_series_uses_300s_cache():
    put = _FakePut()
    series_obj = {"schemaVersion": 1, "season": "20262027", "team": "TBL", "points": []}
    key = history.write_series(
        put=put, prefix="data/kiekkokeskus/", season="20262027", series_obj=series_obj
    )
    assert key == "data/kiekkokeskus/history/20262027/series.json"
    assert len(put.calls) == 1
    k, body, ct, cc, enc = put.calls[0]
    assert cc == "public, max-age=300"
    assert ct == "application/json"
    assert enc is None
    assert json.loads(body) == series_obj


def test_write_snapshots_copies_outputs_under_history_date():
    put = _FakePut()
    outputs = {
        "bolts": {"schemaVersion": 1, "team": {"abbrev": "TBL"}},
        "leijonat": {"schemaVersion": 1, "skaters": []},
    }
    keys = history.write_snapshots(
        put=put, prefix="data/kiekkokeskus/", data_date=date(2026, 10, 12), outputs=outputs
    )
    assert sorted(keys) == [
        "data/kiekkokeskus/history/2026-10-12/bolts.json",
        "data/kiekkokeskus/history/2026-10-12/leijonat.json",
    ]
    for _, _, _, cc, _ in put.calls:
        assert cc == "public, max-age=300"


# --- run_series_phase (end-to-end with fakes) -------------------------------


class _FakeFetchResult:
    def __init__(self, body: bytes, final_url: str, status: int, attempts: int) -> None:
        self.body = body
        self.final_url = final_url
        self.status = status
        self.attempts = attempts


def _make_fetch_fn(dated: dict[str, dict]) -> Any:
    """Builds a fake fetch_fn keyed by the date segment at the end of the standings URL."""

    def fetch(url: str) -> _FakeFetchResult:
        tail = url.rsplit("/", 1)[-1]  # YYYY-MM-DD
        payload = dated[tail]
        body = json.dumps(payload).encode()
        return _FakeFetchResult(body=body, final_url=url, status=200, attempts=1)

    return fetch


def _manifest() -> Manifest:
    return Manifest(
        runDateET="2026-10-04",
        dataDate="2026-10-03",
        season="20262027",
        trigger="manual",
        startedAt="2026-10-04T14:00:00Z",
        version="0.1.0",
    )


def test_run_series_phase_first_run_builds_from_scratch():
    s3, stubber = _make_stubbed_client()
    put = _FakePut()
    key = "data/kiekkokeskus/history/20262027/series.json"
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 0, "Contents": []},
        {"Bucket": BUCKET, "Prefix": key, "MaxKeys": 1},
    )
    club_schedule = {"games": [{"gameType": 2, "gameDate": "2026-10-01"}]}
    current_standings = _std_payload(
        _std("TBL", 2, 2),
        _std("MTL", 2, 3, wild_seq=2),
    )
    dated = {
        "2026-10-01": _std_payload(_std("TBL", 1, 0), _std("TOR", 2, 2, wild_seq=2)),
        "2026-10-02": _std_payload(_std("TBL", 1, 0), _std("NJD", 1, 2, wild_seq=2)),
    }
    manifest = _manifest()
    with stubber:
        summary = history.run_series_phase(
            s3=s3,
            put=put,
            bucket=BUCKET,
            prefix="data/kiekkokeskus/",
            run_date=date(2026, 10, 3),
            data_date=date(2026, 10, 3),
            season="20262027",
            now_iso="2026-10-03T14:00:00Z",
            bodies={"club-schedule": club_schedule, "standings": current_standings},
            outputs={"bolts": {"a": 1}, "leijonat": {"b": 2}},
            manifest=manifest,
            fetch_fn=_make_fetch_fn(dated),
        )
    assert summary == {"gapFilled": 2, "points": 3}
    # Writes: 2 raw gap gz + 1 series + 2 snapshots.
    put_keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/raw/2026-10-03/standings__2026-10-01.json.gz" in put_keys
    assert "data/kiekkokeskus/raw/2026-10-03/standings__2026-10-02.json.gz" in put_keys
    assert "data/kiekkokeskus/history/20262027/series.json" in put_keys
    assert "data/kiekkokeskus/history/2026-10-03/bolts.json" in put_keys
    assert "data/kiekkokeskus/history/2026-10-03/leijonat.json" in put_keys
    # Manifest got gap-fetch rows.
    slugs = [r.slug for r in manifest.requests]
    assert "standings__2026-10-01" in slugs
    assert "standings__2026-10-02" in slugs


def test_run_series_phase_access_denied_on_list_fails():
    s3, stubber = _make_stubbed_client()
    put = _FakePut()
    key = "data/kiekkokeskus/history/20262027/series.json"
    stubber.add_client_error(
        "list_objects_v2",
        service_error_code="AccessDenied",
        service_message="Access Denied",
        http_status_code=403,
        expected_params={"Bucket": BUCKET, "Prefix": key, "MaxKeys": 1},
    )
    manifest = _manifest()
    with stubber, pytest.raises(ClientError):
        history.run_series_phase(
            s3=s3,
            put=put,
            bucket=BUCKET,
            prefix="data/kiekkokeskus/",
            run_date=date(2026, 10, 3),
            data_date=date(2026, 10, 3),
            season="20262027",
            now_iso="2026-10-03T14:00:00Z",
            bodies={
                "club-schedule": {"games": [{"gameType": 2, "gameDate": "2026-10-01"}]},
                "standings": _std_payload(_std("TBL", 1, 0)),
            },
            outputs={"bolts": {}},
            manifest=manifest,
            fetch_fn=_make_fetch_fn({}),
        )
    # No writes should have occurred (no gap fetches, no series, no snapshots).
    assert put.calls == []


def test_run_series_phase_gap_fetch_failure_raises_and_leaves_manifest_row():
    s3, stubber = _make_stubbed_client()
    put = _FakePut()
    key = "data/kiekkokeskus/history/20262027/series.json"
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 0, "Contents": []},
        {"Bucket": BUCKET, "Prefix": key, "MaxKeys": 1},
    )

    def failing_fetch(url: str) -> Any:
        raise RuntimeError("boom")

    manifest = _manifest()
    with stubber, pytest.raises(RuntimeError, match="gap-fill standings fetch failed"):
        history.run_series_phase(
            s3=s3,
            put=put,
            bucket=BUCKET,
            prefix="data/kiekkokeskus/",
            run_date=date(2026, 10, 3),
            data_date=date(2026, 10, 3),
            season="20262027",
            now_iso="2026-10-03T14:00:00Z",
            bodies={
                "club-schedule": {"games": [{"gameType": 2, "gameDate": "2026-10-01"}]},
                "standings": _std_payload(_std("TBL", 1, 0)),
            },
            outputs={"bolts": {}},
            manifest=manifest,
            fetch_fn=failing_fetch,
        )
    # Manifest row carries the error — the handler's finally overwrites it to S3.
    assert any(r.error == "boom" for r in manifest.requests)
    # Series/snapshot writes were skipped.
    put_keys = [c[0] for c in put.calls]
    assert all("series.json" not in k for k in put_keys)
    assert all("history/2026-10-03/" not in k for k in put_keys)


def test_run_series_phase_season_mismatch_starts_new_file():
    s3, stubber = _make_stubbed_client()
    put = _FakePut()
    key = "data/kiekkokeskus/history/20262027/series.json"
    old_series = {
        "schemaVersion": 1,
        "season": "20252026",
        "team": "TBL",
        "points": [
            {"date": "2026-04-01", "gp": 74, "pts": 98, "cutTeam": "X", "cutGp": 0, "cutPts": 0},
        ],
    }
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 1, "Contents": [{"Key": key}]},
        {"Bucket": BUCKET, "Prefix": key, "MaxKeys": 1},
    )
    stubber.add_response(
        "get_object",
        {"Body": _BytesReader(json.dumps(old_series).encode())},
        {"Bucket": BUCKET, "Key": key},
    )
    club_schedule = {"games": [{"gameType": 2, "gameDate": "2026-10-01"}]}
    current = _std_payload(_std("TBL", 1, 0), _std("TOR", 2, 2, wild_seq=2))
    manifest = _manifest()
    with stubber:
        summary = history.run_series_phase(
            s3=s3,
            put=put,
            bucket=BUCKET,
            prefix="data/kiekkokeskus/",
            run_date=date(2026, 10, 1),
            data_date=date(2026, 10, 1),
            season="20262027",
            now_iso="2026-10-01T14:00:00Z",
            bodies={"club-schedule": club_schedule, "standings": current},
            outputs={"bolts": {"a": 1}},
            manifest=manifest,
            fetch_fn=_make_fetch_fn({}),
        )
    # 0 gap fetches, 1 point (today), stored discarded.
    assert summary == {"gapFilled": 0, "points": 1}
    series_write = [c for c in put.calls if c[0] == key][0]
    series_body = json.loads(series_write[1])
    assert series_body["season"] == "20262027"
    assert [p["date"] for p in series_body["points"]] == ["2026-10-01"]
