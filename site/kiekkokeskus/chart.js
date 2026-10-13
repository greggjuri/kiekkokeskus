// Hand-rolled SVG pace chart (ADR-043). Two exports:
//
//   paceGeometry(points, { width, height, lang }) → geometry object
//      Pure. Tested in Node with no DOM.
//
//   renderPaceChart(root, { geometry, lang, strings, cutTeam })
//      Thin DOM renderer. The Chrome manual pass covers it.
//
// Geometry notes:
// - X axis: date range from points[0].date to points[points.length-1].date (ISO strings
//   parsed as UTC noon so no viewer-timezone shift, same rule as format.date).
// - Y axis: 0 to max(all tbl pts, all cutPts, 1) + headroom; tick step 5 or 10, chosen to
//   land 3–6 ticks.
// - Step line: SVG path "M x0 y0 H x1 V y1 H x2 V y2 ...". Each point extends horizontally
//   to the next date's x, then jumps vertically to the next value.
// - Cut-line null handling: when a point has cutTeam == null (or cutPts == null), the cut
//   path breaks there — the renderer emits "M" to resume at the next non-null point. No
//   NaN ever lands in the `d` string.
// - End labels use the LAST non-null value for the cut line (so a mid-season null day
//   doesn't drop the label off the right edge).

const PADDING_LEFT = 40;
const PADDING_RIGHT = 110; // room for end labels
const PADDING_TOP = 16;
const PADDING_BOTTOM = 28;

function parseUtcNoon(iso) {
  // Same convention as format.date — ISO 'YYYY-MM-DD' as UTC noon so no DST shift.
  return new Date(`${iso}T12:00:00Z`);
}

function pickYStep(maxValue) {
  // Prefer whichever of 5/10 lands 3–6 ticks (counting the zero tick).
  const count5 = Math.ceil(maxValue / 5) + 1;
  const count10 = Math.ceil(maxValue / 10) + 1;
  if (count10 >= 3 && count10 <= 6) return 10;
  if (count5 >= 3 && count5 <= 6) return 5;
  // Larger ranges (e.g. late-season 70+ pts) fall back to step 10; visual density is fine.
  return 10;
}

function monthShortLabel(d, lang) {
  const locale = lang === "fi" ? "fi-FI" : "en-US";
  const fmt = new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" });
  return fmt.format(d);
}

function monthStartTicks(firstDate, lastDate, xScale, lang) {
  // Emit a tick on the first day of each month within the range.
  const ticks = [];
  const t = new Date(firstDate);
  // Advance to the next month-start (inclusive of firstDate if firstDate.day == 1).
  if (t.getUTCDate() !== 1) {
    t.setUTCMonth(t.getUTCMonth() + 1);
    t.setUTCDate(1);
  }
  while (t <= lastDate) {
    ticks.push({ x: xScale(t), label: monthShortLabel(t, lang) });
    t.setUTCMonth(t.getUTCMonth() + 1);
  }
  return ticks;
}

export function paceGeometry(points, { width = 600, height = 240, lang = "en" } = {}) {
  if (!Array.isArray(points) || points.length === 0) {
    return null;
  }

  const firstDate = parseUtcNoon(points[0].date);
  const lastDate = parseUtcNoon(points[points.length - 1].date);

  // X-domain: single-day inputs degenerate to a vertical line — give them a 1-unit span.
  const xDomain = Math.max(1, lastDate - firstDate);
  const plotLeft = PADDING_LEFT;
  const plotRight = width - PADDING_RIGHT;
  const plotWidth = plotRight - plotLeft;
  const xScale = (d) => plotLeft + (plotWidth * (d - firstDate)) / xDomain;

  // Collect y-max from both series (nulls skipped).
  let yMax = 1;
  for (const p of points) {
    if (typeof p.pts === "number" && p.pts > yMax) yMax = p.pts;
    if (typeof p.cutPts === "number" && p.cutPts > yMax) yMax = p.cutPts;
  }
  const step = pickYStep(yMax);
  const yTickTop = Math.ceil(yMax / step) * step;
  // Ensure at least one tick above the max value (3-6 range is enforced by pickYStep).
  const yAxisTop = yTickTop > 0 ? yTickTop : step;
  const plotTop = PADDING_TOP;
  const plotBottom = height - PADDING_BOTTOM;
  const plotHeight = plotBottom - plotTop;
  const yScale = (v) => plotTop + plotHeight - (plotHeight * v) / yAxisTop;

  // Build step paths. "H x V y" for each next point.
  function stepPath(valueKey) {
    let d = "";
    let penDown = false;
    for (let i = 0; i < points.length; i++) {
      const p = points[i];
      const v = p[valueKey];
      if (v == null) {
        penDown = false; // break the line here
        continue;
      }
      const x = xScale(parseUtcNoon(p.date));
      const y = yScale(v);
      if (!penDown) {
        d += `M${x.toFixed(2)} ${y.toFixed(2)}`;
        penDown = true;
      } else {
        d += `H${x.toFixed(2)}V${y.toFixed(2)}`;
      }
    }
    return d;
  }

  const tblPath = stepPath("pts");
  const cutPath = stepPath("cutPts");

  // End labels: last point for TBL; last non-null for the cut line.
  const lastTbl = points[points.length - 1];
  let lastCutIdx = -1;
  for (let i = points.length - 1; i >= 0; i--) {
    if (points[i].cutPts != null) {
      lastCutIdx = i;
      break;
    }
  }

  const tblEnd =
    lastTbl.pts != null
      ? {
          x: xScale(parseUtcNoon(lastTbl.date)),
          y: yScale(lastTbl.pts),
          value: lastTbl.pts,
        }
      : null;
  const cutEnd =
    lastCutIdx >= 0
      ? {
          x: xScale(parseUtcNoon(points[lastCutIdx].date)),
          y: yScale(points[lastCutIdx].cutPts),
          value: points[lastCutIdx].cutPts,
          team: points[lastCutIdx].cutTeam,
        }
      : null;

  // Y ticks: 0, step, 2*step, ... yAxisTop.
  const yTicks = [];
  for (let v = 0; v <= yAxisTop; v += step) {
    yTicks.push({ y: yScale(v), label: String(v), value: v });
  }

  const xTicks = monthStartTicks(firstDate, lastDate, xScale, lang);

  return {
    width,
    height,
    plot: { left: plotLeft, right: plotRight, top: plotTop, bottom: plotBottom },
    tbl: { d: tblPath, end: tblEnd },
    cut: { d: cutPath, end: cutEnd },
    xTicks,
    yTicks,
    yStep: step,
    yAxisTop,
  };
}

// --- DOM renderer -----------------------------------------------------------

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(name, attrs = {}, text) {
  const el = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs)) {
    if (v != null) el.setAttribute(k, String(v));
  }
  if (text != null) el.textContent = text;
  return el;
}

export function renderPaceChart(root, { geometry, lang, strings }) {
  root.innerHTML = "";
  if (!geometry) return;
  const { width, height, plot, tbl, cut, xTicks, yTicks } = geometry;

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    preserveAspectRatio: "none",
    width: "100%",
    height: "100%",
    role: "img",
    "aria-label": strings?.summary ?? "",
  });

  // Grid lines + y labels
  for (const yt of yTicks) {
    svg.appendChild(
      svgEl("line", {
        x1: plot.left,
        x2: plot.right,
        y1: yt.y.toFixed(2),
        y2: yt.y.toFixed(2),
        stroke: "var(--kk-line-soft)",
        "stroke-width": "1",
      }),
    );
    svg.appendChild(
      svgEl(
        "text",
        {
          x: plot.left - 6,
          y: (yt.y + 4).toFixed(2),
          "text-anchor": "end",
          "font-size": "11",
          fill: "var(--kk-muted)",
        },
        yt.label,
      ),
    );
  }

  // X ticks + month labels along the bottom
  for (const xt of xTicks) {
    svg.appendChild(
      svgEl("line", {
        x1: xt.x.toFixed(2),
        x2: xt.x.toFixed(2),
        y1: plot.top,
        y2: plot.bottom,
        stroke: "var(--kk-line-soft)",
        "stroke-width": "1",
      }),
    );
    svg.appendChild(
      svgEl(
        "text",
        {
          x: xt.x.toFixed(2),
          y: plot.bottom + 16,
          "text-anchor": "middle",
          "font-size": "11",
          fill: "var(--kk-muted)",
        },
        xt.label,
      ),
    );
  }

  // Cut line (dashed, drawn first so TBL overlays it on crossings)
  if (cut.d) {
    svg.appendChild(
      svgEl("path", {
        d: cut.d,
        fill: "none",
        stroke: "var(--kk-muted)",
        "stroke-width": "2",
        "stroke-dasharray": "6 4",
      }),
    );
  }

  // TBL line (solid)
  if (tbl.d) {
    svg.appendChild(
      svgEl("path", {
        d: tbl.d,
        fill: "none",
        stroke: "var(--kk-text)",
        "stroke-width": "2",
      }),
    );
  }

  // End labels
  if (tbl.end) {
    svg.appendChild(
      svgEl(
        "text",
        {
          x: plot.right + 6,
          y: (tbl.end.y + 4).toFixed(2),
          "font-size": "12",
          fill: "var(--kk-text)",
        },
        strings?.tblLabel ?? "",
      ),
    );
  }
  if (cut.end) {
    svg.appendChild(
      svgEl(
        "text",
        {
          x: plot.right + 6,
          y: (cut.end.y + 4).toFixed(2),
          "font-size": "12",
          fill: "var(--kk-muted)",
        },
        strings?.cutLabel ?? "",
      ),
    );
  }

  root.appendChild(svg);
  // Expose language for CSS media queries that react to below-600px label shrink.
  root.setAttribute("data-lang", lang);
}
