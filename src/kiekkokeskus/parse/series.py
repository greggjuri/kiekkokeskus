"""Pure parser for one series point (ADR-042).

Reads a standings payload + the standings date + the team + the conference, returns one
point dict for `history/{season}/series.json`. No I/O, no clock.

Cut-line definition: the conference row with `wildcardSequence == 2`. Different from
ADR-036's `playoffLine` reference, which switches between wildcardSequence 2 and 3 depending
on whether Tampa is in. A chart needs one stable line (ADR-042).
"""

from __future__ import annotations

from typing import Any

from kiekkokeskus.parse import standings


def point_for_date(
    *,
    standings_payload: dict[str, Any],
    data_date: str,
    team: str = "TBL",
    conference: str = "E",
) -> dict[str, Any]:
    """Return one series point for the given standings date.

    - `gp`, `pts` come from the team row (required; raises if the team row is missing — same
      posture as `build_bolts._standing_section`, which treats a missing TBL row as a schema
      break).
    - `cutTeam`, `cutGp`, `cutPts` come from the conference row with `wildcardSequence == 2`.
      Defensive branch: if no row matches, all three are `None` (never observed in-season
      for 2026-27, but keeps the chart safe if the NHL ever ships a day without wildcard
      sequencing).
    - If the team itself has `wildcardSequence == 2`, `cutTeam == team` (honest; the page
      falls back to a single-line rendering).
    """
    rows = standings.rows(standings_payload)
    team_row = standings.by_team(rows, team)
    if team_row is None:
        raise ValueError(f"{team} row missing from standings on {data_date}")

    cut_team: str | None = None
    cut_gp: int | None = None
    cut_pts: int | None = None
    for r in rows:
        if r.get("conferenceAbbrev") == conference and r.get("wildcardSequence") == 2:
            cut_team = r.get("team")
            cut_gp = r.get("gamesPlayed")
            cut_pts = r.get("points")
            break

    return {
        "date": data_date,
        "gp": team_row.get("gamesPlayed"),
        "pts": team_row.get("points"),
        "cutTeam": cut_team,
        "cutGp": cut_gp,
        "cutPts": cut_pts,
    }
