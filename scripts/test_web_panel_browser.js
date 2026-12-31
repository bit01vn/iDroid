// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function main() {
  const html = fs.readFileSync(path.join(__dirname, "../docker/idroid_web_panel/page.html"), "utf8");
  const handlers = new Map();
  const windowHandlers = new Map();
  const documentHandlers = new Map();
  const controls = [];
  const screen = {
    addEventListener: (name, callback) => handlers.set(name, callback),
    getBoundingClientRect: () => ({left: 0, top: 0, width: 100, height: 200}),
    setPointerCapture: () => {},
  };
  const context = vm.createContext({
    AbortController, clearTimeout: () => {},
    window: {addEventListener: (name, callback) => windowHandlers.set(name, callback)},
    document: {addEventListener: (name, callback) => documentHandlers.set(name, callback),
      getElementById: id => id === "screen" ? screen : {style: {}}},
    performance: {now: () => 0}, setTimeout: () => {}, setInterval: () => {},
    fetch: async (route, options) => {
      if (options?.method === 'POST') controls.push([route, JSON.parse(options.body)]);
      return {ok: true, json: async () => ({connected: true, frames: 1, power: true, width: 100, height: 200})};
    },
  });
  vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], context);
  await new Promise(resolve => setImmediate(resolve));
  const event = pointerId => ({pointerId, clientX: 25, clientY: 100, preventDefault() {}});
  handlers.get("pointerdown")(event(1));
  handlers.get("pointermove")(event(2));
  handlers.get("pointerup")(event(2));
  handlers.get("pointermove")(event(1));
  if (handlers.has("lostpointercapture")) handlers.get("lostpointercapture")(event(1));
  handlers.get("pointerup")(event(1));
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(controls.map(([, body]) => body.phase), [0, 1, 3]);
  assert(controls.every(([route, body]) => route === "/api/touch" && body.x === .25 && body.y === .5));
  vm.runInContext("pageSwipe(true); pageSwipe(false);", context);
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(controls.slice(3), [
    ["/api/swipe", {x0: .82, y0: .585, x1: .18, y1: .585, duration: .6}],
    ["/api/swipe", {x0: .18, y0: .585, x1: .82, y1: .585, duration: .6}],
  ]);
  handlers.get("pointerdown")(event(3));
  handlers.get("pointermove")({...event(3), clientX: 75});
  windowHandlers.get("blur")();
  for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(controls.slice(5).map(([, body]) => body.phase), [0, 1, 3],
    `blur must cancel the active pointer after its latest move: ${JSON.stringify(controls.slice(5))}`);
  assert.equal(controls[7][1].x, .75, "blur cancel must use the last real coordinate");
  console.log("WEB_PANEL_POINTER_OWNERSHIP_OK");
}

main().catch(error => { console.error(error); process.exitCode = 1; });
