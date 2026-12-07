"use strict";
const {readFileSync} = require("node:fs");
const assert = require("node:assert/strict");
const {join} = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const script = readFileSync(join(__dirname, "chart-workspace.js"), "utf8");

function setup() {
  class Element {
    constructor() {
      this.attrs = new Map();
      this.handlers = {};
      this.children = [];
      this.isConnected = true;
      this.hidden = false;
      this.textContent = "";
      this.classes = new Set();
      this.classList = {
        add: name => this.classes.add(name),
        contains: name => this.classes.has(name),
        remove: name => this.classes.delete(name),
      };
    }
    append(el) { this.children.push(el); }
    setAttribute(name, value) { this.attrs.set(name, value); }
    addEventListener(name, fn) { this.handlers[name] = fn; }
    closest() { return market; }
  }
  const market = new Element();
  const elements = Object.fromEntries(
    ["#market-chart", "#chart-status", "#chart-empty", "#chart-controls"].map(id => [id, new Element()])
  );
  const pending = [];
  const paints = [];
  const navigations = [];
  let point;
  const storage = new Map();
  const chart = {
    setData: (...args) => paints.push(JSON.parse(JSON.stringify(args))),
    navigate: (...args) => navigations.push(args),
    atOlderBoundary: () => true,
  };
  const window = {mountAgent69Chart: (_node, _onInspect, onPoint) => { point = onPoint; return chart; }};
  const document = {
    querySelector: id => elements[id],
    createElement: () => new Element(),
    addEventListener: () => {},
  };
  const fetch = (url, {signal}) => new Promise(resolve => pending.push({
    args: new URLSearchParams(url.split("?")[1]), signal,
    respond: (payload, ok = true) => resolve({ok, json: async () => payload}),
  }));
  vm.runInNewContext(script, {window, document, fetch, URLSearchParams, AbortController, localStorage: {
    getItem: key => storage.get(key), setItem: (key,value) => storage.set(key,value)
  }});
  const button = label => elements["#chart-controls"].children.flatMap(g => g.children)
    .find(el => el.attrs.get("aria-label") === label);
  return {api: window.Agent69PreviewChart, pending, paints, navigations, elements, button, point,
    clicked: label => button(label).handlers.click()};
}

const tick = () => new Promise(resolve => setImmediate(resolve));
const candle = time => [time, 1, 3, 0.5, 2, 150];
const payload = (pool, timeframe, candles, next_before = null) => ({pool,timeframe,candles,next_before});

test("renders one genuine candle on initial selection", async () => {
  const t = setup();
  t.api.select("poolA");
  assert.equal(t.pending[0].args.get("timeframe"), "15m");
  t.pending[0].respond(payload("poolA","15m",[candle(100)]));
  await tick();
  assert.deepEqual(t.paints.at(-1)[0], [candle(100)]);
  assert.equal(t.elements["#chart-empty"].hidden, true);
  assert.match(t.elements["#chart-status"].textContent, /1 closed candle$/);
});

test("rejects stale replies and malformed same-timeframe rows", async () => {
  const t = setup();
  t.api.select("poolA");
  t.api.select("poolB");
  assert.equal(t.pending[0].signal.aborted,true);
  t.pending[0].respond(payload("poolA","15m",[candle(100)]));
  t.pending[1].respond(payload("poolB","15m",[
    candle(130), [140,8,2,1,5,15], [145,1,3,.5,2,null], candle(125), candle(130)
  ]));
  await tick();
  assert.deepEqual(t.paints.at(-1)[0], [candle(125),candle(130)]);
  assert.match(t.elements["#chart-status"].textContent, /2 closed candles$/);
});

test("pages to older candles, preserving visible position and exact identity", async () => {
  const t = setup();
  t.api.select("poolA");
  t.pending[0].respond(payload("poolA","15m",[candle(200),candle(250)],200));
  await tick();
  void t.clicked("Older candles");
  assert.equal(t.pending[1].args.get("before"), "200");
  t.pending[1].respond(payload("poolA","15m",[candle(100),candle(200)]));
  await tick();
  assert.deepEqual(t.paints.at(-1)[0], [candle(100),candle(200),candle(250)]);
  assert.equal(t.paints.at(-1)[4], true);
  assert.deepEqual(t.navigations.at(-1), [-15,0]);
  assert.equal(t.pending.length,2);
});

test("timeframe isolation, current failure retry, average and in-page expand", async () => {
  const t = setup();
  t.api.select("poolA");
  t.clicked("1h candles");
  assert.equal(t.pending[0].signal.aborted,true);
  t.pending[1].respond({error:"History unavailable"},false);
  await tick();
  assert.equal(t.button("Retry chart history").hidden,false);
  t.clicked("Retry chart history");
  assert.equal(t.pending[2].args.get("timeframe"),"1h");
  t.pending[2].respond(payload("poolA","1h",[]));
  await tick();
  assert.equal(t.elements["#chart-empty"].hidden,false);
  assert.match(t.elements["#chart-empty"].textContent,/No closed candles/);
  t.clicked("Toggle the 20-bar moving average");
  assert.equal(t.paints.at(-1)[3],true);
  await t.clicked("Expand chart");
  assert.ok(t.button("Restore chart"));
});

test("drawing state is saved by pool and candle timeframe", async () => {
  const t = setup();
  t.api.select("poolA");
  t.pending[0].respond(payload("poolA","15m",[candle(100)]));
  await tick();
  t.clicked("Horizontal level");
  t.point({time:100,price:1.5});
  assert.equal(t.paints.at(-1)[1].length,1);
  t.clicked("1h candles");
  assert.deepEqual(t.paints.at(-1)[1],[]);
  t.clicked("15m candles");
  assert.equal(t.paints.at(-1)[1].length,1);
});

test("shows an isolated forming candle without claiming a closed observation", async () => {
  const t = setup();
  t.api.select("poolA");
  t.pending[0].respond({...payload("poolA","15m",[]),forming_candle:candle(100),source:"GeckoTerminal"});
  await tick();
  assert.deepEqual(t.paints.at(-1)[0], [candle(100)]);
  assert.equal(t.elements["#chart-empty"].hidden, true);
  assert.match(t.elements["#chart-status"].textContent, /Forming candle.*GeckoTerminal.*0 closed candles$/);
});
