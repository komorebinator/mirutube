// network_button and network_card: how fast this device reaches MiruTube over the
// home network, both ways, and what that means for this library
// (behaviour#speed-test). Measured through server#speed_test over the HTTP or
// HTTPS the page itself uses, so what is measured is the way a video takes.
// A video is compared by its average bitrate, with half as much again to
// spare (decisions#speed-against-library).

import { $, el } from "./dom.js";
import { idUrl } from "./api.js";
import { state, listen, loadCatalogue, watchHref } from "./state.js";
import { thumbBox } from "./home.js";
import { t, tn, formatNumber } from "./i18n.js";

const WARMUP = 1000;             // ms left out at the start of each half, while the connection speeds up
const MEASURE = 8000;            // ms each half is measured for, after the warm-up
const SHOW_EVERY = 250;          // ms between updates of the speed shown while it is measured
const MARGIN = 1.5;              // what a video needs: its average bitrate and half as much again
const MAX_CARDS = 6;             // cards listed at most; how many more there are is said after them
const UPLOAD_EXAMPLE = 10e9;     // bytes the upload speed is told as the time of
const FIRST_PART = 256 * 1024;   // bytes in the first part of the upload; each part grows while it is quick
const LAST_PART = 32 * 1024 * 1024;
// Mbit/s from which a speed is yellow, and from which it is green
// (decisions#speed-colours): what a 4K release from the web needs, and what
// the heaviest 4K Blu-ray remuxes need, each with MARGIN to spare
const FAIR = 30, FAST = 120;

const card = $("network-card");
let running = null;              // the AbortController of the measurement under way
let result = null;               // {down, up} in Mbit/s, once a measurement is done

// ------------------------------------------------------------- measuring

const mbits = (bytes, ms) => (ms > 0 ? (bytes * 8) / (ms / 1000) / 1e6 : 0);

// Download: random bytes read for WARMUP + MEASURE; the speed is of what came
// after the warm-up.
async function measureDown(signal, show) {
  const res = await fetch("/api/speed/down?t=" + Date.now(), { cache: "no-store", signal });
  if (!res.ok || !res.body) throw new Error("download " + res.status);
  const reader = res.body.getReader();
  const start = performance.now();
  let bytes = 0, base = null, shown = start;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      const now = performance.now();
      if (base === null && now - start >= WARMUP) base = { bytes, time: now };
      if (base && now - shown >= SHOW_EVERY) {
        shown = now;
        show(mbits(bytes - base.bytes, now - base.time));
      }
      if (now - start >= WARMUP + MEASURE) break;
    }
  } finally {
    reader.cancel().catch(() => {});
  }
  const now = performance.now();
  // a network so slow that the warm-up took everything: measured whole
  return base && now > base.time ? mbits(bytes - base.bytes, now - base.time) : mbits(bytes, now - start);
}

// Random bytes to send, made once: filled 64 KB at a time, the most
// getRandomValues gives in one call.
let payload = null;
function randomBytes() {
  if (payload) return payload;
  payload = new Uint8Array(LAST_PART);
  const block = new Uint8Array(65536);
  for (let i = 0; i < 16; i++) {
    crypto.getRandomValues(block);
    payload.set(block, i * block.length);
  }
  for (let at = 1 << 20; at < LAST_PART; at *= 2) payload.copyWithin(at, 0, at);
  return payload;
}

// Upload: parts sent one after another for WARMUP + MEASURE, each larger
// while one takes less than half a second; the speed is of the parts started
// after the warm-up.
async function measureUp(signal, show) {
  const bytes = randomBytes();
  const start = performance.now();
  let size = FIRST_PART, all = 0, counted = 0, countFrom = null;
  while (performance.now() - start < WARMUP + MEASURE) {
    const sent = performance.now();
    const res = await fetch("/api/speed/up", {
      // the bytes themselves, not a Blob of them: a browser keeps every Blob
      // made until it is collected, and on a fast network a few seconds of
      // them filled its storage and failed the request
      method: "POST", body: bytes.subarray(0, size),
      headers: { "Content-Type": "application/octet-stream" }, cache: "no-store", signal,
    });
    if (!res.ok) throw new Error("upload " + res.status);
    await res.arrayBuffer();
    const now = performance.now();
    all += size;
    if (sent - start >= WARMUP) {
      if (countFrom === null) countFrom = sent;
      counted += size;
      show(mbits(counted, now - countFrom));
    }
    if (now - sent < 500 && size < LAST_PART) size *= 2;
  }
  const now = performance.now();
  return counted ? mbits(counted, now - countFrom) : mbits(all, now - start);
}

async function run() {
  if (running) return;
  const controller = running = new AbortController();
  result = null;
  render();
  try {
    if (!state.catalogue) loadCatalogue().catch((e) => console.error(e));
    measuring("down");
    const down = await measureDown(controller.signal, (v) => follow("down", v));
    result = { down, up: null };
    showSpeed("network-down", down);
    measuring("up");
    const up = await measureUp(controller.signal, (v) => follow("up", v));
    result = { down, up };
    if (!state.catalogue) await loadCatalogue();
  } catch (e) {
    if (controller.signal.aborted) return;
    console.error(e);
    result = null;
    $("network-error").textContent = t("The measurement failed: the server could not be reached.");
    $("network-error").hidden = false;
  } finally {
    if (running === controller) running = null;
    render();
  }
}

// ----------------------------------------------------------- the speedometer

// The marks of its scale, each as far from the next as any other, so the low
// speeds have as much room as the high ones; the needle moves in a straight
// line between two marks.
const MARKS = [0, 5, 10, 50, 100, 250, 500, 750, 1000];
const CX = 150, CY = 150;        // the centre of the arc, in the drawing's units
const SWEEP = 270, FROM = 135;   // degrees the arc covers, and where it starts: bottom left
const INNER = 117;               // the inner edge of the arc, which the glow fills up to
const LABELS = 94;               // the radius the marks' figures stand at
const WAYS = {
  down: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" '
    + 'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9.5"/>'
    + '<path d="M12 7v10M8 13l4 4 4-4"/></svg>',
  up: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor" '
    + 'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9.5"/>'
    + '<path d="M12 17V7M8 11l4-4 4 4"/></svg>',
};

let target = 0;                  // where the needle goes, as a share of the arc
let shown = 0;                   // where it is now
let frame = null;

function share(v) {
  if (!(v > 0)) return 0;
  for (let i = 0; i < MARKS.length - 1; i++) {
    if (v < MARKS[i + 1]) return (i + (v - MARKS[i]) / (MARKS[i + 1] - MARKS[i])) / (MARKS.length - 1);
  }
  return 1;
}

const point = (degrees, r) => {
  const a = (degrees * Math.PI) / 180;
  return (CX + r * Math.cos(a)).toFixed(2) + " " + (CY + r * Math.sin(a)).toFixed(2);
};

function drawTicks() {
  const ns = "http://www.w3.org/2000/svg";
  $("network-gauge-ticks").replaceChildren(...MARKS.map((m, i) => {
    const [x, y] = point(FROM + (SWEEP * i) / (MARKS.length - 1), LABELS).split(" ");
    const text = document.createElementNS(ns, "text");
    text.setAttribute("x", x);
    text.setAttribute("y", y);
    text.textContent = String(m);  // `1000`, as a scale writes it
    text.style.setProperty("--i", i);  // the order the marks come in
    return text;
  }));
}

// The needle, the arc filled up to it, the glow behind, and the marks it has
// passed — eased toward where the speed is, as a needle moves.
function drawGauge() {
  shown += (target - shown) * 0.18;
  if (Math.abs(target - shown) < 0.0005) shown = target;
  const degrees = FROM + SWEEP * shown;
  $("network-gauge-fill").setAttribute("stroke-dasharray", shown.toFixed(4) + " 1");
  $("network-gauge-needle").setAttribute("transform", `rotate(${degrees.toFixed(2)} ${CX} ${CY})`);
  $("network-gauge-glow").setAttribute("d", shown > 0.001
    ? `M ${CX} ${CY} L ${point(FROM, INNER)} A ${INNER} ${INNER} 0 ${SWEEP * shown > 180 ? 1 : 0} 1 ${point(degrees, INNER)} Z`
    : "");
  const ticks = $("network-gauge-ticks").children;
  for (let i = 0; i < ticks.length; i++) {
    ticks[i].classList.toggle("passed", shown >= i / (MARKS.length - 1) - 0.0001 && shown > 0);
  }
  frame = shown === target ? null : requestAnimationFrame(drawGauge);
}

function moveNeedle(v) {
  target = share(v);
  if (frame === null) frame = requestAnimationFrame(drawGauge);
}

// The way now measured: the needle back at 0, its icon under the figures,
// and its panel lit.
function measuring(way) {
  moveNeedle(0);
  $("network-gauge-value").textContent = gaugeNumber(0);
  $("network-gauge-way").innerHTML = WAYS[way];
  for (const w of ["down", "up"]) $("network-" + w).closest(".speed-meter").classList.toggle("active", w === way);
}

function follow(way, v) {
  moveNeedle(v);
  $("network-gauge-value").textContent = gaugeNumber(v);
  showSpeed("network-" + way, v);
}

// `8.35`, `86.4`, `940`
function gaugeNumber(v) {
  return formatNumber(v, v < 10 ? 2 : v < 100 ? 1 : 0);
}

// ----------------------------------------------------------------- showing

function speedText(v) {
  return t("{} Mbit/s", formatNumber(v, v < 10 ? 1 : 0));
}

// A speed on its panel, `24 Mbit/s`: the number coloured by how fast it is
// (decisions#speed-colours), the unit smaller.
function showSpeed(id, v) {
  const [before, after] = t("{} Mbit/s", "\u0000").split("\u0000");
  const number = el("span", { class: "speed-number", text: formatNumber(v, v < 10 ? 1 : 0) });
  number.dataset.level = level(v);
  const unit = (text) => (text.trim() ? el("span", { class: "speed-unit", text }) : text);
  $(id).replaceChildren(unit(before), number, unit(after));
}

// `slow`, `fair` or `fast` (decisions#speed-colours); "" before anything is
// measured.
function level(v) {
  if (!(v > 0)) return "";
  return v < FAIR ? "slow" : v < FAST ? "fair" : "fast";
}

// `<1 min`, `25 min`, `2 h 10 min`
function duration(seconds) {
  const minutes = Math.round(seconds / 60);
  if (minutes < 1) return t("<1 min");
  if (minutes < 60) return t("{} min", formatNumber(minutes));
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return m ? t("{} h {} min", formatNumber(h), formatNumber(m)) : t("{} h", formatNumber(h));
}

// What the library holds that `down` Mbit/s would not play smoothly: a
// playlist once, with how many of its videos are too heavy and what the
// heaviest needs; a video outside any playlist on its own. Heaviest first.
function tooHeavy(down) {
  const cat = state.catalogue;
  if (!cat) return [];
  const needs = (v) => (v.playable && v.bitrate ? (v.bitrate * MARGIN) / 1e6 : 0);
  const items = [];
  for (const p of cat.playlists) {
    const heavy = p.videos.map((id) => cat.videos[id]).filter((v) => v && needs(v) > down);
    if (heavy.length) {
      items.push({ playlist: p, count: heavy.length, need: Math.max(...heavy.map(needs)), video: heavy[0].id });
    }
  }
  for (const id of cat.standalone) {
    const v = cat.videos[id];
    if (v && needs(v) > down) items.push({ video: id, title: v.title, need: needs(v) });
  }
  return items.sort((a, b) => b.need - a.need);
}

function heavyCard(item) {
  const p = item.playlist;
  const needText = t("needs {}", speedText(item.need));
  const label = p
    ? t("{} of {} · up to {}", formatNumber(item.count), tn(p.videos.length, "{} video", "{} videos"), speedText(item.need))
    : needText;
  const link = el("a", { class: "card-link", href: watchHref(item.video) },
    thumbBox(p ? p.videos[0] : item.video, { small: true }),
    el("div", { class: "card-title", text: p ? p.title : item.title, title: p ? p.title : item.title }),
    el("div", { class: "card-label", text: label }));
  link.addEventListener("click", close);
  return el("div", { class: "card" }, link);
}

function renderVerdict() {
  const box = $("network-verdict");
  if (!result) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const cat = state.catalogue;
  if (!cat || !Object.keys(cat.videos).length) {
    box.replaceChildren(el("p", { class: "speed-line", text: t("The library has no videos to compare with yet.") }));
    return;
  }
  const heavy = tooHeavy(result.down);
  if (!heavy.length) {
    box.replaceChildren(el("p", { class: "speed-line good",
      text: t("The network looks fast enough for any video in the library.") }));
    return;
  }
  const shown = heavy.slice(0, MAX_CARDS);
  const parts = [
    el("p", { class: "speed-line", text: t("Too heavy for this speed — these may stop to load as they play:") }),
    el("div", { class: "speed-cards" }, ...shown.map(heavyCard)),
  ];
  if (heavy.length > shown.length) {
    parts.push(el("p", { class: "muted small", text: tn(heavy.length - shown.length, "and {} more", "and {} more") }));
  }
  box.replaceChildren(...parts);
}

function render() {
  const busy = !!running;
  const none = (id, text) => { $(id).textContent = text; };
  if (!result && !busy) {
    none("network-down", "—");
    none("network-up", "—");
  } else if (result) {
    showSpeed("network-down", result.down);
    if (result.up !== null) showSpeed("network-up", result.up);
    else if (!busy) none("network-up", "—");
  } else {
    none("network-down", "…");
    none("network-up", "—");
  }
  const done = result && result.up !== null && !busy;
  if (busy) $("network-error").hidden = true;
  renderVerdict();
  $("network-verdict").hidden = !done;
  $("network-upload-time").hidden = !done;
  if (done) {
    $("network-upload-time").textContent =
      t("10 GB would come in from this device in about {}.", duration((UPLOAD_EXAMPLE * 8) / (result.up * 1e6)));
  }
  $("network-note").hidden = !done;
  // the round button and the speedometer share one place and fade one into
  // the other: which one shows is the stage's state, not `hidden`
  $("network-stage").dataset.state = busy ? "measuring" : result || !$("network-error").hidden ? "done" : "idle";
  $("network-start").disabled = busy;
  $("network-start").setAttribute("aria-hidden", String(busy));
  $("network-gauge").setAttribute("aria-hidden", String(!busy));
  $("network-start-text").textContent = result || !$("network-error").hidden ? t("Again") : t("Start");
  if (!busy) {
    for (const m of card.querySelectorAll(".speed-meter")) m.classList.remove("active");
  }
}

// ------------------------------------------------------------------ the card

function open() {
  card.hidden = false;
  render();
  $("network-close").focus();
}

// Closing the card stops a measurement under way: it fills the network for
// every other device too.
function close() {
  if (running) {
    running.abort();
    running = null;
    result = null;
  }
  card.hidden = true;
}

drawTicks();
$("network-button").addEventListener("click", open);
$("network-close").addEventListener("click", close);
$("network-start").addEventListener("click", run);
card.addEventListener("click", (e) => { if (e.target === card) close(); });
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !card.hidden && $("dialog").hidden) close();
});
listen("language", () => { drawTicks(); if (!card.hidden) render(); });
listen("catalogue", () => { if (!card.hidden && result && !running) renderVerdict(); });
