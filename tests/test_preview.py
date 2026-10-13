"""Preview-server unit tests. Pure helpers and a short-lived server on 127.0.0.1 for
Cache-Control coverage. ADR-003 holds: no external network calls."""

from __future__ import annotations

import argparse
import contextlib
import json
import pathlib
import socketserver
import threading
import urllib.request
from collections.abc import Iterator

import preview
import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent


# --- resolve_data_path ---


def test_resolve_data_path_maps_bolts():
    out = preview.resolve_data_path(REPO / "tests" / "golden", "/data/kiekkokeskus/bolts.json")
    assert out == REPO / "tests" / "golden" / "bolts.json"


def test_resolve_data_path_maps_leijonat():
    out = preview.resolve_data_path(REPO / "tests" / "golden", "/data/kiekkokeskus/leijonat.json")
    assert out == REPO / "tests" / "golden" / "leijonat.json"


def test_resolve_data_path_unknown_file_returns_none():
    out = preview.resolve_data_path(REPO / "tests" / "golden", "/data/kiekkokeskus/other.json")
    assert out is None


def test_resolve_data_path_outside_prefix_returns_none():
    out = preview.resolve_data_path(REPO / "tests" / "golden", "/kiekkokeskus/kk.css")
    assert out is None


def test_resolve_data_path_history_series():
    out = preview.resolve_data_path(
        REPO / "tests" / "golden",
        "/data/kiekkokeskus/history/20262027/series.json",
    )
    assert out == REPO / "tests" / "golden" / "history" / "20262027" / "series.json"


def test_resolve_data_path_history_bad_season_returns_none():
    """Season must be exactly 8 digits — no path traversal."""
    for bad in ("..", "../..", "2026", "abcdefgh", "202620271"):
        out = preview.resolve_data_path(
            REPO / "tests" / "golden",
            f"/data/kiekkokeskus/history/{bad}/series.json",
        )
        assert out is None, f"should reject season={bad!r}"


def test_resolve_data_path_history_bad_file_returns_none():
    out = preview.resolve_data_path(
        REPO / "tests" / "golden",
        "/data/kiekkokeskus/history/20262027/bolts.json",
    )
    assert out is None


def test_resolve_data_path_history_too_many_segments_returns_none():
    out = preview.resolve_data_path(
        REPO / "tests" / "golden",
        "/data/kiekkokeskus/history/20262027/extra/series.json",
    )
    assert out is None


def test_resolve_data_path_honors_data_dir_override(tmp_path: pathlib.Path):
    out = preview.resolve_data_path(tmp_path, "/data/kiekkokeskus/bolts.json")
    assert out == tmp_path / "bolts.json"


# --- transform ---


@pytest.fixture
def sample_bolts() -> bytes:
    payload = {
        "schemaVersion": 1,
        "generatedAt": "2026-10-09T14:00:12Z",
        "dataDate": "2026-10-09",
        "season": "20262027",
        "skaters": [],
    }
    return json.dumps(payload).encode("utf-8")


def test_transform_passthrough_without_flags(sample_bolts: bytes):
    out = preview.transform("bolts.json", sample_bolts, fresh=False, break_=None)
    assert out == sample_bolts


def test_transform_fresh_rewrites_generatedAt(sample_bolts: bytes):
    frozen = "2027-01-01T00:00:00Z"
    out = preview.transform("bolts.json", sample_bolts, fresh=True, break_=None, now_iso=frozen)
    payload = json.loads(out)
    assert payload["generatedAt"] == frozen
    assert payload["schemaVersion"] == 1


def test_transform_break_sets_schemaVersion_999_only_for_named_file(sample_bolts: bytes):
    out = preview.transform("bolts.json", sample_bolts, fresh=False, break_="bolts")
    assert json.loads(out)["schemaVersion"] == 999
    # leijonat untouched when --break bolts
    leijonat = preview.transform("leijonat.json", sample_bolts, fresh=False, break_="bolts")
    assert json.loads(leijonat) == json.loads(sample_bolts)


def test_transform_fresh_and_break_together(sample_bolts: bytes):
    frozen = "2027-01-01T00:00:00Z"
    out = preview.transform("bolts.json", sample_bolts, fresh=True, break_="bolts", now_iso=frozen)
    payload = json.loads(out)
    assert payload["schemaVersion"] == 999
    assert payload["generatedAt"] == frozen


@pytest.fixture
def sample_series() -> bytes:
    payload = {
        "schemaVersion": 1,
        "generatedAt": "2026-10-12T14:00:00Z",
        "season": "20262027",
        "team": "TBL",
        "points": [
            {"date": "2026-10-01", "gp": 1, "pts": 0, "cutTeam": "TOR", "cutGp": 2, "cutPts": 2},
        ],
    }
    return json.dumps(payload).encode("utf-8")


def test_transform_break_series_swaps_schema_version(sample_series: bytes):
    out = preview.transform("series.json", sample_series, fresh=False, break_="series")
    assert json.loads(out)["schemaVersion"] == 999


def test_transform_break_series_does_not_affect_other_files(sample_series: bytes):
    out = preview.transform("series.json", sample_series, fresh=False, break_="bolts")
    assert json.loads(out) == json.loads(sample_series)


# --- arg parsing ---


def test_parse_args_defaults():
    args = preview._parse_args([])
    assert args.port == 8006
    assert args.fresh is False
    assert args.break_ is None


def test_parse_args_break_choices():
    assert preview._parse_args(["--break", "bolts"]).break_ == "bolts"
    assert preview._parse_args(["--break", "leijonat"]).break_ == "leijonat"
    assert preview._parse_args(["--break", "series"]).break_ == "series"
    with pytest.raises(SystemExit):
        preview._parse_args(["--break", "other"])


def test_parse_args_data_override(tmp_path: pathlib.Path):
    args = preview._parse_args(["--data", str(tmp_path)])
    assert args.data == tmp_path


# --- live server: Cache-Control: no-store on every response ---


@contextlib.contextmanager
def _running_server(data_dir: pathlib.Path) -> Iterator[int]:
    args = argparse.Namespace(port=0, data=data_dir, fresh=False, break_=None)
    handler_cls = preview._make_handler(args)
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler_cls)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _get_headers(port: int, path: str) -> list[tuple[str, str]]:
    url = f"http://127.0.0.1:{port}{path}"
    with urllib.request.urlopen(url, timeout=5) as resp:
        return list(resp.headers.items())


def test_live_static_file_sends_single_no_store_header():
    with _running_server(REPO / "tests" / "golden") as port:
        headers = _get_headers(port, "/kiekkokeskus/kk.css")
    cache_control = [v for (k, v) in headers if k.lower() == "cache-control"]
    assert cache_control == ["no-store"]


def test_live_data_path_sends_single_no_store_header():
    with _running_server(REPO / "tests" / "golden") as port:
        headers = _get_headers(port, "/data/kiekkokeskus/bolts.json")
    cache_control = [v for (k, v) in headers if k.lower() == "cache-control"]
    assert cache_control == ["no-store"]


def test_live_series_path_serves_200_from_golden():
    with _running_server(REPO / "tests" / "golden") as port:
        url = f"http://127.0.0.1:{port}/data/kiekkokeskus/history/20262027/series.json"
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read()
    payload = json.loads(body)
    assert payload["schemaVersion"] == 1
    assert payload["season"] == "20262027"
    assert len(payload["points"]) >= 1
