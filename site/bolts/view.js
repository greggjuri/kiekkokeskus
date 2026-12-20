// Pure view model for /bolts. Takes bolts.json shape + lang; returns display strings for
// every page-specific section. No DOM, no fetch. Testable in Node against tests/golden/bolts.json.

import { t, tp, localName } from "../kiekkokeskus/i18n.js";
import {
  signed,
  pct1Sign,
  date,
  gameTime,
  ordinal,
  season,
} from "../kiekkokeskus/format.js";

const EN_DASH = "–"; // U+2013

function gihClause(gih, lang) {
  if (gih == null || gih === 0) return "";
  if (gih > 0) return ` · ${tp("gih.ahead", gih, lang)}`;
  return ` · ${tp("gih.behind", -gih, lang)}`;
}

function recordTile(s, lang) {
  const value = s.gp === 0 && s.w === 0 && s.l === 0 && s.otl === 0
    ? `0${EN_DASH}0${EN_DASH}0`
    : `${s.w}${EN_DASH}${s.l}${EN_DASH}${s.otl}`;
  const pts = tp("unit.pts", s.pts ?? 0, lang);
  const sub = s.streak
    ? `${pts} · ${t("tile.streak", null, lang)} ${t(
        `streak.${s.streak.code}`,
        { n: s.streak.count },
        lang,
      )}`
    : pts;
  return { label: t("tile.record", null, lang), value, sub };
}

function divisionTile(s, lang) {
  return {
    label: t(`div.${s.division.abbrev}`, null, lang),
    value: ordinal(s.division.rank, lang),
    sub: t(
      "tile.divisionSub",
      {
        confRank: ordinal(s.conference.rank, lang),
        conf: t(`conf.${s.conference.abbrev}`, null, lang),
        leagueRank: ordinal(s.leagueRank, lang),
      },
      lang,
    ),
  };
}

function divisionLeadTile(s, lang) {
  const dl = s.divisionLead;
  const tblLeads = dl.leader === "TBL";
  const ru = dl.runnerUp;

  // ADR-041: when Tampa leads AND the runnerUp exists AND isn't Tampa itself, show the lead
  // over second place from Tampa's view. Positive = ahead; 0 when tied on points but first
  // by tiebreaker.
  if (tblLeads && ru && ru.team !== "TBL") {
    const diff = (s.pts ?? 0) - (ru.pts ?? 0);
    return {
      label: t("tile.divLeader", null, lang),
      value: signed(diff, lang),
      sub:
        `${ru.team} · ${tp("unit.pts", ru.pts, lang)}` +
        gihClause(ru.gamesInHand, lang),
    };
  }

  // Fallback: Tampa not leading, OR runnerUp missing, OR runnerUp == TBL (Tampa second).
  // Byte-identical to today's rendering.
  return {
    label: tblLeads ? t("tile.divLeader", null, lang) : t("tile.divLead", null, lang),
    // From Tampa's point of view: positive = ahead, negative = behind. gap is reference −
    // TBL points; TBL "behind by gap" renders as −gap.
    value: tblLeads ? "0" : signed(-dl.gap, lang),
    sub:
      `${dl.leader} · ${tp("unit.pts", dl.leaderPts, lang)}` +
      gihClause(dl.gamesInHand, lang),
  };
}

function playoffLineTile(s, lang) {
  const pl = s.playoffLine;
  // In position: value is the cushion (positive). Out of position: value is the deficit
  // (negative). Both are Tampa's point of view.
  const value = pl.inPosition ? signed(+pl.gap, lang) : signed(-pl.gap, lang);
  return {
    label: pl.inPosition
      ? t("tile.playoffIn", null, lang)
      : t("tile.playoffOut", null, lang),
    value,
    sub:
      `${pl.team} · ${tp("unit.pts", pl.teamPts, lang)}` +
      gihClause(pl.gamesInHand, lang),
  };
}

function lastGameCard(data, lang) {
  if (!data.lastGame) return null;
  const g = data.lastGame;
  const suffix = g.decidedIn && g.decidedIn !== "REG"
    ? t(`decided.${g.decidedIn}`, null, lang)
    : "";
  return {
    badge: t(`result.${g.result}`, null, lang),
    score: `${g.tblScore}${EN_DASH}${g.oppScore}`,
    suffix,
    oppLine: t(g.home ? "opp.home" : "opp.away", { opp: localName(g.opponent.name, lang) }, lang),
    dateStr: date(g.date, lang),
  };
}

function nextGamesList(data, lang) {
  return (data.nextGames ?? []).map((g) => ({
    when: gameTime(g.startTimeUTC, lang),
    oppLine: t(g.home ? "opp.home" : "opp.away", { opp: localName(g.opponent.name, lang) }, lang),
  }));
}

function specialSide(data, key, labelKey, lang) {
  const st = data.specialTeams ?? {};
  const pct = st[`${key}Pct`];
  const rank = st[`${key}Rank`];
  return {
    label: t(labelKey, null, lang),
    pct: pct1Sign(pct, lang),
    rank: rank != null ? t("special.rank", { rank: ordinal(rank, lang) }, lang) : null,
  };
}

export function boltsView(data, lang) {
  const s = data.standing;
  return {
    pageTitle: t("page.bolts.title", null, lang),
    subtitle: t(
      "page.bolts.subtitle",
      { season: season(data.season) },
      lang,
    ),
    hero: { src: "/bolts/hero.webp", width: 900, height: 604, alt: "" },
    tiles: {
      record: recordTile(s, lang),
      division: divisionTile(s, lang),
      divisionLead: divisionLeadTile(s, lang),
      playoffLine: playoffLineTile(s, lang),
    },
    lastGame: lastGameCard(data, lang),
    nextGames: nextGamesList(data, lang),
    special: {
      pp: specialSide(data, "pp", "special.pp", lang),
      pk: specialSide(data, "pk", "special.pk", lang),
    },
  };
}

// Pace card (ADR-042 series + ADR-043 chart). Pure view model.
//
// States:
//   'loading'     — series === undefined (fetch hasn't resolved yet)
//   'unavailable' — series === null (loadSeriesOnce failed, or wrong schema)
//   'empty'       — series.points.length < 2
//   'ok'          — enough points to draw
//
// The projection text is independent of the chart: computed from bolts.standing, so it
// shows "pace.early" below 5 GP and the 82-game projection otherwise, regardless of
// whether the series is loading / empty / ok.
export function paceView(data, series, lang) {
  const title = t("pace.title", null, lang);

  const s = data?.standing;
  let projection = t("pace.early", null, lang);
  if (s && typeof s.gp === "number" && typeof s.pts === "number" && s.gp >= 5) {
    const n = Math.round((s.pts / s.gp) * 82);
    projection = t("pace.projection", { n }, lang);
  }

  if (series === undefined) {
    return { title, projection, state: "loading", loadingText: t("table.loading", null, lang) };
  }
  if (series === null || series?.schemaVersion !== 1) {
    return { title, projection, state: "unavailable", message: t("pace.unavailable", null, lang) };
  }
  const points = Array.isArray(series.points) ? series.points : [];
  if (points.length < 2) {
    return { title, projection, state: "empty", message: t("pace.empty", null, lang) };
  }

  // 'ok' — build labels + aria summary from the series tail.
  const last = points[points.length - 1];
  let lastCutIdx = -1;
  for (let i = points.length - 1; i >= 0; i--) {
    if (points[i].cutPts != null) {
      lastCutIdx = i;
      break;
    }
  }
  const cutTeam = lastCutIdx >= 0 ? points[lastCutIdx].cutTeam : null;
  const cutPts = lastCutIdx >= 0 ? points[lastCutIdx].cutPts : null;

  const tblLabel = t("pace.tblLabel", null, lang);
  const cutLabel =
    cutTeam != null
      ? t("pace.cutLabel", { team: cutTeam }, lang)
      : t("pace.cutLabel", { team: "—" }, lang);
  // Split "Playoff line (WSH)" / "Pudotuspeliviiva (WSH)" into two lines so the chart's
  // end label stacks instead of being clipped at the right edge (FI is long enough to
  // trigger the clip at 110px padding). Both locales share the "<name> ({team})" shape
  // so a lastIndexOf(" (") split is safe.
  const splitIdx = cutLabel.lastIndexOf(" (");
  const cutLabelName = splitIdx > 0 ? cutLabel.slice(0, splitIdx) : cutLabel;
  const cutLabelTeam = splitIdx > 0 ? cutLabel.slice(splitIdx + 1) : "";

  const summary = t(
    "pace.summary",
    {
      pts: tp("unit.pts", last.pts ?? 0, lang),
      games: tp("lastNight.games", last.gp ?? 0, lang),
      cutPts: tp("unit.pts", cutPts ?? 0, lang),
    },
    lang,
  );

  return {
    title,
    projection,
    state: "ok",
    points,
    strings: { tblLabel, cutLabel, cutLabelName, cutLabelTeam, summary },
  };
}
