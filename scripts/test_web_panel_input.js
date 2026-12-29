// SPDX-License-Identifier: GPL-3.0-or-later
// Run with node; exercise pointer ordering without a browser or guest.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('docker/idroid_web_panel/page.html', 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const handlers = {};
const img = {addEventListener: (name, cb) => handlers[name] = cb,
  getBoundingClientRect: () => ({left: 0, top: 0, width: 100, height: 100}),
  setPointerCapture() {}};
let nextFrame = 0;
const frames = new Map();
const requests = [];
const context = {document: {getElementById: id => id === 'screen' ? img : {style: {}}},
  AbortController, setTimeout: () => 1, clearTimeout() {},
  requestAnimationFrame: cb => { frames.set(++nextFrame, cb); return nextFrame; },
  cancelAnimationFrame: id => frames.delete(id),
  fetch: async (path, options) => {
    if (path === '/api/touch') requests.push(JSON.parse(options.body));
    return {ok: true, json: async () => ({connected: false})};
  }};
vm.runInNewContext(script, context);
const event = (x, button = 0) => ({pointerId: 7, pointerType: 'mouse', button,
  clientX: x, clientY: 50, preventDefault() {}});
handlers.pointerdown(event(10, 2));
assert.equal(requests.length, 0);
handlers.pointerdown(event(10));
handlers.pointermove(event(20));
handlers.pointermove(event(30));
assert.equal(frames.size, 1);
handlers.pointerup(event(40));
assert.equal(frames.size, 0);
setImmediate(() => {
  assert.deepEqual(requests.map(x => x.phase), [0, 1, 2]);
  assert.equal(requests[1].x, 0.3);
  assert.equal(requests[2].x, 0.4);
});
