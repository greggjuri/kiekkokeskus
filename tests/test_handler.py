"""Handler orchestration tests. Preserves init-02 guards and adds PRP-03 flow coverage."""

from __future__ import annotations

import gzip
import json
import pathlib
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
from botocore.stub import Stubber

from kiekkokeskus import __version__
from kiekkokeskus import handler as handler_mod
from kiekkokeskus.handler import handler

FX = pathlib.Path(__file__).parent / "fixtures"


class FakePut:
    """5-arg PutObject matching archive.PutObject."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes, str, str, str | None]] = []

    def __call__(
        self,
        key: str,
        body: bytes,
        content_type: str,
        cache_control: str,
        content_encoding: str | None,
    ) -> None:
        self.calls.append((key, body, content_type, cache_control, content_encoding))


FIXED_NOW = datetime(2026, 10, 3, 14, 0, 12, tzinfo=UTC)


def _load_fixture(name: str) -> bytes:
    return gzip.decompress((FX / name).read_bytes())


class FakeFetchResult:
    def __init__(self, body: bytes, url: str, status: int = 200, attempts: int = 1) -> None:
        self.body = body
        self.url = url
        self.final_url = url
        self.status = status
        self.attempts = attempts
        self.headers = {}


def _make_fetch(mapping: dict[str, bytes | Exception], default: bytes | None = None):
    """URL → body (or Exception). Partial-match on substring; longest key wins."""
    ordered = sorted(mapping.items(), key=lambda kv: len(kv[0]), reverse=True)

    def fetch_fn(url: str, **_: Any) -> FakeFetchResult:
        for u, v in ordered:
            if u in url:
                if isinstance(v, Exception):
                    raise v
                return FakeFetchResult(v, url)
        if default is not None:
            return FakeFetchResult(default, url)
        raise AssertionError(f"no fake for url: {url}")

    return fetch_fn


def _s3_series_absent() -> tuple[Any, Stubber]:
    """A stubbed S3 client that reports `history/.../series.json` absent (KeyCount: 0)."""
    client = boto3.client("s3", region_name="us-east-1")
    stubber = Stubber(client)
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 0, "Contents": []},
        expected_params=None,  # match any list_objects_v2 call
    )
    return client, stubber


# Minimal club-schedule stub where the series phase can find a first game date equal to the
# test's data_date (so plan_gap returns [] — no extra gap fetches needed).
_CLUB_SCHEDULE_STUB_2026_10_01 = json.dumps(
    {"games": [{"gameType": 2, "gameDate": "2026-10-01"}]}
).encode()


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BUCKET", "jurigregg-static-site")
    monkeypatch.setenv("PREFIX", "data/kiekkokeskus/")


# --- init-02 guards preserved -----------------------------------------------


def test_force_error_still_raises_before_any_put() -> None:
    put = FakePut()
    with pytest.raises(RuntimeError, match="forced error"):
        handler(
            {"forceError": True},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=lambda *_a, **_k: None,
        )
    assert put.calls == []


def test_default_now_path_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guards against the `_now_default()` parens bug: default-callable path must execute."""
    # Smoke: inject fetch to short-circuit, don't inject now → exercises default callable
    put = FakePut()
    with pytest.raises(RuntimeError):
        # Season will be unresolved on empty schedule+standings → raises after manifest write
        handler(
            {"date": "2026-10-03"},
            None,
            put=put,
            fetch_fn=_make_fetch(
                {"schedule": b'{"gameWeek":[]}', "standings": b'{"standings":[]}'}
            ),
        )
    # manifest exists with proper ISO-8601 generatedAt-style strings in startedAt
    manifest_calls = [c for c in put.calls if c[0].endswith("_manifest.json")]
    assert manifest_calls, "manifest must be written on failure"
    manifest = json.loads(manifest_calls[0][1])
    assert manifest["startedAt"].endswith("Z")


# --- happy-path: real fixtures end-to-end -----------------------------------


def test_happy_path_writes_raw_manifest_and_health() -> None:
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    box_body = _load_fixture("boxscore__2026020010__2026-10-03.json.gz")
    skaters_body = _load_fixture("skater-bios-FIN__20262027__p0__2026-10-03.json.gz")
    goalies_body = _load_fixture("goalie-bios-FIN__20262027__p0__2026-10-03.json.gz")
    # Stand-ins for club-stats (not tested here, just need valid payloads)
    stub = b'{"ok": true, "games": []}'
    # Club-schedule stub needs a real reg-season game so the series phase can derive
    # first_game_date == 2026-10-01 (equals data_date → plan_gap returns []).
    cs_stub = _CLUB_SCHEDULE_STUB_2026_10_01

    put = FakePut()
    # 2026-10-01 schedule has 8 completed reg-season games; stub boxscores for all of them.
    # The specific body for the Tolvanen game (2026020010) is checked below.
    fetch_fn = _make_fetch(
        {
            "schedule/2026-10-01": sched_body,
            "standings/2026-10-01": st_body,
            "club-schedule-season/TBL": cs_stub,
            "club-stats/TBL/": stub,
            # Fan-out stub: catches club-stats/{team}/{season}/2 for every Finn team (init-05)
            "club-stats/": stub,
            "gamecenter/2026020010/boxscore": box_body,
            "gamecenter/": b'{"ok": true}',  # catches the other 7 boxscores
            "skater/bios": skaters_body,
            "goalie/bios": goalies_body,
            # stats REST (PRP-04 Step 2) — stubs; builder covered by later tests
            "skater/summary": b'{"data":[],"total":0}',
            "skater/realtime": b'{"data":[],"total":0}',
            "skater/faceoffpercentages": b'{"data":[],"total":0}',
            "team/summary": b'{"data":[],"total":0}',
            # FIN stats REST + rookie filter (init-05). Match on the gameTypeId+FIN substring
            # which is present in stats REST FIN URLs but NOT in bios URLs.
            "goalie/summary": b'{"data":[],"total":0}',
        }
    )

    s3, stubber = _s3_series_absent()
    with stubber:
        result = handler(
            {"date": "2026-10-01", "source": "scheduled"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )
    assert result["status"] == "ok"

    # Every raw key under raw/{runDate}/ except bolts.json, leijonat.json, _health.json, +
    # the ADR-042 series writes (series.json under history/{season}/ and the two snapshots
    # under history/{dataDate}/).
    keys = [c[0] for c in put.calls]
    assert all(k.startswith("data/kiekkokeskus/") for k in keys)
    non_raw = [k for k in keys if not k.startswith("data/kiekkokeskus/raw/")]
    assert sorted(set(non_raw)) == sorted(
        [
            "data/kiekkokeskus/bolts.json",
            "data/kiekkokeskus/leijonat.json",
            "data/kiekkokeskus/_health.json",
            "data/kiekkokeskus/history/20262027/series.json",
            "data/kiekkokeskus/history/2026-10-01/bolts.json",
            "data/kiekkokeskus/history/2026-10-01/leijonat.json",
        ]
    )
    # Build outputs land before series + snapshots, which land before _health.json.
    bolts_i = keys.index("data/kiekkokeskus/bolts.json")
    leij_i = keys.index("data/kiekkokeskus/leijonat.json")
    series_i = keys.index("data/kiekkokeskus/history/20262027/series.json")
    health_i = keys.index("data/kiekkokeskus/_health.json")
    assert bolts_i < series_i
    assert leij_i < series_i
    assert series_i < health_i

    # 2 (schedule+standings) + 2 (TBL club) + 8 (boxscores) + 2 (bios) + 4 (TBL stats REST)
    # + 4 (FIN stats REST) + 2 (FIN rookies) + 18 (club-stats fan-out, 18 non-TBL Finn teams) = 42
    raw_keys = [
        k
        for k in keys
        if k.startswith("data/kiekkokeskus/raw/") and not k.endswith("_manifest.json")
    ]
    assert len(raw_keys) == 42
    assert any(k.endswith("schedule__2026-10-01.json.gz") for k in raw_keys)
    assert any(k.endswith("standings__2026-10-01.json.gz") for k in raw_keys)
    assert any("boxscore__2026020010" in k for k in raw_keys)
    assert sum(1 for k in raw_keys if "boxscore__" in k) == 8
    assert any("skater-summary-TBL" in k for k in raw_keys)
    assert any("skater-realtime-TBL" in k for k in raw_keys)
    assert any("skater-faceoff-TBL" in k for k in raw_keys)
    assert any("team-summary" in k for k in raw_keys)
    # FIN endpoints (init-05)
    assert any("skater-summary-FIN" in k for k in raw_keys)
    assert any("skater-realtime-FIN" in k for k in raw_keys)
    assert any("skater-faceoff-FIN" in k for k in raw_keys)
    assert any("goalie-summary-FIN" in k for k in raw_keys)
    assert any("skater-rookies-FIN" in k for k in raw_keys)
    assert any("goalie-rookies-FIN" in k for k in raw_keys)
    # Fan-out: 19 club-stats (TBL + 18 non-TBL Finn teams)
    assert sum(1 for k in raw_keys if "club-stats-" in k and "stats-TBL" not in k) == 18
    # Ordering (Fix 3): bios fetches complete before any non-TBL fan-out club-stats fetch
    last_bios_i = max(i for i, k in enumerate(raw_keys) if "-bios-FIN" in k)
    first_fanout_i = min(
        (i for i, k in enumerate(raw_keys) if "club-stats-" in k and "stats-TBL" not in k),
        default=len(raw_keys),
    )
    assert first_fanout_i > last_bios_i, (
        "fan-out fetches must come after bios (needs currentTeamAbbrev)"
    )

    # Raw objects are gzipped and advertise it
    sched_call = next(c for c in put.calls if c[0].endswith("schedule__2026-10-01.json.gz"))
    assert sched_call[4] == "gzip"
    assert gzip.decompress(sched_call[1]) == sched_body

    # Manifest written TWICE: main-phase write + ADR-032 overwrite after series phase so
    # gap-fetch rows (there are none on this test, but the overwrite still runs) land in the
    # audit trail. The final key is identical; check the last write.
    manifest_calls = [c for c in put.calls if c[0].endswith("_manifest.json")]
    assert len(manifest_calls) == 2
    manifest = json.loads(manifest_calls[-1][1])
    assert manifest["schemaVersion"] == 1
    assert manifest["season"] == "20262027"
    assert manifest["trigger"] == "schedule"
    assert manifest["dataDate"] == "2026-10-01"
    assert all(r["error"] is None for r in manifest["requests"])
    assert all(r["status"] == 200 for r in manifest["requests"])

    # Health has dataDate + rawCount + built, schemaVersion stays 1
    health_call = next(c for c in put.calls if c[0].endswith("_health.json"))
    health = json.loads(health_call[1])
    assert health["schemaVersion"] == 1
    assert health["trigger"] == "schedule"
    assert health["dataDate"] == "2026-10-01"
    assert health["rawCount"] == 42
    assert health["version"] == __version__
    assert health["built"] == ["bolts", "leijonat"]

    # bolts.json has correct envelope + cache header
    bolts_call = next(c for c in put.calls if c[0].endswith("bolts.json"))
    _, bolts_body, bolts_ctype, bolts_cache, bolts_enc = bolts_call
    assert bolts_ctype == "application/json"
    assert "max-age=300" in bolts_cache
    assert bolts_enc is None
    bolts = json.loads(bolts_body)
    assert bolts["schemaVersion"] == 1
    assert bolts["dataDate"] == "2026-10-01"
    assert bolts["season"] == "20262027"


# --- season fallback via standings (ADR-033) --------------------------------


def test_season_fallback_via_standings_when_schedule_empty_for_data_date() -> None:
    """Schedule has an entry for data_date but no games — fall back to standings."""
    # Craft a schedule payload where gameWeek has data_date with empty games
    sched_payload = {
        "gameWeek": [
            {"date": "2026-10-01", "games": []},
            {"date": "2026-10-02", "games": []},
        ]
    }
    sched_body = json.dumps(sched_payload).encode()
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    stub = b'{"ok": true}'
    cs_stub = _CLUB_SCHEDULE_STUB_2026_10_01

    put = FakePut()
    fetch_fn = _make_fetch(
        {
            "schedule/2026-10-01": sched_body,
            "standings/2026-10-01": st_body,
            "club-schedule-season/TBL": cs_stub,
            "club-stats/TBL": stub,
            "skater/bios": b'{"data":[],"total":0}',
            "goalie/bios": b'{"data":[],"total":0}',
            "skater/summary": b'{"data":[],"total":0}',
            "skater/realtime": b'{"data":[],"total":0}',
            "skater/faceoffpercentages": b'{"data":[],"total":0}',
            "team/summary": b'{"data":[],"total":0}',
            "goalie/summary": b'{"data":[],"total":0}',
        }
    )
    s3, stubber = _s3_series_absent()
    with stubber:
        result = handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )
    assert result["status"] == "ok"

    manifest = next(json.loads(c[1]) for c in put.calls if c[0].endswith("_manifest.json"))
    assert manifest["season"] == "20262027"  # from standings
    assert manifest["requests"][0]["slug"] == "schedule__2026-10-01"
    assert manifest["requests"][1]["slug"] == "standings__2026-10-01"


# --- both-missing: schedule+standings yield no season -----------------------


def test_both_missing_writes_manifest_with_null_season_and_no_health() -> None:
    sched_body = json.dumps({"gameWeek": []}).encode()
    st_body = json.dumps({"standings": []}).encode()
    put = FakePut()
    fetch_fn = _make_fetch({"schedule": sched_body, "standings": st_body})

    with pytest.raises(RuntimeError, match="season"):
        handler({"date": "2026-10-01"}, None, put=put, now=lambda: FIXED_NOW, fetch_fn=fetch_fn)

    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/_health.json" not in keys  # health NOT written
    manifest_calls = [c for c in put.calls if c[0].endswith("_manifest.json")]
    assert len(manifest_calls) == 1
    manifest = json.loads(manifest_calls[0][1])
    assert manifest["season"] is None
    assert any("season" in (r["error"] or "") for r in manifest["requests"])


# --- fetch error on a required endpoint -------------------------------------


def test_fetch_failure_records_error_and_prevents_health() -> None:
    """A standings fetch error after season is known: run still fails loudly, no _health."""
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    put = FakePut()
    fetch_fn = _make_fetch(
        {
            "schedule/2026-10-01": sched_body,
            "standings/2026-10-01": RuntimeError("gave up after 3 attempts"),
            "club-schedule-season/TBL": b'{"ok":true}',
            "club-stats/TBL": b'{"ok":true}',
            "boxscore/2026020010": b'{"ok":true}',
            "gamecenter/2026020010": b'{"ok":true}',
            "skater/bios": b'{"data":[],"total":0}',
            "goalie/bios": b'{"data":[],"total":0}',
            "skater/summary": b'{"data":[],"total":0}',
            "skater/realtime": b'{"data":[],"total":0}',
            "skater/faceoffpercentages": b'{"data":[],"total":0}',
            "team/summary": b'{"data":[],"total":0}',
            "goalie/summary": b'{"data":[],"total":0}',
        }
    )
    with pytest.raises(RuntimeError, match="errored requests"):
        handler({"date": "2026-10-01"}, None, put=put, now=lambda: FIXED_NOW, fetch_fn=fetch_fn)

    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/_health.json" not in keys
    assert "data/kiekkokeskus/bolts.json" not in keys  # build phase skipped on fetch error
    manifest = next(json.loads(c[1]) for c in put.calls if c[0].endswith("_manifest.json"))
    standings_row = next(r for r in manifest["requests"] if r["slug"] == "standings__2026-10-01")
    assert standings_row["error"] == "gave up after 3 attempts"
    assert standings_row["bytes"] == 0


# --- raw-before-parse (ADR-006) ---------------------------------------------


def test_raw_schedule_stored_even_if_parser_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")

    def exploding_extract(*_a, **_k):
        raise ValueError("boom in parse.schedule")

    monkeypatch.setattr(handler_mod.sched_parse, "extract", exploding_extract)
    put = FakePut()
    fetch_fn = _make_fetch({"schedule/2026-10-01": sched_body})
    with pytest.raises(ValueError, match="boom"):
        handler({"date": "2026-10-01"}, None, put=put, now=lambda: FIXED_NOW, fetch_fn=fetch_fn)

    # The schedule raw object was already stored before the parser was called.
    raw_sched = [c for c in put.calls if c[0].endswith("schedule__2026-10-01.json.gz")]
    assert len(raw_sched) == 1
    assert gzip.decompress(raw_sched[0][1]) == sched_body


# --- two independent builders (init-05) -------------------------------------

_HAPPY_FETCH_STUBS = {
    "club-schedule-season/TBL": b'{"ok": true, "games": []}',
    "club-stats/TBL/": b'{"ok": true, "games": []}',
    "club-stats/": b'{"ok": true, "games": []}',
    "gamecenter/": b'{"ok": true}',
    "skater/bios": b'{"data":[],"total":0}',
    "goalie/bios": b'{"data":[],"total":0}',
    "skater/summary": b'{"data":[],"total":0}',
    "skater/realtime": b'{"data":[],"total":0}',
    "skater/faceoffpercentages": b'{"data":[],"total":0}',
    "team/summary": b'{"data":[],"total":0}',
    "goalie/summary": b'{"data":[],"total":0}',
}


def _two_builder_fetch_fn():
    sched = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    mapping = {
        "schedule/2026-10-01": sched,
        "standings/2026-10-01": st,
        **_HAPPY_FETCH_STUBS,
    }
    return _make_fetch(mapping)


def test_bolts_fails_leijonat_succeeds_writes_leijonat_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-037: a bolts failure must not freeze leijonat; no health; raises after."""

    def exploding(**_kwargs):
        raise ValueError("boom in bolts")

    monkeypatch.setattr(handler_mod.build_phase.build_bolts, "build", exploding)

    put = FakePut()
    with pytest.raises(RuntimeError, match="builder.*failed.*bolts"):
        handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=_two_builder_fetch_fn(),
        )
    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/bolts.json" not in keys
    assert "data/kiekkokeskus/leijonat.json" in keys
    assert "data/kiekkokeskus/_health.json" not in keys


def test_leijonat_fails_bolts_succeeds_writes_bolts_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mirror: a leijonat failure must not freeze bolts."""

    def exploding(**_kwargs):
        raise ValueError("boom in leijonat")

    monkeypatch.setattr(handler_mod.build_phase.build_leijonat, "build", exploding)

    put = FakePut()
    with pytest.raises(RuntimeError, match="builder.*failed.*leijonat"):
        handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=_two_builder_fetch_fn(),
        )
    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/bolts.json" in keys
    assert "data/kiekkokeskus/leijonat.json" not in keys
    assert "data/kiekkokeskus/_health.json" not in keys


def test_both_builders_fail_neither_written_no_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def exploding(**_kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(handler_mod.build_phase.build_bolts, "build", exploding)
    monkeypatch.setattr(handler_mod.build_phase.build_leijonat, "build", exploding)

    put = FakePut()
    with pytest.raises(RuntimeError, match="builder.*failed"):
        handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=_two_builder_fetch_fn(),
        )
    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/bolts.json" not in keys
    assert "data/kiekkokeskus/leijonat.json" not in keys
    assert "data/kiekkokeskus/_health.json" not in keys
    # Manifest still written (fetches all succeeded)
    assert any(k.endswith("_manifest.json") for k in keys)


def test_stats_rest_page_overlap_marks_manifest_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR-044 cross-page dedupe: same playerId on page 0 and page 1 → StatsRestPageOverlap.

    Supersedes the ADR-035 StatsRestTruncated guard — the new pagination helper will issue
    additional page fetches on `total > len(merged)`, and if the server still returns
    overlapping rows (e.g. live data shifting mid-run), that's a hard error.
    """
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    stub = b'{"ok": true, "games": []}'
    # Pathological skater/summary: single row repeated on every page fetch while total=999.
    repeated = b'{"data":[{"playerId":1}],"total":999}'

    put = FakePut()
    fetch_fn = _make_fetch(
        {
            "schedule/2026-10-01": sched_body,
            "standings/2026-10-01": st_body,
            "club-schedule-season/TBL": stub,
            "club-stats/TBL": stub,
            "gamecenter/": b'{"ok": true}',
            "skater/bios": b'{"data":[],"total":0}',
            "goalie/bios": b'{"data":[],"total":0}',
            "skater/summary": repeated,
            "skater/realtime": b'{"data":[],"total":0}',
            "skater/faceoffpercentages": b'{"data":[],"total":0}',
            "team/summary": b'{"data":[],"total":0}',
            "goalie/summary": b'{"data":[],"total":0}',
        }
    )
    with pytest.raises(RuntimeError, match="errored requests"):
        handler({"date": "2026-10-01"}, None, put=put, now=lambda: FIXED_NOW, fetch_fn=fetch_fn)

    manifest = next(json.loads(c[1]) for c in put.calls if c[0].endswith("_manifest.json"))
    # Three reports share the `skater/summary` path (TBL, FIN, FIN-rookies) and all three
    # hit the pathological stub → each one records an overlap on its page 1 fetch.
    overlap_rows = [
        r for r in manifest["requests"] if r.get("error") and "StatsRestPageOverlap" in r["error"]
    ]
    assert len(overlap_rows) >= 1
    tbl_overlap = next(r for r in overlap_rows if r["slug"] == "skater-summary-TBL__20262027__p1")
    assert "playerId=1" in tbl_overlap["error"]

    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/bolts.json" not in keys
    assert "data/kiekkokeskus/_health.json" not in keys


# --- init-09 (ADR-042) series phase ----------------------------------------


def _happy_fetch_fn(sched_body: bytes, st_body: bytes, box_body: bytes) -> Any:
    """Shared fetch stub used by the init-09 series-phase handler tests."""
    stub = b'{"ok": true, "games": []}'
    return _make_fetch(
        {
            "schedule/2026-10-01": sched_body,
            "standings/2026-10-01": st_body,
            "club-schedule-season/TBL": _CLUB_SCHEDULE_STUB_2026_10_01,
            "club-stats/TBL/": stub,
            "club-stats/": stub,
            "gamecenter/2026020010/boxscore": box_body,
            "gamecenter/": b'{"ok": true}',
            "skater/bios": b'{"data":[],"total":0}',
            "goalie/bios": b'{"data":[],"total":0}',
            "skater/summary": b'{"data":[],"total":0}',
            "skater/realtime": b'{"data":[],"total":0}',
            "skater/faceoffpercentages": b'{"data":[],"total":0}',
            "team/summary": b'{"data":[],"total":0}',
            "goalie/summary": b'{"data":[],"total":0}',
        }
    )


def test_series_phase_list_access_denied_fails_run_and_rewrites_manifest() -> None:
    """ADR-042: AccessDenied on list_objects_v2 raises; manifest still rewritten by `finally`."""
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    box_body = _load_fixture("boxscore__2026020010__2026-10-03.json.gz")
    put = FakePut()
    fetch_fn = _happy_fetch_fn(sched_body, st_body, box_body)

    s3 = boto3.client("s3", region_name="us-east-1")
    stubber = Stubber(s3)
    stubber.add_client_error(
        "list_objects_v2",
        service_error_code="AccessDenied",
        service_message="Access Denied",
        http_status_code=403,
    )
    with stubber, pytest.raises(Exception) as excinfo:
        handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )
    assert "AccessDenied" in str(excinfo.value)

    # Health NOT written (series raised before _write_health).
    keys = [c[0] for c in put.calls]
    assert "data/kiekkokeskus/_health.json" not in keys
    # No series or snapshot writes.
    assert "data/kiekkokeskus/history/20262027/series.json" not in keys
    assert not any("history/2026-10-01/" in k for k in keys)
    # Manifest STILL written twice (main phase + finally overwrite).
    manifest_calls = [c for c in put.calls if c[0].endswith("_manifest.json")]
    assert len(manifest_calls) == 2


def test_series_phase_stored_merged_when_list_matches_exact_key() -> None:
    """When series.json exists, read_series returns it and the series merges with today."""
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    box_body = _load_fixture("boxscore__2026020010__2026-10-03.json.gz")
    put = FakePut()
    fetch_fn = _happy_fetch_fn(sched_body, st_body, box_body)

    # Pretend the stored series already has 2026-10-01 (an impossible scenario — stored last
    # date equal to data_date — but it exercises the merge code path and the same-day
    # idempotency rule: today's point replaces, length unchanged).
    stored = {
        "schemaVersion": 1,
        "season": "20262027",
        "team": "TBL",
        "points": [
            {"date": "2026-10-01", "gp": 0, "pts": 0, "cutTeam": "X", "cutGp": 9, "cutPts": 9}
        ],
    }
    key = "data/kiekkokeskus/history/20262027/series.json"

    class _BytesReader:
        def __init__(self, data: bytes) -> None:
            self._data = data

        def read(self) -> bytes:
            return self._data

    s3 = boto3.client("s3", region_name="us-east-1")
    stubber = Stubber(s3)
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 1, "Contents": [{"Key": key}]},
    )
    stubber.add_response(
        "get_object",
        {"Body": _BytesReader(json.dumps(stored).encode())},
    )
    with stubber:
        result = handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )
    assert result["status"] == "ok"

    series_write = next(c for c in put.calls if c[0] == key)
    series_body = json.loads(series_write[1])
    # Length unchanged (1 point); replaced with today's values.
    assert len(series_body["points"]) == 1
    assert series_body["points"][0]["cutTeam"] != "X"  # today's data wins


def test_series_phase_prefix_hit_on_bak_treated_as_absent() -> None:
    """A list hit on `.../series.json.bak` must NOT fetch via get_object (exact-key rule)."""
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    box_body = _load_fixture("boxscore__2026020010__2026-10-03.json.gz")
    put = FakePut()
    fetch_fn = _happy_fetch_fn(sched_body, st_body, box_body)

    key = "data/kiekkokeskus/history/20262027/series.json"
    s3 = boto3.client("s3", region_name="us-east-1")
    stubber = Stubber(s3)
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 1, "Contents": [{"Key": f"{key}.bak"}]},
    )
    # No get_object stubbed — Stubber would raise if the handler called it.
    with stubber:
        result = handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )
    assert result["status"] == "ok"
    # Series.json still written — built from scratch.
    assert any(c[0] == key for c in put.calls)


# --- init-11 (ADR-044) paging + 400 body ------------------------------------


def test_stats_rest_pagination_with_total_150(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR-044: a report with total=150 triggers a page-1 fetch and merges to 150 rows."""
    import json as _json

    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    stub = _CLUB_SCHEDULE_STUB_2026_10_01

    # Page 0: 100 rows + total=150. Page 1: 50 different rows + total=150.
    # Use playerId that doesn't overlap between pages so dedupe passes.
    p0_rows = [{"playerId": pid} for pid in range(1, 101)]
    p1_rows = [{"playerId": pid} for pid in range(101, 151)]
    page0 = _json.dumps({"data": p0_rows, "total": 150}).encode()
    page1 = _json.dumps({"data": p1_rows, "total": 150}).encode()

    # Minimal fetch fake that returns page 0 vs page 1 based on start=100 in URL.
    def fetch_fn(url: str, **_: Any) -> FakeFetchResult:
        if "schedule/2026-10-01" in url:
            return FakeFetchResult(sched_body, url)
        if "standings/2026-10-01" in url:
            return FakeFetchResult(st_body, url)
        if "club-schedule-season/TBL" in url:
            return FakeFetchResult(stub, url)
        if "club-stats/TBL" in url or "club-stats/" in url:
            return FakeFetchResult(b'{"ok": true}', url)
        if "gamecenter/" in url:
            return FakeFetchResult(b'{"ok": true}', url)
        if "/skater/summary" in url and "franchiseId=31" in url:
            body = page1 if "start=100" in url else page0
            return FakeFetchResult(body, url)
        # Everything else (FIN, bios, other reports): empty.
        return FakeFetchResult(b'{"data":[],"total":0}', url)

    put = FakePut()
    s3, stubber = _s3_series_absent()
    with stubber:
        handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )

    # Two raw gz writes for skater-summary-TBL: p0 and p1 (slug has __p1 suffix).
    raw_slugs = [
        c[0].split("/")[-1].removesuffix(".json.gz")
        for c in put.calls
        if "/raw/" in c[0] and "skater-summary-TBL" in c[0]
    ]
    assert "skater-summary-TBL__20262027" in raw_slugs
    assert "skater-summary-TBL__20262027__p1" in raw_slugs

    # bolts.json was built, so the merged payload (150 rows) made it through to the builder.
    assert any(c[0] == "data/kiekkokeskus/bolts.json" for c in put.calls)


def test_stats_rest_400_body_in_manifest_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR-044: a 400 from stats REST carries the body text into the manifest error."""
    sched_body = _load_fixture("schedule__2026-10-01__2026-10-03.json.gz")
    st_body = _load_fixture("standings__2026-10-01__2026-10-03.json.gz")
    stub = _CLUB_SCHEDULE_STUB_2026_10_01

    from kiekkokeskus.nhl import FetchError

    def fetch_fn(url: str, **_: Any) -> FakeFetchResult:
        if "schedule/2026-10-01" in url:
            return FakeFetchResult(sched_body, url)
        if "standings/2026-10-01" in url:
            return FakeFetchResult(st_body, url)
        if "club-schedule-season/TBL" in url:
            return FakeFetchResult(stub, url)
        if "club-stats/TBL" in url or "club-stats/" in url:
            return FakeFetchResult(b'{"ok": true}', url)
        if "gamecenter/" in url:
            return FakeFetchResult(b'{"ok": true}', url)
        if "/skater/summary" in url and "franchiseId=31" in url:
            # First stats REST call: raise FetchError carrying the 400 body.
            raise FetchError(
                "non-retryable 400 for https://... "
                'body=\'{"message":"Unsupported request (TEAM)"}\''
            )
        return FakeFetchResult(b'{"data":[],"total":0}', url)

    put = FakePut()
    s3, stubber = _s3_series_absent()
    with stubber, pytest.raises(RuntimeError, match="errored requests"):
        handler(
            {"date": "2026-10-01"},
            None,
            put=put,
            now=lambda: FIXED_NOW,
            fetch_fn=fetch_fn,
            s3=s3,
        )

    manifest = next(json.loads(c[1]) for c in put.calls if c[0].endswith("_manifest.json"))
    errored = [r for r in manifest["requests"] if r.get("error")]
    assert any("Unsupported request (TEAM)" in r["error"] for r in errored)
