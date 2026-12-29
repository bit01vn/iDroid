// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function extractScripts(html) {
  return [...html.matchAll(/<script(?:\s+[^>]*)?>([\s\S]*?)<\/script>/g)].map(m => m[1]);
}

function makeElement(tag = "DIV") {
  const listeners = new Map();
  return {
    tagName: tag,
    style: {},
    dataset: {},
    hidden: false,
    disabled: false,
    textContent: "",
    value: "",
    src: "",
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, []);
      listeners.get(name).push(fn);
    },
    emit(name, event = {}) {
      for (const fn of listeners.get(name) || []) fn(event);
    },
    setAttribute(name, val) {
      if (name === "data-state") this.dataset.state = val;
    },
    getBoundingClientRect: () => ({left: 0, top: 0, width: 200, height: 400}),
    setPointerCapture: () => {},
    getContext: () => ({
      drawImage: () => {},
      getImageData: (_x, _y, w, h) => ({data: new Uint8ClampedArray(w * h * 4)}),
    }),
    play: async () => {},
  };
}

function createHarness(options = {}) {
  const html = fs.readFileSync(path.join(__dirname, "../docker/idroid_web_panel/page.html"), "utf8");
  const scripts = extractScripts(html);
  assert.ok(scripts.length >= 3, "page.html must include the peripherals script");

  const elements = new Map();
  const getEl = id => {
    if (!elements.has(id)) elements.set(id, makeElement());
    return elements.get(id);
  };
  for (const id of [
    "screen", "status", "meta",
    "location-source", "location-message", "location-connect", "location-stop", "location-manual",
    "network-message",
    "peripheral-keyboard-btn", "peripheral-keyboard-status", "peripheral-keyboard-error",
    "peripheral-mouse-btn", "peripheral-mouse-status", "peripheral-mouse-error",
    "peripheral-mic-btn", "peripheral-mic-status", "peripheral-mic-error",
    "peripheral-camera-btn", "peripheral-camera-status", "peripheral-camera-error",
  ]) {
    const el = getEl(id);
    if (id.endsWith("-status")) el.textContent = "Disconnected";
  }

  const windowListeners = new Map();
  const docListeners = new Map();
  const wsSent = [];
  const fetchCalls = [];
  let wsInstance = null;

  class MockWebSocket {
    static OPEN = 1;
    constructor(url) {
      this.url = url;
      this.readyState = MockWebSocket.OPEN;
      this.bufferedAmount = 0;
      wsInstance = this;
    }
    send(data) { wsSent.push(data); }
    close() { this.readyState = 3; }
  }

  class MockAudioContext {
    constructor(cfg) {
      this.sampleRate = (cfg && cfg.sampleRate) || 48000;
      this.state = "running";
      this.destination = {};
      this.closed = false;
    }
    createMediaStreamSource() { return {connect() {}, disconnect() {}}; }
    createScriptProcessor() { return {connect() {}, disconnect() {}, onaudioprocess: null}; }
    async resume() { this.state = "running"; }
    close() { this.closed = true; }
  }

  const context = vm.createContext({
    AbortController,
    ArrayBuffer,
    DataView,
    Float32Array,
    Uint8Array,
    Uint8ClampedArray,
    WebSocket: MockWebSocket,
    AudioContext: MockAudioContext,
    location: {protocol: "http:", host: "127.0.0.1:8080"},
    performance: {now: () => 0},
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    navigator: {
      mediaDevices: {
        getUserMedia: options.getUserMedia || (async () => ({getTracks: () => []})),
      },
    },
    window: {
      addEventListener(name, fn) {
        if (!windowListeners.has(name)) windowListeners.set(name, []);
        windowListeners.get(name).push(fn);
      },
    },
    document: {
      hidden: false,
      getElementById: getEl,
      createElement: tag => makeElement(tag),
      addEventListener(name, fn) {
        if (!docListeners.has(name)) docListeners.set(name, []);
        docListeners.get(name).push(fn);
      },
    },
    fetch: async (route, opts) => {
      fetchCalls.push([route, opts]);
      if (route === "/api/peripherals" && (!opts || !opts.method || opts.method === "GET")) {
        return {
          ok: true,
          json: async () => ({
            keyboard: {state: "disconnected", error: ""},
            mouse: {state: "disconnected", error: ""},
            mic: {state: "disconnected", error: ""},
            camera: {state: "disconnected", error: ""},
          }),
        };
      }
      return {ok: true, json: async () => ({connected: true, frames: 1, width: 100, height: 200, power: true})};
    },
  });

  // Run script 1 (main) and script 3 (peripherals)
  vm.runInContext(scripts[0], context);
  vm.runInContext(scripts[2], context);

  return {
    context,
    getEl,
    wsSent,
    fetchCalls,
    getWs: () => wsInstance,
    emitWindow(name, ev = {}) {
      for (const fn of windowListeners.get(name) || []) fn(ev);
    },
    emitDoc(name, ev = {}) {
      for (const fn of docListeners.get(name) || []) fn(ev);
    },
    parsedWs() {
      return wsSent.filter(m => typeof m === "string").map(m => JSON.parse(m));
    },
  };
}

test("independent toggle states for keyboard, mouse, mic, camera", async () => {
  const h = createHarness();
  await new Promise(r => setImmediate(r));
  await h.context.togglePeripheral("keyboard");
  assert.equal(h.getEl("peripheral-keyboard-status").textContent, "Connected");
  assert.equal(h.getEl("peripheral-keyboard-btn").textContent, "Disconnect");
  assert.equal(h.getEl("peripheral-mouse-status").textContent, "Disconnected");
  assert.equal(h.getEl("peripheral-mic-status").textContent, "Disconnected");
  assert.equal(h.getEl("peripheral-camera-status").textContent, "Disconnected");

  await h.context.togglePeripheral("mouse");
  assert.equal(h.getEl("peripheral-keyboard-status").textContent, "Connected");
  assert.equal(h.getEl("peripheral-mouse-status").textContent, "Connected");

  await h.context.togglePeripheral("keyboard");
  assert.equal(h.getEl("peripheral-keyboard-status").textContent, "Disconnected");
  assert.equal(h.getEl("peripheral-mouse-status").textContent, "Connected");
});

test("keyboard HID mapping including Meta -> 0xE3, input ignore, and blur/disconnect release", async () => {
  const h = createHarness();
  await h.context.togglePeripheral("keyboard");
  h.wsSent.length = 0;

  // Typing in an input must be ignored
  h.emitWindow("keydown", {code: "KeyA", target: {tagName: "INPUT"}, preventDefault() {}});
  assert.equal(h.parsedWs().length, 0);

  // KeyA and MetaLeft
  h.emitWindow("keydown", {code: "KeyA", target: {tagName: "BODY"}, preventDefault() {}});
  h.emitWindow("keydown", {code: "MetaLeft", target: {tagName: "BODY"}, preventDefault() {}});
  // Repeat KeyA should be suppressed
  h.emitWindow("keydown", {code: "KeyA", target: {tagName: "BODY"}, preventDefault() {}});

  let msgs = h.parsedWs();
  assert.deepEqual(msgs, [
    {type: "hid_key", page: 7, usage: 0x04, down: 1},
    {type: "hid_key", page: 7, usage: 0xE3, down: 1},
  ]);

  // Blur releases all held keys
  h.wsSent.length = 0;
  h.emitWindow("blur");
  msgs = h.parsedWs();
  assert.deepEqual(msgs, [
    {type: "hid_key", page: 7, usage: 0x04, down: 0},
    {type: "hid_key", page: 7, usage: 0xE3, down: 0},
  ]);
});

test("mouse pointer/wheel forwarding when connected vs touch when disconnected", async () => {
  const h = createHarness();
  const screen = h.getEl("screen");

  // Disconnected: touch events sent over WS as phase 0
  screen.emit("pointerdown", {pointerId: 1, pointerType: "touch", button: 0, clientX: 50, clientY: 100, preventDefault() {}});
  assert.ok(h.parsedWs().some(m => m.phase === 0 && m.x === 0.25 && m.y === 0.25));

  // Connect mouse
  h.wsSent.length = 0;
  await h.context.togglePeripheral("mouse");
  h.wsSent.length = 0;

  screen.emit("pointerdown", {pointerId: 2, pointerType: "mouse", button: 0, buttons: 1, clientX: 100, clientY: 200, preventDefault() {}});
  screen.emit("wheel", {deltaX: 2, deltaY: -10, preventDefault() {}});
  const msgs = h.parsedWs();
  assert.ok(msgs.some(m => m.type === "hid_pointer" && m.buttons === 1 && m.x === 0.5 && m.y === 0.5));
  assert.ok(msgs.some(m => m.type === "hid_wheel" && m.dx === 2 && m.dy === -10));

  // Disconnect releases mouse buttons
  h.wsSent.length = 0;
  await h.context.togglePeripheral("mouse");
  assert.ok(h.parsedWs().some(m => m.type === "hid_pointer" && m.buttons === 0));
});

test("mic and camera error handling and track.stop() on disconnect", async () => {
  // Error case
  const errHarness = createHarness({
    getUserMedia: async () => {
      const e = new Error("Permission denied");
      e.name = "NotAllowedError";
      throw e;
    },
  });
  await errHarness.context.togglePeripheral("mic");
  assert.equal(errHarness.getEl("peripheral-mic-status").textContent, "Error");
  assert.match(errHarness.getEl("peripheral-mic-error").textContent, /permission denied/i);

  await errHarness.context.togglePeripheral("camera");
  assert.equal(errHarness.getEl("peripheral-camera-status").textContent, "Error");
  assert.match(errHarness.getEl("peripheral-camera-error").textContent, /permission denied/i);

  // Success + stop() on disconnect
  let micStopped = false;
  let camStopped = false;
  const okHarness = createHarness({
    getUserMedia: async constraints => ({
      getTracks: () => [{
        stop() {
          if (constraints.audio) micStopped = true;
          if (constraints.video) camStopped = true;
        },
      }],
    }),
  });
  await new Promise(r => setImmediate(r));
  await okHarness.context.togglePeripheral("mic");
  assert.equal(okHarness.getEl("peripheral-mic-status").textContent, "Connected");
  await new Promise(r => setImmediate(r));
  await okHarness.context.togglePeripheral("mic");
  assert.equal(micStopped, true);

  await okHarness.context.togglePeripheral("camera");
  assert.equal(okHarness.getEl("peripheral-camera-status").textContent, "Connected");
  await okHarness.context.togglePeripheral("camera");
  assert.equal(camStopped, true);
});

test("binary frame encoders produce valid PCM16 and NV12 headers", () => {
  const h = createHarness();
  const pcmBuf = h.context.encodeMicPcm16Frame(new Float32Array([0.5, -0.5]), 48000);
  const pcmView = new DataView(pcmBuf);
  assert.equal(pcmView.getUint8(0), 0x01);
  assert.equal(pcmBuf.byteLength, 1 + 2 * 4);

  const rgba = new Uint8ClampedArray(4 * 4 * 4);
  const nv12Buf = h.context.rgbaToNv12Frame(rgba, 4, 4);
  const nv12View = new DataView(nv12Buf);
  assert.equal(nv12View.getUint8(0), 0x02);
  assert.equal(nv12View.getUint32(1, true), 4);
  assert.equal(nv12View.getUint32(5, true), 4);
  assert.equal(nv12Buf.byteLength, 9 + 4 * 4 * 3 / 2);
});
