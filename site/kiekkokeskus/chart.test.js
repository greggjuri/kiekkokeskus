// chart.test.js — pure geometry tests for the pace chart (ADR-043).

import { test } from "node:test";
import assert from "node:assert/strict";

import { paceGeometry } from "./chart.js";

function synthPoints() {
  // 12 days starting 2026-10-01, ascending gp/pts; cut line always 1 pt below TBL.
  const points = [];
  for (let i = 0; i < 12; i++) {
    const d = new Date(Date.UTC(2026, 9, 1 + i));
    const iso = d.toISOString().slice(0, 10);
    points.push({
      date: iso,
      gp: Math.min(i + 1, 10),
      pts: Math.min(i, 10),
      cutTeam: "WSH",
      cutGp: Math.min(i + 1, 10),
      cutPts: Math.max(0, i - 1),
    });
  }
  return points;
}

test("paceGeometry returns null for empty input", () => {
  assert.equal(paceGeometry([]), null);
  assert.equal(paceGeometry(null), null);
});

test("paceGeometry endpoints align with the first and last date", () => {
  const points = synthPoints();
  const g = paceGeometry(points, { width: 600, height: 240, lang: "en" });
  assert.ok(g.tbl.d.startsWith("M"), "TBL path starts with a move");
  // First point x matches the plot's left padding.
  const firstX = parseFloat(g.tbl.d.slice(1).split(/[HV ]/)[0]);
  assert.equal(firstX, g.plot.left);
  // The end-label x is at the last point's x, which equals plot.right (last date).
  assert.ok(Math.abs(g.tbl.end.x - g.plot.right) < 0.01);
  assert.equal(g.tbl.end.value, points[points.length - 1].pts);
});

test("paceGeometry y-domain covers max(pts, cutPts) with 3–6 ticks", () => {
  // Max value 10 → step 5 → ticks at 0,5,10 (3 ticks).
  const points = synthPoints();
  const g = paceGeometry(points);
  assert.ok(g.yAxisTop >= 10);
  assert.ok(g.yTicks.length >= 3 && g.yTicks.length <= 6);
  assert.ok([5, 10].includes(g.yStep));
});

test("paceGeometry y-step is 10 for mid-range values with 3–6 ticks", () => {
  // Max 30 → step 10 → ticks 0,10,20,30 (4 ticks).
  const points = Array.from({ length: 12 }, (_, i) => ({
    date: `2026-10-${String(i + 1).padStart(2, "0")}`,
    gp: i + 1,
    pts: Math.min(i * 3, 30),
    cutTeam: "X",
    cutGp: i + 1,
    cutPts: Math.max(0, i * 3 - 2),
  }));
  const g = paceGeometry(points);
  assert.equal(g.yStep, 10);
  assert.ok(g.yTicks.length >= 3 && g.yTicks.length <= 6);
});

test("paceGeometry breaks the cut path on a null and never emits NaN", () => {
  const points = synthPoints().map((p, i) => (i === 3 ? { ...p, cutTeam: null, cutPts: null } : p));
  const g = paceGeometry(points);
  assert.ok(!/NaN/.test(g.cut.d), "no NaN in cut d");
  // Second `M` command proves the pen lifted and resumed.
  const moves = g.cut.d.match(/M/g) ?? [];
  assert.ok(moves.length >= 2, `expected ≥ 2 M commands, got ${moves.length}: ${g.cut.d}`);
});

test("paceGeometry end label uses last NON-NULL cutPts, not the last point", () => {
  const points = synthPoints().map((p, i) =>
    i === 11 ? { ...p, cutTeam: null, cutPts: null } : p,
  );
  const g = paceGeometry(points);
  assert.equal(g.cut.end.team, "WSH");
  // The non-null fallback should land at index 10 (second-to-last).
  assert.equal(g.cut.end.value, points[10].cutPts);
});

test("paceGeometry month ticks are localized", () => {
  // Build a 60-day run so the ticks have at least Oct/Nov labels.
  const points = Array.from({ length: 60 }, (_, i) => {
    const d = new Date(Date.UTC(2026, 9, 1 + i));
    const iso = d.toISOString().slice(0, 10);
    return { date: iso, gp: 1, pts: 1, cutTeam: "X", cutGp: 1, cutPts: 0 };
  });
  const gEN = paceGeometry(points, { lang: "en" });
  const gFI = paceGeometry(points, { lang: "fi" });
  // Oct is skipped (first date IS Oct 1 — we start at the next month-start Nov 1).
  // Both locales should include Nov / marras.
  const labelsEN = gEN.xTicks.map((t) => t.label);
  const labelsFI = gFI.xTicks.map((t) => t.label);
  // en-US short-month for Nov → "Nov"; fi-FI → "marras.".
  assert.ok(labelsEN.some((l) => l.toLowerCase().startsWith("nov")), labelsEN.join(","));
  assert.ok(labelsFI.some((l) => l.toLowerCase().startsWith("marras")), labelsFI.join(","));
});

test("paceGeometry step path has H and V commands between points", () => {
  const points = synthPoints();
  const g = paceGeometry(points);
  // Step chart: between every pair of points, one H then one V (or just V if y doesn't
  // change — but synthPoints always moves y, so expect both).
  assert.ok(g.tbl.d.includes("H"));
  assert.ok(g.tbl.d.includes("V"));
});
