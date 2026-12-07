"use strict";

(() => {
  const container = document.querySelector("#market-chart");
  const status = document.querySelector("#chart-status");
  const empty = document.querySelector("#chart-empty");
  if (!container || !status || !empty) return;

  const market = container.closest("#market") || container.parentElement;
  const toolbar = document.querySelector("#chart-controls") || document.createElement("div");
  toolbar.classList.add("chart-controls");
  if (!toolbar.isConnected) status.before(toolbar);
  const intervalGroup = group("chart-timeframes", "Candlestick timeframe");
  const actions = group("chart-tools", "Chart navigation");
  const drawingsGroup = group("chart-drawings", "Chart drawings");
  const frameButtons = new Map();
  const drawingButtons = new Map();
  let timeframe = "15m";
  let pool = null;
  let rows = [];
  let forming = null;
  let displayed = rows;
  let source = "";
  let cursor = null;
  let serial = 0;
  let request = null;
  let notice = "";
  let average = false;
  let marks = [];
  let tool = "";
  let anchor = null;
  let chart = null;
  let loading = false;
  let older = false;
  let unavailable = false;

  for (const frame of ["5m", "15m", "1h", "4h", "1d"]) {
    const button = addButton(intervalGroup, frame === "1d" ? "1D" : frame, frame + " candles", () => {
      if (timeframe === frame) return;
      timeframe = frame;
      reloadSelection();
    });
    frameButtons.set(frame, button);
  }
  addButton(actions, "Zoom in", "Zoom in", () => chart?.navigate(0, -15));
  addButton(actions, "Zoom out", "Zoom out", () => chart?.navigate(0, 15));
  const averageButton = addButton(actions, "20-bar average", "Toggle the 20-bar moving average", () => {
    average = !average;
    averageButton.setAttribute("aria-pressed", String(average));
    paint();
  });
  averageButton.setAttribute("aria-pressed", "false");
  const olderButton = addButton(actions, "\u2190", "Older candles", async () => {
    if (!chart || !rows.length || loading || older) return;
    if (!chart.atOlderBoundary()) {
      chart.navigate(-15, 0);
      return;
    }
    if (!cursor) {
      message("No earlier candles returned for this pool and timeframe.");
      return;
    }
    await load(cursor);
  });
  addButton(actions, "\u2192", "Newer candles", () => chart?.navigate(15, 0));
  const retry = addButton(actions, "Retry chart", "Retry chart history", () => reloadSelection());
  retry.hidden = true;
  const fullscreen = addButton(actions, "Expand chart", "Expand chart", async () => {
    if (document.fullscreenElement === market) {
      await document.exitFullscreen?.();
      return;
    }
    if (market.classList.contains("chart-expanded")) {
      market.classList.remove("chart-expanded");
      expansionState();
      return;
    }
    try {
      if (market.requestFullscreen) {
        await market.requestFullscreen();
        return;
      }
    } catch (_) { /* Browser denied fullscreen; provide in-page expansion instead. */ }
    market.classList.add("chart-expanded");
    expansionState();
  });
  for (const [key, symbol, label] of [
    ["", "\u002B", "Crosshair"], ["line", "\u2571", "Trend line"],
    ["level", "\u2500", "Horizontal level"], ["fib", "\u2261", "Fibonacci retracement"]
  ]) {
    drawingButtons.set(key, addButton(drawingsGroup, symbol, label, () => {
      tool = key;
      anchor = null;
      updateDrawingButtons();
    }));
  }
  addButton(drawingsGroup, "\u00D7", "Clear drawings", () => {
    marks = [];
    anchor = null;
    saveDrawings();
    paint();
  });

  container.tabIndex = 0;
  if (!status.id) status.id = "chart-status";
  container.setAttribute("aria-describedby", status.id);
  document.addEventListener("fullscreenchange", expansionState);
  const mount = window.mountAgent69Chart;
  if (typeof mount === "function") {
    chart = mount(container, inspect, drawPoint);
  }
  updateFrameButtons();
  updateDrawingButtons();
  if (!chart) message("Chart renderer unavailable.");

  function group(className, label) {
    const node = document.createElement("div");
    node.className = className;
    node.setAttribute("role", "group");
    node.setAttribute("aria-label", label);
    toolbar.append(node);
    return node;
  }

  function addButton(parent, text, label, onclick) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = text;
    button.title = label;
    button.setAttribute("aria-label", label);
    button.addEventListener("click", onclick);
    parent.append(button);
    return button;
  }

  function expansionState() {
    const open = document.fullscreenElement === market || market.classList.contains("chart-expanded");
    fullscreen.textContent = open ? "Restore chart" : "Expand chart";
    fullscreen.title = fullscreen.textContent;
    fullscreen.setAttribute("aria-label", fullscreen.textContent);
    fullscreen.setAttribute("aria-pressed", String(open));
  }

  function updateFrameButtons() {
    for (const [frame, button] of frameButtons) {
      button.setAttribute("aria-pressed", String(frame === timeframe));
      button.disabled = !chart || !pool;
    }
    updateActions();
  }

  function updateActions() {
    retry.hidden = !pool || loading || !unavailable;
    olderButton.disabled = !chart || !rows.length || loading || older;
  }

  function updateDrawingButtons() {
    for (const [key, button] of drawingButtons) button.setAttribute("aria-pressed", String(key === tool));
  }

  function drawingKey() {
    return "agent69-hackathon-drawings:v1:" + pool + ":" + timeframe;
  }

  function validPoint(point) {
    return point && Number.isSafeInteger(point.time) && point.time > 0 &&
      Number.isFinite(point.price) && point.price > 0;
  }

  function readDrawings() {
    if (!pool) return [];
    try {
      const loaded = JSON.parse(localStorage.getItem(drawingKey()) || "[]");
      return Array.isArray(loaded) ? loaded.filter(mark =>
        mark && ["line", "level", "fib"].includes(mark.tool) && validPoint(mark.a) && validPoint(mark.b)
      ).slice(-50) : [];
    } catch (_) { return []; }
  }

  function saveDrawings() {
    if (!pool) return;
    try { localStorage.setItem(drawingKey(), JSON.stringify(marks)); } catch (_) { /* storage unavailable */ }
  }

  function drawPoint(point) {
    if (!tool || !pool || !validPoint(point)) return;
    if (tool !== "level" && !anchor) {
      anchor = point;
      return;
    }
    marks = [...marks, {tool, a: anchor || point, b: point}].slice(-50);
    anchor = null;
    saveDrawings();
    paint();
  }

  function format(value) {
    if (value === null || value === undefined) return "Unavailable";
    return value.toLocaleString(undefined, {maximumSignificantDigits: 7});
  }

  function inspect(row, count) {
    if (notice) {
      status.textContent = notice;
      return;
    }
    if (!row) {
      status.textContent = pool ? "No closed candles returned for this pool and timeframe." : "Select a Solana pool.";
      return;
    }
    const [time, open, high, low, close, volume] = row;
    const closed = count - (forming ? 1 : 0);
    const active = forming && forming[0] === time;
    const date = new Date(time * 1000).toLocaleString();
    status.textContent = date + " | O " + format(open) + " H " + format(high) + " L " + format(low) +
      " C " + format(close) + " | Vol " + format(volume) +
      (active ? " | Forming candle" : "") + (source ? " | " + source : "") + " \u00B7 " + closed +
      (closed === 1 ? " closed candle" : " closed candles");
  }

  function message(value) {
    notice = value;
    inspect(displayed.at(-1), displayed.length);
  }

  function paint(preserve = false) {
    if (!chart) return;
    chart.setData(displayed, marks, 42, average, preserve);
    inspect(displayed.at(-1), displayed.length);
  }

  function envelope(data, expectedPool, expectedFrame, before) {
    if (!data || data.pool !== expectedPool || data.timeframe !== expectedFrame || !Array.isArray(data.candles)) {
      throw new Error("Chart response does not match the selected pool and timeframe.");
    }
    const accepted = new Map();
    for (const row of data.candles) {
      const values = normalizedCandle(row);
      if (!values || (before !== null && values[0] > before)) continue;
      accepted.set(values[0], values);
    }
    const candles = [...accepted.values()].sort((a, b) => a[0] - b[0]);
    const next = data.next_before;
    const current = before === null ? normalizedCandle(data.forming_candle) : null;
    return {candles, forming: current && (!candles.length || current[0] > candles.at(-1)[0]) ? current : null,
      source: ["CoinGecko", "GeckoTerminal"].includes(data.source) ? data.source : "",
      next: Number.isSafeInteger(next) && next > 0 && candles.length &&
        next <= candles[0][0] && (before === null || next < before) ? next : null};
  }

  function normalizedCandle(row) {
    if (!Array.isArray(row) || row.length < 6) return null;
    const values = row.slice(0, 6).map(value => (
      (typeof value === "number" || (typeof value === "string" && value.trim())) ? Number(value) : NaN
    ));
    const [time, open, high, low, close, volume] = values;
    if (!Number.isSafeInteger(time) || time <= 0 || ![open, high, low, close, volume].every(Number.isFinite) ||
        Math.min(open, high, low, close) <= 0 || volume < 0 ||
        low > Math.min(open, close) || high < Math.max(open, close)) return null;
    return values;
  }

  function errorText(payload) {
    return typeof payload?.error === "string" && payload.error.length <= 240 ? payload.error :
      "Historical candles could not be loaded.";
  }

  async function load(before = null) {
    if (!chart || !pool) return;
    const epoch = serial;
    const selected = pool;
    const frame = timeframe;
    const controller = new AbortController();
    request = controller;
    if (before === null) loading = true;
    else older = true;
    unavailable = false;
    updateActions();
    message(before === null ? "Loading historical candles\u2026" : "Loading earlier candles\u2026");
    if (before === null) {
      empty.textContent = "Loading price history\u2026";
      empty.hidden = false;
    }
    const params = new URLSearchParams({pool: selected, timeframe: frame});
    if (before !== null) params.set("before", String(before));
    try {
      const response = await fetch("./api/chart?" + params.toString(), {signal: controller.signal});
      const payload = await response.json();
      if (epoch !== serial) return;
      if (!response.ok) throw new Error(errorText(payload));
      const parsed = envelope(payload, selected, frame, before);
      cursor = parsed.next;
      notice = "";
      if (before === null) {
        rows = parsed.candles;
        forming = parsed.forming;
        source = parsed.source;
      } else if (parsed.candles.length) {
        const earliest = rows[0]?.[0];
        rows = [...parsed.candles.filter(row => row[0] < earliest), ...rows];
      }
      displayed = forming ? [...rows, forming] : rows;
      if (!displayed.length) {
        empty.textContent = "No closed candles are available for this pool and timeframe.";
        empty.hidden = false;
      } else {
        empty.hidden = true;
      }
      paint(before !== null);
      if (before !== null) {
        if (parsed.candles.length) chart.navigate(-15, 0);
        else message("No earlier candles returned for this pool and timeframe.");
      }
    } catch (error) {
      if (epoch !== serial || error.name === "AbortError") return;
      message(error instanceof Error ? error.message : "Historical candles could not be loaded.");
      if (before === null) {
        unavailable = true;
        empty.textContent = "Price history unavailable. Try another timeframe or retry.";
        empty.hidden = false;
      }
    } finally {
      if (epoch === serial && request === controller) {
        request = null;
        loading = false;
        older = false;
        updateActions();
      }
    }
  }

  function reloadSelection() {
    serial += 1;
    request?.abort();
    request = null;
    loading = false;
    older = false;
    unavailable = false;
    cursor = null;
    notice = "";
    rows = [];
    forming = null;
    displayed = rows;
    source = "";
    marks = readDrawings();
    anchor = null;
    updateFrameButtons();
    paint();
    if (pool && chart) void load();
    else {
      empty.textContent = chart ? "Select a Solana pool to see its price history." : "Chart renderer unavailable.";
      empty.hidden = false;
    }
  }

  window.Agent69PreviewChart = {
    select(nextPool) {
      const next = typeof nextPool === "string" && nextPool ? nextPool : null;
      if (pool === next) return;
      pool = next;
      reloadSelection();
    },
  };
})();
