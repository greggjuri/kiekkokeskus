"""Shape-parity check for the stats REST reports after the 2026-12-20 canonical-query
switch (ADR-044).

The Oct-10 fixtures remain the authoritative inputs for the builder goldens; Dec-20
fixtures are compared only for row-level key names + observed types. This is a direct
test of "the NHL didn't rename anything" — a `savePct` → `savePercentage` change would
fail here before it ever reaches a live deploy. Row counts can differ between captures
(FIN skater count varies with the season); we walk the union of keys per file so the
test is robust to row-count changes and per-row absent fields (ADR-015).
"""

from __future__ import annotations

import gzip
import json
import pathlib

import pytest

FIXTURES = pathlib.Path(__file__).parent / "fixtures"

PAIRS: list[tuple[str, str]] = [
    (
        "skater-summary-TBL__20262027__2026-10-09.json.gz",
        "skater-summary-TBL__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-realtime-TBL__20262027__2026-10-09.json.gz",
        "skater-realtime-TBL__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-faceoff-TBL__20262027__2026-10-09.json.gz",
        "skater-faceoff-TBL__20262027__2026-12-20.json.gz",
    ),
    (
        "team-summary__20262027__2026-10-09.json.gz",
        "team-summary__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-summary-FIN__20262027__2026-10-10.json.gz",
        "skater-summary-FIN__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-realtime-FIN__20262027__2026-10-10.json.gz",
        "skater-realtime-FIN__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-faceoff-FIN__20262027__2026-10-10.json.gz",
        "skater-faceoff-FIN__20262027__2026-12-20.json.gz",
    ),
    (
        "goalie-summary-FIN__20262027__2026-10-10.json.gz",
        "goalie-summary-FIN__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-rookies-FIN__20262027__2026-10-10.json.gz",
        "skater-rookies-FIN__20262027__2026-12-20.json.gz",
    ),
    (
        "goalie-rookies-FIN__20262027__2026-10-10.json.gz",
        "goalie-rookies-FIN__20262027__2026-12-20.json.gz",
    ),
    (
        "skater-bios-FIN__20262027__p0__2026-10-10.json.gz",
        "skater-bios-FIN__20262027__p0__2026-12-20.json.gz",
    ),
    (
        "goalie-bios-FIN__20262027__p0__2026-10-10.json.gz",
        "goalie-bios-FIN__20262027__p0__2026-12-20.json.gz",
    ),
]


def _load(name: str) -> dict:
    with gzip.open(FIXTURES / name) as fh:
        return json.load(fh)


def _row_shape(rows: list[dict]) -> dict[str, set[type]]:
    """Union of (key → set of observed value types, excluding None) across rows."""
    shape: dict[str, set[type]] = {}
    for row in rows:
        for k, v in row.items():
            if v is None:
                shape.setdefault(k, set())
                continue
            shape.setdefault(k, set()).add(type(v))
    return shape


# Fields the NHL dropped between Oct-10 and Dec-20 that no parser/builder consumes.
# Recorded as a payload fact in ADR-044; listed here so the shape-parity test stays
# green on the known drift without hiding future real renames. Add a row here only
# after confirming the dropped field is unused (grep src/ and tests/).
KNOWN_DROPPED_FIELDS: dict[str, set[str]] = {
    "skater/bios": {"currentTeamName"},
}


def _report_kind(new_name: str) -> str:
    """Map a fixture filename to its report path (for known-drift allowlist lookup)."""
    if new_name.startswith("skater-bios-FIN"):
        return "skater/bios"
    if new_name.startswith("goalie-bios-FIN"):
        return "goalie/bios"
    return new_name.split("__")[0]


@pytest.mark.parametrize("old_name,new_name", PAIRS, ids=[new.split("__")[0] for _, new in PAIRS])
def test_report_shape_unchanged(old_name: str, new_name: str) -> None:
    """Oct-10 vs Dec-20 fixture: same key set per row, same observed types per key."""
    old_rows = _load(old_name).get("data") or []
    new_rows = _load(new_name).get("data") or []
    # Either side empty → nothing to compare. goalie-rookies-FIN had 0 rows on Oct-10
    # (no FIN goalie rookie before Kokko's debut) and is a valid 1-row set on Dec-20.
    if not old_rows:
        pytest.skip(f"{old_name}: 0 rows, nothing to compare")
    if not new_rows:
        pytest.skip(f"{new_name}: 0 rows today, nothing to compare")

    old_shape = _row_shape(old_rows)
    new_shape = _row_shape(new_rows)

    allow_missing = KNOWN_DROPPED_FIELDS.get(_report_kind(new_name), set())
    missing = set(old_shape) - set(new_shape) - allow_missing
    added = set(new_shape) - set(old_shape)
    assert not missing, (
        f"{new_name}: unexpected key removals since Oct-10: {missing} "
        f"(allowlist: {allow_missing or '∅'})"
    )
    assert not added, f"{new_name}: keys added since Oct-10: {added}"

    for k in old_shape:
        if k in allow_missing:
            continue
        if not old_shape[k] or not new_shape[k]:
            # One side saw only None — no type info to compare.
            continue
        assert old_shape[k] == new_shape[k], (
            f"{new_name}: key {k!r} type mismatch — old {old_shape[k]} vs new {new_shape[k]}"
        )


def test_dec20_tbl_rows_all_have_tbl_abbrev() -> None:
    """ADR-044 verification: franchiseId=31 returned TBL-only rows on 2026-12-20.

    Guards the ADR-035 known issue — a Finn traded in mid-season could put a non-TBL
    row in a franchiseId=31 response (same posture as the teamAbbrevs="XYZ,TBL" case
    on nationality-filtered endpoints). This test catches it at fixture-capture time.
    """
    for name in [
        "skater-summary-TBL__20262027__2026-12-20.json.gz",
        "skater-realtime-TBL__20262027__2026-12-20.json.gz",
        "skater-faceoff-TBL__20262027__2026-12-20.json.gz",
    ]:
        data = _load(name).get("data") or []
        teams = {r.get("teamAbbrevs") for r in data}
        assert teams == {"TBL"}, f"{name}: teamAbbrevs set {teams} not {{'TBL'}}"
