// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root && root.document) api.start(root);
})(typeof globalThis === "undefined" ? this : globalThis, function () {
  const REGIONS = [[.54, .35, .84, .55], [.15, .59, .84, .79], [.03, .93, .96, .985]];
  const FEATURE_W = 160, FEATURE_H = 48, THRESHOLD = 20, MARGIN = 6, STABLE_MS = 1000;

  function featureDistance(a, b) {
    if (!a || !b || a.length !== b.length || !a.length || a.length % 4 !== 0) return Infinity;
    let total = 0;
    for (let i = 0; i < a.length; i += 4) {
      total += (Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) +
                Math.abs(a[i + 2] - b[i + 2])) / 3;
    }
    return total / (a.length / 4);
  }

  function classify(scores, threshold = THRESHOLD, margin = MARGIN) {
    if (!Array.isArray(scores) || scores.length !== 2 || scores.some(value => !Number.isFinite(value))) return null;
    const order = scores[0] <= scores[1] ? [0, 1] : [1, 0];
    return scores[order[0]] < threshold && scores[order[0]] + margin < scores[order[1]]
      ? order[0] : null;
  }

  class StableCandidate {
    constructor() { this.scene = null; this.started = 0; this.samples = 0; }
    update(scene, now) {
      if (scene === null) { this.reset(); return null; }
      if (scene !== this.scene) { this.scene = scene; this.started = now; this.samples = 1; return null; }
      this.samples++;
      if (this.samples >= 3 && now - this.started >= STABLE_MS) {
        return {scene: this.scene, stable_ms: Math.floor(now - this.started)};
      }
      return null;
    }
    reset() { this.scene = null; this.started = 0; this.samples = 0; }
  }

  function imageFeatures(image, canvas, context) {
    const width = image.naturalWidth, height = image.naturalHeight;
    if (!width || !height) return null;
    canvas.width = FEATURE_W;
    canvas.height = FEATURE_H;
    return REGIONS.map(([left, top, right, bottom]) => {
      context.clearRect(0, 0, FEATURE_W, FEATURE_H);
      context.drawImage(image, Math.floor(left * width), Math.floor(top * height),
        Math.max(1, Math.floor((right - left) * width)),
        Math.max(1, Math.floor((bottom - top) * height)), 0, 0, FEATURE_W, FEATURE_H);
      return context.getImageData(0, 0, FEATURE_W, FEATURE_H).data;
    });
  }

  function scoreFeatures(features, references) {
    return references.map(reference => features.reduce((sum, region, index) =>
      sum + featureDistance(region, reference[index]), 0) / features.length);
  }

  function createStatusNode(doc, meta) {
    const status = doc.createElement("p");
    status.id = "boot60-observer-status";
    status.setAttribute("role", "status");
    status.setAttribute("aria-live", "polite");
    status.style.color = "#f6c957";
    status.style.fontSize = "13px";
    status.style.margin = "8px 0";
    status.textContent = "Browser observer: starting";
    if (meta && meta.parentNode) meta.parentNode.insertBefore(status, meta.nextSibling);
    return status;
  }

  async function loadImage(url) {
    const image = new Image();
    image.src = url;
    if (image.decode) await image.decode();
    else await new Promise((resolve, reject) => {
      image.onload = resolve; image.onerror = reject;
    });
    return image;
  }

  async function start(windowObject) {
    const doc = windowObject.document;
    const screen = doc.getElementById("screen");
    const next = doc.getElementById("boot60-next-home-page");
    const meta = doc.getElementById("meta");
    if (!screen || !next || !meta) return;
    const status = createStatusNode(doc, meta);
    const canvas = doc.createElement("canvas");
    const context = canvas.getContext("2d", {willReadFrequently: true});
    if (!context) return;
    let state = "looking_for_a", identity = null;
    const stable = new StableCandidate();
    const report = async (event, score = null, stableMs = null) => {
      const response = await fetch("/api/boot60/observation", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({event, stream_id: identity.stream_id,
          generation: identity.connection_generation, score, stable_ms: stableMs}),
        cache: "no-store",
      });
      if (!response.ok) throw new Error(`browser observer receipt failed (${response.status})`);
      return response.json();
    };
    try {
      const [refA, refB] = await Promise.all([
        loadImage("/api/boot60/reference/a"), loadImage("/api/boot60/reference/b"),
      ]);
      const references = [imageFeatures(refA, canvas, context), imageFeatures(refB, canvas, context)];
      if (!references[0] || !references[1]) throw new Error("reference image has no pixels");
      status.textContent = "Browser observer: waiting for stable Home A";

      next.addEventListener("click", async event => {
        if (state === "done") return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (state !== "awaiting_trusted_click" || !event.isTrusted || event.detail <= 0) {
          status.textContent = "Browser observer: wait for Home A, then click Next Home Page with the pointer";
          return;
        }
        state = "recording_click";
        try {
          await report("trusted_next_click");
          state = "awaiting_b";
          stable.reset();
          if (typeof windowObject.pageSwipe !== "function") throw new Error("viewer swipe control unavailable");
          windowObject.pageSwipe(true);
          status.textContent = "Browser observer: waiting for stable Home B";
        } catch (error) {
          state = "failed";
          status.textContent = `Browser observer: ${error.message}`;
        }
      }, true);

      async function sample() {
        if (state === "done" || state === "failed") return;
        try {
          const beforeResponse = await fetch("/api/metrics", {cache: "no-store"});
          if (!beforeResponse.ok) throw new Error("panel metrics unavailable");
          const beforeBody = await beforeResponse.json();
          const before = beforeBody.panel || beforeBody;
          if (before.connected !== true || typeof before.stream_id !== "string" ||
              !Number.isInteger(before.connection_generation)) throw new Error("panel stream is not connected");
          if (identity && (identity.stream_id !== before.stream_id ||
              identity.connection_generation !== before.connection_generation)) {
            identity = null;
            stable.reset();
            if (state !== "looking_for_a") {
              state = "failed";
              status.textContent = "Browser observer: panel stream changed during observation";
              return;
            }
          }
          if (screen.naturalWidth > 0 && screen.naturalHeight > 0) {
            const features = imageFeatures(screen, canvas, context);
            const afterResponse = await fetch("/api/metrics", {cache: "no-store"});
            if (!afterResponse.ok) throw new Error("panel metrics unavailable");
            const afterBody = await afterResponse.json();
            const after = afterBody.panel || afterBody;
            if (after.connected !== true || after.stream_id !== before.stream_id ||
                after.connection_generation !== before.connection_generation) {
              identity = null;
              stable.reset();
              if (state !== "looking_for_a") {
                state = "failed";
                status.textContent = "Browser observer: panel stream changed while sampling";
                return;
              }
              throw new Error("panel stream changed while sampling browser image");
            }
            identity = {stream_id: after.stream_id, connection_generation: after.connection_generation};
            const scores = scoreFeatures(features, references);
            const expected = state === "awaiting_b" ? 1 : (state === "looking_for_a" ? null : undefined);
            let scene = classify(scores);
            if (expected !== null && expected !== undefined && scene !== expected) scene = null;
            const candidate = stable.update(scene, performance.now());
            const score = scene === null ? null : scores[scene];
            if (candidate && state === "looking_for_a" && candidate.scene === 0) {
              state = "recording_a";
              await report("home_a_stable", score, candidate.stable_ms);
              state = "awaiting_trusted_click";
              status.textContent = "Home A is stable. Click Next Home Page with the pointer once.";
            } else if (candidate && state === "awaiting_b" && candidate.scene === 1) {
              state = "recording_b";
              await report("home_b_stable", score, candidate.stable_ms);
              state = "done";
              status.textContent = "Browser observer: Home B stable; host receipt recorded";
              return;
            }
          }
        } catch (error) {
          stable.reset();
          if (state === "recording_a" || state === "recording_b") {
            state = "failed";
            status.textContent = `Browser observer: ${error.message}`;
            return;
          }
          if (state !== "awaiting_b") status.textContent = `Browser observer: ${error.message}`;
        }
        windowObject.setTimeout(sample, 200);
      }
      sample();
    } catch (error) {
      state = "failed";
      status.textContent = `Browser observer: ${error.message}`;
    }
  }

  return {REGIONS, FEATURE_W, FEATURE_H, featureDistance, classify, StableCandidate,
    imageFeatures, scoreFeatures, createStatusNode, start};
});
