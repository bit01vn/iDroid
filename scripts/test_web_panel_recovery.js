// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function main() {
  const handlers = new Map();
  const windowHandlers = new Map();
  const documentHandlers = new Map();
  const timers = new Map();
  const elements = {screen: {addEventListener: (name, fn) => handlers.set(name, fn),
      setPointerCapture() {}, getBoundingClientRect: () => ({left: 0, top: 0, width: 100, height: 200})},
    status: {style: {}}, meta: {style: {}}};
  let identifier = 0;
  let rejectControl = false;
  const calls = [];
  const context = vm.createContext({
    AbortController,
    window: {addEventListener: (name, fn) => windowHandlers.set(name, fn)},
    document: {getElementById: name => elements[name],
      addEventListener: (name, fn) => documentHandlers.set(name, fn)},
    setTimeout: (fn, delay) => { timers.set(++identifier, {fn, delay}); return identifier; },
    clearTimeout: id => timers.delete(id),
    fetch: async (route, options) => {
      calls.push([route, options]);
      return {ok: !(rejectControl && route === "/api/key"), status: 503,
        json: async () => ({connected: true, frames: 2, width: 720, height: 1096, power: true})};
    },
  });
  const html = fs.readFileSync(path.join(__dirname, "../docker/idroid_web_panel/page.html"), "utf8");
  vm.runInContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(typeof handlers.get("error"), "function", "stream errors must trigger recovery");
  handlers.get("error")();
  handlers.get("error")();
  assert.equal([...timers.values()].filter(timer => timer.delay === 500).length, 1);
  await vm.runInContext("pollStatus()", context);
  assert.equal(elements.status.style.display, "flex", "API readiness cannot hide a broken stream");
  const retry = [...timers.values()].find(timer => timer.delay === 500);
  retry.fn();
  assert.match(elements.screen.src, /^\/stream\.mjpg\?retry=/);
  handlers.get("load")();
  assert.equal(elements.status.style.display, "none");
  rejectControl = true;
  vm.runInContext("sendKey('home'); pageSwipe(true)", context);
  await new Promise(resolve => setImmediate(resolve));
  assert(!calls.some(([route]) => route === "/api/swipe"), "failed controls must drop stale gestures");
  assert(calls.some(([route, options]) => route === "/api/touch" && JSON.parse(options.body).phase === 3));
  assert(calls.every(([, options]) => options.signal), "HTTP requests need a bounded deadline");
  handlers.get("pointerdown")({pointerId: 4, clientX: 10, clientY: 20, preventDefault() {}});
  handlers.get("pointermove")({pointerId: 4, clientX: 70, clientY: 40, preventDefault() {}});
  windowHandlers.get("blur")();
  await new Promise(resolve => setImmediate(resolve));
  const tail = calls.filter(([route, options]) => route === "/api/touch")
    .slice(-3).map(([, options]) => JSON.parse(options.body));
  assert.deepEqual(tail.map(body => body.phase), [0, 1, 3],
    "blur must preserve move-before-cancel recovery ordering");
  assert.equal(tail[2].x, .7, "blur cancellation must use the last pointer coordinate");
  console.log("WEB_PANEL_RECOVERY_OK");
}
main().catch(error => {console.error(error); process.exitCode = 1;});
