// SPDX-License-Identifier: GPL-3.0-or-later
// Run with node; exercise pointer ordering without a browser or guest.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('docker/idroid_web_panel/page.html', 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const tick = () => new Promise(resolve => setImmediate(resolve));
const event = (x, button = 0) => ({pointerId: 7, pointerType: 'mouse', button,
  clientX: x, clientY: 50, preventDefault() {}});

function setup(socketEnabled = false) {
  const handlers = {}, windowHandlers = {}, documentHandlers = {}, requests = [], pending = [];
  let now = 0, nextTimer = 1;
  const timers = new Map();
  const advance = ms => {
    const target = now + ms;
    for (;;) {
      const due = [...timers.entries()].filter(([, timer]) => timer.at <= target)
        .sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      const [id, timer] = due;
      timers.delete(id);
      now = timer.at;
      timer.callback();
    }
    now = target;
  };
  const meta = {style: {}, textContent: ''};
  const img = {addEventListener: (name, cb) => handlers[name] = cb,
    getBoundingClientRect: () => ({left: 0, top: 0, width: 100, height: 100}),
    setPointerCapture() {}};
  const context = {window: {addEventListener: (name, cb) => windowHandlers[name] = cb},
    document: {hidden: false, addEventListener: (name, cb) => documentHandlers[name] = cb,
      getElementById: id => id === 'screen' ? img : meta},
    AbortController,
    Date: {now: () => now}, performance: {now: () => now},
    setTimeout: (callback, delay) => {
      const id = nextTimer++;
      timers.set(id, {at: now + Math.max(0, delay), callback});
      return id;
    },
    clearTimeout: id => timers.delete(id),
    fetch: (path, options) => {
      if (path !== '/api/touch' && path !== '/api/key')
        return Promise.resolve({ok: true, json: async () => ({connected: false})});
      requests.push({path, body: JSON.parse(options.body)});
      return new Promise((resolve, reject) => pending.push({resolve, reject}));
    }};
  const sockets = [];
  if (socketEnabled) {
    context.location = {protocol: 'http:', host: 'example.test'};
    context.WebSocket = class {
      static OPEN = 1;
      constructor(url) { this.url = url; this.readyState = 0; this.bufferedAmount = 0; this.sent = []; sockets.push(this); }
      send(data) { this.sent.push(JSON.parse(data)); }
      close() { this.readyState = 3; if (this.onclose) this.onclose(); }
      open() { this.readyState = 1; if (this.onopen) this.onopen(); }
      message(value) { this.onmessage({data: JSON.stringify(value)}); }
    };
  }
  vm.runInNewContext(script, context);
  return {handlers, windowHandlers, documentHandlers, requests, pending, meta, context, sockets, advance};
}
async function finish(env, ok = true) {
  env.pending.shift().resolve({ok, status: ok ? 204 : 500});
  await tick();
}

(async () => {
  const env = setup(), h = env.handlers;
  h.pointerdown(event(10, 2));
  assert.equal(env.requests.length, 0);
  h.pointerdown(event(10));
  h.pointermove(event(20));
  h.pointermove(event(30));
  assert.deepEqual(env.requests.map(r => r.body.phase), [0]);
  await finish(env);
  // The latest move starts as soon as down completes, without a paint callback.
  assert.deepEqual(env.requests.map(r => r.body.phase), [0, 1]);
  assert.equal(env.requests[1].body.x, .3);
  h.pointermove(event(40));
  h.pointermove(event(50));
  h.pointerup(event(60));
  await finish(env);
  assert.equal(env.requests[2].body.x, .5);
  await finish(env);
  assert.deepEqual(env.requests.map(r => r.body.phase), [0, 1, 1, 2]);
  assert.equal(env.requests[3].body.x, .6);
  await finish(env);

  // With no request in flight, a move starts immediately, without waiting
  // for requestAnimationFrame (which may be throttled or never run).
  const idle = setup(), i = idle.handlers;
  i.pointerdown(event(10));
  await finish(idle);
  i.pointermove(event(25));
  assert.equal(idle.requests.length, 2);
  assert.equal(idle.requests[1].body.x, .25);
  i.pointerup(event(30));
  await finish(idle);
  await finish(idle);

  // Moves never cross a key or a release and a following pointer down.
  const ordered = setup(), o = ordered.handlers;
  o.pointerdown(event(10));
  o.pointermove(event(20));
  ordered.context.sendKey('home');
  o.pointermove(event(30));
  o.pointerup(event(40));
  o.pointerdown(event(50));
  for (let i = 0; i < 5; i++) await finish(ordered);
  assert.deepEqual(ordered.requests.map(r => r.path === '/api/key' ? 'key' : r.body.phase),
    [0, 1, 2, 'key', 0]);

  // Socket sends are ordered and a queued HTTP control waits for the release ACK.
  const ws = setup(true), w = ws.handlers, socket = ws.sockets[0];
  assert.equal(socket.url, 'ws://example.test/input');
  socket.open();
  w.pointerdown(event(10));
  w.pointermove(event(20));
  ws.context.sendKey('home');
  w.pointerup(event(30));
  assert.deepEqual(socket.sent.map(x => x.phase), [0, 1, 2]);
  await tick();
  assert.equal(ws.requests.length, 0);
  socket.message({phase: 3, ok: true});
  await tick();
  assert.equal(ws.requests.length, 0);
  socket.message({phase: 2, ok: true});
  await tick();
  assert.equal(ws.requests[0].path, '/api/key');
  await finish(ws);

  // A synthetic 1 kHz burst forwards the first move immediately, then at
  // most one move per 60 Hz interval, retaining the newest pending position.
  const cadence = setup(true), ch = cadence.handlers, cs = cadence.sockets[0];
  cs.open();
  ch.pointerdown(event(10));
  ch.pointermove(event(1));
  assert.deepEqual(cs.sent.map(x => x.phase), [0, 1]);
  assert.equal(cs.sent[1].x, .01);
  for (let ms = 1; ms <= 100; ms++) {
    cadence.advance(1);
    ch.pointermove(event(ms));
  }
  const inBurst = cs.sent.filter(x => x.phase === 1);
  assert.ok(inBurst.length <= 7, `forwarded ${inBurst.length} moves in 100 ms`);
  cadence.advance(17);
  assert.equal(cs.sent.filter(x => x.phase === 1).at(-1).x, 1);

  // Release bypasses the cadence timer and sends the latest pending move first.
  const release = setup(true), rh = release.handlers, rs = release.sockets[0];
  rs.open();
  rh.pointerdown(event(10));
  rh.pointermove(event(20));
  rh.pointermove(event(70));
  rh.pointerup(event(80));
  assert.deepEqual(rs.sent.slice(-2).map(x => x.phase), [1, 2]);
  assert.equal(rs.sent.at(-2).x, .7);

  // Pointercancel location is synthetic; cancel uses the last real coordinate.
  const cancelled = setup(true), kh = cancelled.handlers, ks = cancelled.sockets[0];
  ks.open();
  kh.pointerdown(event(10));
  kh.pointermove(event(60));
  kh.pointermove(event(70));
  kh.pointercancel(event(0));
  assert.deepEqual(ks.sent.slice(-2).map(x => x.phase), [1, 3]);
  assert.equal(ks.sent.at(-1).x, .7);

  // Under socket backpressure keep only the newest unsent move and release.
  const backed = setup(true), bk = backed.handlers, sk = backed.sockets[0];
  sk.open();
  bk.pointerdown(event(10));
  sk.bufferedAmount = 20000;
  bk.pointermove(event(20));
  bk.pointermove(event(40));
  bk.pointerup(event(50));
  assert.deepEqual(sk.sent.map(x => x.phase), [0]);
  sk.bufferedAmount = 0;
  vm.runInNewContext('drainSocket()', backed.context);
  assert.deepEqual(sk.sent.map(x => x.phase), [0, 1, 2]);
  assert.equal(sk.sent[1].x, .4);
  sk.message({phase: 2, ok: true});

  // A clean idle close must restore WS before the next gesture, with backoff.
  const idleClose = setup(true);
  idleClose.sockets[0].open();
  idleClose.sockets[0].close();
  idleClose.advance(499);
  assert.equal(idleClose.sockets.length, 1);
  idleClose.advance(1);
  assert.equal(idleClose.sockets.length, 2);
  const reopened = idleClose.sockets[1];
  reopened.open();
  idleClose.handlers.pointerdown(event(10));
  idleClose.handlers.pointerup(event(20));
  assert.deepEqual(reopened.sent.map(x => x.phase), [0, 2]);
  assert.equal(idleClose.requests.length, 0);
  reopened.message({phase: 2, ok: true});

  // A failing connection backs off; opening successfully resets that delay.
  const retry = setup(true);
  retry.sockets[0].close();
  retry.advance(500);
  retry.sockets[1].close();
  retry.advance(999);
  assert.equal(retry.sockets.length, 2);
  retry.advance(1);
  retry.sockets[2].open();
  retry.sockets[2].close();
  retry.advance(500);
  assert.equal(retry.sockets.length, 4);

  // Hidden tabs leave an idle closed connection alone until visible again.
  const asleep = setup(true);
  asleep.sockets[0].open();
  asleep.context.document.hidden = true;
  asleep.sockets[0].close();
  asleep.advance(10000);
  assert.equal(asleep.sockets.length, 1);
  asleep.context.document.hidden = false;
  asleep.documentHandlers.visibilitychange();
  assert.equal(asleep.sockets.length, 2);

  // Closing mid-gesture clears it without replaying the input over HTTP.
  const broken = setup(true), b = broken.handlers, bs = broken.sockets[0];
  bs.open();
  b.pointerdown(event(10));
  b.pointermove(event(30));
  bs.close();
  b.pointerup(event(40));
  b.pointerdown(event(50));
  await tick();
  assert.equal(broken.requests.length, 0);
  assert.deepEqual(bs.sent.map(x => x.phase), [0, 1]);
  broken.advance(10000);
  assert.equal(broken.sockets.length, 1, 'uncertain input must not reconnect or replay');

  // An absent release ACK cannot release queued HTTP controls or trigger replay.
  const timeout = setup(true), th = timeout.handlers, ts = timeout.sockets[0];
  ts.open();
  th.pointerdown(event(10));
  timeout.context.sendKey('home');
  th.pointerup(event(30));
  vm.runInNewContext('socketFailure()', timeout.context);
  await tick();
  assert.equal(timeout.requests.length, 0);
  th.pointerdown(event(40));
  assert.deepEqual(ts.sent.map(x => x.phase), [0, 2]);

  // If the socket is not yet open the complete gesture uses HTTP.
  const fallback = setup(true), fb = fallback.handlers;
  fb.pointerdown(event(10));
  fallback.sockets[0].open();
  fb.pointermove(event(20));
  fb.pointerup(event(30));
  for (let n = 0; n < 3; n++) await finish(fallback);
  assert.deepEqual(fallback.requests.map(r => r.body.phase), [0, 1, 2]);
  assert.equal(fallback.sockets[0].sent.length, 0);

  // Losing focus cancels HTTP contact once, after queued moves and before controls.
  const lost = setup(), lh = lost.handlers;
  lost.windowHandlers.blur();
  lost.documentHandlers.visibilitychange();
  assert.equal(lost.requests.length, 0);
  lh.pointerdown(event(10));
  lh.pointermove(event(70));
  lost.context.sendKey('home');
  lost.windowHandlers.blur();
  lost.context.document.hidden = true;
  lost.documentHandlers.visibilitychange();
  lh.pointerup(event(90));
  lh.lostpointercapture(event(90));
  for (let n = 0; n < 4; n++) await finish(lost);
  assert.deepEqual(lost.requests.map(r => r.path === '/api/key' ? 'key' : r.body.phase), [0, 1, 3, 'key']);
  assert.equal(lost.requests[2].body.x, .7);

  // A hidden page cancels WS contact once and holds commands for cancel ACK.
  const hidden = setup(true), hh = hidden.handlers, hs = hidden.sockets[0];
  hs.open();
  hidden.windowHandlers.blur();
  assert.equal(hs.sent.length, 0);
  hh.pointerdown(event(10));
  hh.pointermove(event(60));
  hidden.context.sendKey('home');
  hidden.context.document.hidden = true;
  hidden.documentHandlers.visibilitychange();
  hidden.windowHandlers.blur();
  hh.pointerup(event(90));
  hh.lostpointercapture(event(90));
  assert.deepEqual(hs.sent.map(x => x.phase), [0, 1, 3]);
  assert.equal(hs.sent[2].x, .6);
  await tick();
  assert.equal(hidden.requests.length, 0);
  hs.message({phase: 3, ok: true});
  await tick();
  assert.equal(hidden.requests[0].path, '/api/key');
  await finish(hidden);

  // A failed request clears queued input, cancels at the latest position and
  // ignores the old pointer's release, rather than replaying stale moves.
  const failed = setup(), f = failed.handlers;
  await tick();
  f.pointerdown(event(10));
  f.pointermove(event(80));
  f.pointerup(event(90));
  await finish(failed, false);
  assert.deepEqual(failed.requests.map(r => r.body.phase), [0, 3]);
  assert.equal(failed.requests[1].body.x, .8);
  f.pointerup(event(90));
  await finish(failed);
  assert.equal(failed.requests.length, 2);
  assert.match(failed.meta.textContent, /Input failed/);
})().catch(error => { console.error(error); process.exitCode = 1; });
