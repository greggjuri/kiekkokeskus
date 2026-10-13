// loadSeriesOnce tests (ADR-042 lazy fetch).

import { test } from "node:test";
import assert from "node:assert/strict";

import { loadSeriesOnce } from "./series.js";

function makeFetchSpy(response) {
  const spy = async (url) => {
    spy.calls.push(url);
    return response(url);
  };
  spy.calls = [];
  return spy;
}

const seriesPayload = {
  schemaVersion: 1,
  generatedAt: "2026-10-12T14:00:00Z",
  season: "20262027",
  team: "TBL",
  points: [{ date: "2026-10-01", gp: 1, pts: 0, cutTeam: "TOR", cutGp: 2, cutPts: 2 }],
};

function okResponse() {
  return {
    ok: true,
    status: 200,
    json: async () => seriesPayload,
  };
}

test("loadSeriesOnce fetches the right URL and returns {ok, data}", async () => {
  const fetchFn = makeFetchSpy(okResponse);
  const result = await loadSeriesOnce(fetchFn, "20262027");
  assert.equal(fetchFn.calls.length, 1);
  assert.equal(fetchFn.calls[0], "/data/kiekkokeskus/history/20262027/series.json");
  assert.equal(result.ok, true);
  assert.equal(result.data.season, "20262027");
});

test("loadSeriesOnce reports schema mismatch", async () => {
  const fetchFn = makeFetchSpy(() => ({
    ok: true,
    status: 200,
    json: async () => ({ ...seriesPayload, schemaVersion: 2 }),
  }));
  const result = await loadSeriesOnce(fetchFn, "20262027");
  assert.equal(result.ok, false);
  assert.equal(result.reason, "schema");
});

test("loadSeriesOnce reports fetch failure", async () => {
  const fetchFn = async () => {
    throw new Error("network down");
  };
  const result = await loadSeriesOnce(fetchFn, "20262027");
  assert.equal(result.ok, false);
  assert.equal(result.reason, "fetch");
});

test("loadSeriesOnce does NOT cache — each call hits fetchFn (closure in main.js is what caches)", async () => {
  const fetchFn = makeFetchSpy(okResponse);
  await loadSeriesOnce(fetchFn, "20262027");
  await loadSeriesOnce(fetchFn, "20262027");
  assert.equal(fetchFn.calls.length, 2);
});
