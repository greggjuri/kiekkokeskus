// Lazy series fetch helper (ADR-042). Pure wrapper over loadData so the fetch-once
// behavior can be tested in Node without the DOM. Kept in its own module because main.js
// touches `document` at the top level (page bootstrap) and would crash in a Node test.

import { loadData } from "../kiekkokeskus/data.js";

const SERIES_SCHEMA_VERSION = 1;

export async function loadSeriesOnce(fetchFn, seasonId) {
  return loadData(
    `/data/kiekkokeskus/history/${seasonId}/series.json`,
    SERIES_SCHEMA_VERSION,
    { fetchFn },
  );
}
