// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
const assert = require("node:assert/strict");
const observer = require("../docker/idroid_web_panel/boot60_browser_observer.js");

const solid = (value) => Uint8ClampedArray.from({length: 12}, (_, index) => index % 4 === 3 ? 255 : value);
assert.equal(observer.featureDistance(solid(12), solid(12)), 0);
assert.equal(observer.featureDistance(solid(0), solid(30)), 30);
assert.equal(observer.classify([1, 10]), 0);
assert.equal(observer.classify([20, 40]), null, "threshold is strict");
assert.equal(observer.classify([10, 15]), null, "margin is strict");
assert.equal(observer.classify([Infinity, 1]), null);

const stable = new observer.StableCandidate();
assert.equal(stable.update(0, 100), null);
assert.equal(stable.update(0, 500), null);
assert.equal(stable.update(1, 700), null, "scene change restarts stability window");
assert.equal(stable.update(1, 1200), null);
assert.equal(stable.update(1, 1800).scene, 1);
stable.update(null, 1900);
assert.equal(stable.scene, null, "unmatched frame resets candidate");
const inserted = [];
const meta = {textContent: "live frame count", nextSibling: {},
  parentNode: {insertBefore: (node, sibling) => inserted.push([node, sibling])}};
const status = observer.createStatusNode({
  createElement: () => ({style: {}, setAttribute(name, value) { this[name] = value; }}),
}, meta);
assert.notEqual(status, meta);
assert.equal(status.id, "boot60-observer-status");
assert.equal(meta.textContent, "live frame count", "existing viewer metadata remains untouched");
assert.deepEqual(inserted, [[status, meta.nextSibling]]);
console.log("BOOT60_BROWSER_OBSERVER_POLICY_OK");
