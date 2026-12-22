// An ASS track's dialogue set apart from its typesetting, for player#subtitles
// to size and lift the one and leave the other as its author made it
// (behaviour#typeset-subtitles, decisions#libass-in-page).

// What places or draws an event, as libass reads it when mpv scales
// subtitles: such an event is typesetting, and keeps its author's size and place.
const PLACED = /\\(?:pos|move|i?clip|org)\s*\(|\\pbo|\\p\d/;
const BLOCK = /\{[^}]*\}/g;

// The suffixes of the copies the dialogue is moved onto: one sized only, for
// dialogue at the top or in the middle, one sized and lifted above the bar,
// for dialogue at the bottom.
export const SIZED = " ‹MiruTube›";
export const LIFTED = " ‹MiruTube lift›";

// `text` cut at its first `count - 1` commas, the last part keeping the rest
// as it is — the text of an event may hold commas of its own.
function fields(text, count) {
  const parts = [];
  let at = 0;
  while (parts.length < count - 1) {
    const comma = text.indexOf(",", at);
    if (comma < 0) return null;
    parts.push(text.slice(at, comma));
    at = comma + 1;
  }
  parts.push(text.slice(at));
  return parts;
}

// Whether an alignment puts a line at the bottom: numpad style in V4+
// (`\an`, 1–3), SSA's own in V4 styles and in `\a` (1–3 too, the top being
// 5–7 and the middle 9–11).
const atBottom = (alignment) => alignment >= 1 && alignment <= 3;

// The alignment an event's own tags give it, or null for its style's.
function ownAlignment(text) {
  let found = null;
  for (const block of text.match(BLOCK) || []) {
    for (const m of block.matchAll(/\\(an?)(\d+)/g)) found = Number(m[2]);
  }
  return found;
}

// The script's height in its own units, which positions, sizes and margins
// are given in: PlayResY, or what libass takes when it is missing.
function playResY(info) {
  const x = Number(info.playresx) || 0, y = Number(info.playresy) || 0;
  if (y) return y;
  if (x) return x === 1280 ? 1024 : x * 3 / 4;
  return 288;
}

// The track `text` with every line of dialogue moved onto a copy of its style.
// Returns {content, height, styles}: the track to draw, its height in script
// units, and the copies as {name, size, outline, shadow, margin, lift} with
// the values of the style each was copied from.
export function separateDialogue(text) {
  const lines = text.split(/\r?\n/);
  const info = {};
  const styles = new Map();   // name -> {values, format, line}
  let section = "", styleFormat = null, eventFormat = null, lastStyleLine = -1;
  const wanted = new Map();   // copy's name -> {base, lift, margin}
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();
    if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
      section = trimmed.toLowerCase();
      continue;
    }
    const colon = line.indexOf(":");
    if (colon < 0) continue;
    const key = line.slice(0, colon).trim().toLowerCase();
    const rest = line.slice(colon + 1);
    if (section === "[script info]") {
      info[key] = rest.trim();
    } else if (section.endsWith("styles]")) {
      if (key === "format") styleFormat = rest.split(",").map((f) => f.trim().toLowerCase());
      else if (key === "style" && styleFormat) {
        const values = fields(rest, styleFormat.length);
        if (!values) continue;
        styles.set(values[styleFormat.indexOf("name")].trim(), { values, format: styleFormat });
        lastStyleLine = i;
      }
    } else if (section === "[events]") {
      if (key === "format") eventFormat = rest.split(",").map((f) => f.trim().toLowerCase());
      else if (key === "dialogue" && eventFormat) {
        const values = fields(rest, eventFormat.length);
        if (!values) continue;
        const at = (name) => eventFormat.indexOf(name);
        const body = values[values.length - 1];
        if (PLACED.test((body.match(BLOCK) || []).join("")) || values[at("effect")].trim()) continue;
        const styleName = values[at("style")].trim().replace(/^\*/, "");
        const style = styles.get(styleName);
        if (!style) continue;
        const own = ownAlignment(body);
        const alignment = own !== null ? own : Number(style.values[style.format.indexOf("alignment")]);
        const lift = atBottom(alignment);
        // a line lifted by its style's margin cannot keep a margin of its own,
        // which would win over the style's: it gets a copy with that margin
        const ownMargin = lift && at("marginv") >= 0 ? Number(values[at("marginv")]) || 0 : 0;
        const copy = styleName + (lift ? LIFTED : SIZED) + (ownMargin ? " " + ownMargin : "");
        if (!wanted.has(copy)) wanted.set(copy, { base: styleName, lift, margin: ownMargin || null });
        values[at("style")] = values[at("style")].replace(styleName, copy);
        if (ownMargin) values[at("marginv")] = "0";
        lines[i] = line.slice(0, colon + 1) + values.join(",");
      }
    }
  }
  const copies = [], styleLines = [];
  for (const [name, { base, lift, margin }] of wanted) {
    const { values, format } = styles.get(base);
    const v = values.slice();
    v[format.indexOf("name")] = v[format.indexOf("name")].replace(base, name);
    const number = (field) => Number(values[format.indexOf(field)]) || 0;
    copies.push({
      name, lift, size: number("fontsize"), outline: number("outline"), shadow: number("shadow"),
      margin: margin !== null ? margin : number("marginv"),
    });
    if (margin !== null) v[format.indexOf("marginv")] = String(margin);
    styleLines.push("Style:" + v.join(","));
  }
  if (styleLines.length) lines.splice(lastStyleLine + 1, 0, ...styleLines);
  return { content: lines.join("\n"), height: playResY(info), styles: copies };
}
