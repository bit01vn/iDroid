// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

async function main() {
  const elements = new Map();
  const calls = [];
  const element = id => {
    if (!elements.has(id)) elements.set(id, {value: '', disabled: false, hidden: true,
      handlers: new Map(), addEventListener(name, callback) { this.handlers.set(name, callback); },
      checkValidity() {return Number.isFinite(Number(this.value));}});
    return elements.get(id);
  };
  element('location-source').value = 'linux';
  let unavailable = false;
  const context = vm.createContext({document: {getElementById: element}, setTimeout() {},
    boundedFetch: async (route, options) => {
      assert.equal(route, '/api/location');
      if (unavailable) throw new Error('unavailable');
      if (options?.method === 'POST') calls.push(JSON.parse(options.body));
      return {source: 'off', state: 'off'};
    }});
  const html = fs.readFileSync(path.join(__dirname, '../docker/idroid_web_panel/page.html'), 'utf8');
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  assert.equal(scripts.length, 2);
  vm.runInContext(scripts[1][1], context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(element('location-connect').disabled, false);
  assert.equal(element('location-stop').disabled, true);
  await vm.runInContext("configureLocation(locationSource.value)", context);
  assert.deepEqual(calls.pop(), {source: 'linux'});
  element('location-source').value = 'manual';
  element('location-source').handlers.get('change')();
  assert.equal(element('location-manual').hidden, false);
  await vm.runInContext("configureLocation('manual')", context);
  assert.equal(calls.length, 0, 'empty coordinates must not become zero');
  element('location-latitude').value = '0';
  element('location-longitude').value = '0';
  element('location-accuracy').value = '10';
  await vm.runInContext("configureLocation('manual')", context);
  assert.deepEqual(calls.pop(), {source: 'manual', latitude: 0, longitude: 0, accuracy: 10});
  await vm.runInContext("configureLocation('off')", context);
  assert.deepEqual(calls.pop(), {source: 'off'});
  unavailable = true;
  await vm.runInContext('pollLocation()', context);
  assert.equal(element('location-connect').disabled, true);
  assert.match(element('location-message').textContent, /unavailable/);
  console.log('WEB_PANEL_LOCATION_OK');
}
main().catch(error => {console.error(error); process.exitCode = 1;});
