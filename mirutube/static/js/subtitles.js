// player#subtitles: the chosen track drawn by the page over the picture rather
// than by the browser (decisions#own-subtitles). The browser loads the track's
// cues and keeps them `hidden`; this layer shows the active ones, sized from
// the height of the picture times the household's Subtitle size, and lifted
// above now_playing wherever the bar lies over the picture
// (behaviour#subtitle-size). An ASS track is drawn instead by JASSUB — libass
// in WebAssembly — on a canvas over the picture, as its author laid it out,
// its dialogue sized and lifted by the same rules as this layer's lines
// (behaviour#typeset-subtitles, decisions#libass-in-page); this layer draws
// it only where JASSUB cannot run, or cannot keep up, from the track's WebVTT.

import { $ } from "./dom.js";
import { state, listen } from "./state.js";
import { separateDialogue } from "./ass.js";

const player = $("player");
const layer = $("subtitle-layer");
const top = $("subtitles-top");
const bottom = $("subtitles-bottom");
const bar = $("now-playing");

const SIZE_OF_HEIGHT = 1 / 22;  // the text's size at 100%, of the picture's height
const MIN_SIZE = 14;            // px: still readable on a phone in the small player
const MARGIN_OF_HEIGHT = 0.05;  // the gap under the lowest line, of the picture's height
const ABOVE_BAR = 12;           // px between the lines and a bar over the picture

let track = null;          // the TextTrack shown, or null
let nativeFull = false;    // in the browser's own full screen for the video alone
// JASSUB drawing the track, while it loads and once it draws:
// {token, video, canvas, instance, drawing, offset, height, styles, frames,
// busy, windows}, or null while this layer draws it
let typeset = null;
let typesetToken = 0;
let tooSlowFor = null;     // the video this device could not draw ASS for in time

const JASSUB_URL = "/static/vendor/jassub/jassub.js";
// JASSUB's default font, Liberation Sans, which libass draws with whatever
// font a track names and neither the video nor its fonts folder brings. Given
// with the video's own, it is there for the first frame: left to JASSUB, it is
// fetched only once libass has missed it, after that frame is drawn without
// every line in it — the plates too — and a paused player draws no other.
const DEFAULT_FONT = "/static/vendor/jassub/default.woff2";
// Whether JASSUB keeps up is judged over windows of this many frames the
// player shows while playing; the first window — fonts loading, the first
// glyphs drawn — is not judged.
const WINDOW = 50;
const TOO_BUSY = 0.5;      // the part of a window's frames come while still busy that is too much

// ------------------------------------------------------------------- cues

// Where a cue goes: one that places itself near the top — a sign — keeps to
// the top; any other sits at the bottom.
function atTop(cue) {
  if (cue.line === "auto" || typeof cue.line !== "number") return false;
  return cue.snapToLines ? cue.line >= 0 : cue.line < 50;
}

function cueNode(cue) {
  const line = document.createElement("div");
  line.className = "subtitle-cue";
  const text = document.createElement("span");
  // italic and bold kept: the cue's own markup, as the browser reads it
  if (cue.getCueAsHTML) text.append(cue.getCueAsHTML());
  else text.textContent = cue.text;
  line.append(text);
  return line;
}

function draw() {
  const cues = track && !nativeFull && !typeset ? [...(track.activeCues || [])] : [];
  top.replaceChildren(...cues.filter(atTop).map(cueNode));
  bottom.replaceChildren(...cues.filter((c) => !atTop(c)).map(cueNode));
}

// Shows `node`'s track, a <track> in the player, or nothing for null. With
// `ass` — {video, url, fonts, offset} of a track the catalogue marks `ass`,
// `offset` giving how much later the player's timeline runs than the video's
// own — JASSUB draws it where it can, and `node`'s WebVTT is what is drawn
// where it cannot.
export function showSubtitleTrack(node, ass = null) {
  stopTypeset();
  if (track) track.removeEventListener("cuechange", draw);
  track = node ? node.track : null;
  if (track) {
    track.mode = nativeFull ? "showing" : "hidden";
    track.addEventListener("cuechange", draw);
  }
  if (track && ass && ass.video !== tooSlowFor && canTypeset()) startTypeset(ass);
  draw();
}

// --------------------------------------------------------------- typeset

// What JASSUB needs of the browser, beyond what the page itself needs.
function canTypeset() {
  return typeof WebAssembly === "object" && typeof Worker === "function"
    && typeof OffscreenCanvas === "function"
    && "transferControlToOffscreen" in HTMLCanvasElement.prototype
    && "requestVideoFrameCallback" in HTMLVideoElement.prototype;
}

// JASSUB is loaded the first time an ASS track is chosen, not with the page:
// most videos have none, and a browser too old for its code fails here, where
// the text layer takes over, rather than on loading the page.
async function startTypeset(ass) {
  const t = typeset = {
    token: ++typesetToken, video: ass.video, canvas: null, instance: null, drawing: false, offset: ass.offset,
    height: 0, styles: [], frames: 0, busy: 0, windows: 0,
  };
  const current = () => typeset === t && t.token === typesetToken;
  try {
    const [{ default: JASSUB }, script] = await Promise.all([import(JASSUB_URL), fetchText(ass.url)]);
    if (!current()) return;
    // the dialogue on copies of its styles, which alone are sized and lifted
    const { content, height, styles } = separateDialogue(script);
    t.height = height;
    t.canvas = document.createElement("canvas");
    t.canvas.className = "subtitle-canvas";
    player.insertAdjacentElement("afterend", t.canvas);
    t.instance = new (watched(JASSUB, t))({
      video: player, canvas: t.canvas, subContent: content, fonts: [...ass.fonts, DEFAULT_FONT],
      queryFonts: false,  // no font is looked up beyond the video's own and JASSUB's default
    });
    await t.instance.ready;
    if (!current()) return;
    const indices = new Map((await t.instance.renderer.getStyles()).map((s, i) => [s.Name, i]));
    t.styles = styles.filter((s) => indices.has(s.name)).map((s) => ({ ...s, index: indices.get(s.name), set: null }));
    if (!current()) return;
    t.drawing = true;
    place();
    repaint();
  } catch (e) {
    console.warn("MiruTube: the ASS track is shown as plain subtitles:", e);
    giveUp(t);
  }
}

async function fetchText(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error("HTTP " + res.status + " for " + url);
  return res.text();
}

// JASSUB with every frame it is asked for counted: one asked for while it is
// still busy with an earlier one is one it cannot keep up with. It reads
// JASSUB's own `busy` and `_demandRender`, which an update of it has to keep.
function watched(JASSUB, t) {
  return class extends JASSUB {
    _demandRender(repaint) {
      if (!player.paused && t.drawing) {
        count(t, this.busy);
        if (typeset !== t) return Promise.resolve();  // given up: it is being destroyed
      }
      return super._demandRender(repaint);
    }
  };
}

// A device that cannot draw the track in time has the text layer show it for
// the rest of the video, without a word on screen
// (behaviour#typeset-subtitles#scenarios#too-slow).
function count(t, busy) {
  t.frames++;
  if (busy) t.busy++;
  if (t.frames < WINDOW) return;
  const tooBusy = t.busy > t.frames * TOO_BUSY;
  t.frames = t.busy = 0;
  if (++t.windows > 1 && tooBusy) {
    tooSlowFor = t.video;
    giveUp(t);
  }
}

function giveUp(t) {
  if (typeset !== t || t.token !== typesetToken) return;
  endTypeset(t);
  typeset = null;
  draw();
}

// The dialogue's copies of its styles set for the picture's height `height`,
// with the bar lying `over` px over its bottom: the author's size times
// Subtitle size, never below MIN_SIZE, and the lines at the bottom lifted to
// stand ABOVE_BAR over the bar — the rules of this layer's own lines.
function layoutTypeset(height, over) {
  const t = typeset;
  if (!t || !t.drawing || !height) return;
  const units = t.height / height;  // script units in a px of the picture
  const size = ((state.shared && state.shared.subtitle_size) || 100) / 100;
  let changed = false;
  for (const s of t.styles) {
    const k = s.size ? Math.max(size, MIN_SIZE * units / s.size) : size;
    const margin = s.lift && over > 0 ? Math.max(s.margin, Math.ceil((over + ABOVE_BAR) * units)) : s.margin;
    const set = { FontSize: s.size * k, Outline: s.outline * k, Shadow: s.shadow * k, MarginV: margin };
    if (s.set && Object.keys(set).every((key) => Math.abs(s.set[key] - set[key]) < 0.01)) continue;
    s.set = set;
    changed = true;
    t.instance.renderer.setStyle(set, s.index).catch(() => {});
  }
  if (changed) repaint();
}

// JASSUB draws as the player shows a new frame, and a paused player shows
// none: a track chosen, a seek made, a pause pressed or the size changed while
// paused would show nothing, or what was drawn before, until it plays again.
function repaint() {
  const t = typeset;
  if (!t || !t.drawing || !player.videoWidth) return;
  t.instance.timeOffset = -(t.offset ? t.offset() : 0);
  if (!player.paused) return;
  t.instance.manualRender({
    expectedDisplayTime: performance.now(), mediaTime: player.currentTime,
    width: player.videoWidth, height: player.videoHeight,
  }, true).catch(() => {});
}
for (const type of ["pause", "seeked", "loadedmetadata", "playing"]) player.addEventListener(type, repaint);

function endTypeset(t) {
  if (t.instance) t.instance.destroy().catch(() => {});
  if (t.canvas) t.canvas.remove();
}

function stopTypeset() {
  typesetToken++;
  if (typeset) endTypeset(typeset);
  typeset = null;
}

// In the browser's own full screen for the video alone, as on an iPhone, the
// page draws nothing there: the browser shows the track itself.
player.addEventListener("webkitbeginfullscreen", () => {
  nativeFull = true;
  if (track) track.mode = "showing";
  draw();
});
player.addEventListener("webkitendfullscreen", () => {
  nativeFull = false;
  if (track) track.mode = "hidden";
  draw();
});

// ---------------------------------------------------------------- placing

// The picture within the player — a video of another shape than the player
// leaves bars beside or above it — in the player-wrap's coordinates.
function picture() {
  const w = player.clientWidth, h = player.clientHeight;
  const vw = player.videoWidth || 16, vh = player.videoHeight || 9;
  const scale = Math.min(w / vw, h / vh) || 0;
  const pw = vw * scale, ph = vh * scale;
  return { left: player.offsetLeft + (w - pw) / 2, top: player.offsetTop + (h - ph) / 2, width: pw, height: ph };
}

function place() {
  if (player.hidden || !player.clientHeight) return;
  const p = picture();
  layer.style.left = p.left + "px";
  layer.style.top = p.top + "px";
  layer.style.width = p.width + "px";
  layer.style.height = p.height + "px";
  const size = (state.shared && state.shared.subtitle_size) || 100;
  layer.style.fontSize = Math.max(MIN_SIZE, p.height * SIZE_OF_HEIGHT * size / 100).toFixed(1) + "px";
  // above the bar wherever it lies over the picture and shows
  let lift = p.height * MARGIN_OF_HEIGHT, over = 0;
  if (!document.body.classList.contains("bar-hidden")) {
    over = Math.min(layer.getBoundingClientRect().bottom - bar.getBoundingClientRect().top, p.height * 0.6 - ABOVE_BAR);
    if (over > 0) lift = Math.max(lift, over + ABOVE_BAR);
  }
  bottom.style.bottom = lift.toFixed(1) + "px";
  layoutTypeset(p.height, over);
}

const placing = new ResizeObserver(place);
placing.observe(player);
placing.observe(bar);
for (const type of ["loadedmetadata", "resize"]) player.addEventListener(type, place);
window.addEventListener("resize", place);
window.addEventListener("scroll", place, { passive: true });
document.addEventListener("fullscreenchange", place);
document.addEventListener("webkitfullscreenchange", place);
// the bar shows and hides over a full-screen video by the body's classes
new MutationObserver(place).observe(document.body, { attributes: true, attributeFilter: ["class"] });
listen("settings", place);
listen("player", () => { if (!layer.style.width) place(); });
