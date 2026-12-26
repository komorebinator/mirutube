// upload_button, uploads_card and drop_zone: videos brought into the library
// from this device, a torrent or a link (behaviour#uploads). Every download on
// every device, the finished ones too, is downloads#fields#jobs, sent by the
// server over the event stream (page#fields#jobs); files from this device are sent in pieces,
// each with its offset, so a broken connection costs one piece
// (decisions#upload-in-pieces).

import { $, el } from "./dom.js";
import { getJSON, request } from "./api.js";
import { confirmAction, tell } from "./dialog.js";
import { state, listen, notify, loadCatalogue } from "./state.js";
import { formatSize } from "./format.js";
import { t, tn, formatNumber, fromServer } from "./i18n.js";

const PIECE = 8 * 1024 * 1024;   // bytes in one piece of a file
const RETRY_AFTER = 3000;        // ms before a piece that did not get through is sent again

const card = $("uploads-card");
const natural = (a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
let folders = [];                // the library folders, with the size and free space of each one's disk
let chosen = null;               // the name of the folder chosen to save to

// ------------------------------------------------------------------ the card

async function loadFolders() {
  try {
    folders = (await getJSON("/api/settings")).library_folders;
  } catch (e) {
    folders = [];
  }
  if (!folders.some((f) => f.name === chosen)) chosen = folders.length ? folders[0].name : null;
  // shown with one folder too, for its disk; episodes of a series the library
  // has go to its folder whatever is chosen (downloads#destination)
  $("upload-target").hidden = !folders.length;
  showChosen();
}

// The folder chosen, on the field and checked in its list, and its disk.
function showChosen() {
  const f = folders.find((x) => x.name === chosen);
  $("upload-folder-name").textContent = f ? f.name : "";
  $("upload-folder-button").title = f ? f.folder : "";
  $("upload-folder-list").replaceChildren(...folders.map((x) => {
    const b = el("button", { type: "button", role: "option", "aria-selected": String(x.name === chosen), title: x.folder },
      el("span", { class: "check", text: x.name === chosen ? "✓" : "" }),
      el("span", { class: "label", text: x.name }),
      typeof x.free === "number" ? el("span", { class: "free", text: t("{} free", formatSize(x.free)) }) : null);
    b.addEventListener("click", (e) => {
      e.stopPropagation();
      chosen = x.name;
      closeFolders();
      showChosen();
    });
    return el("li", {}, b);
  }));
  showDisk();
}

const foldersOpen = () => !$("upload-folder-list").hidden;

function closeFolders() {
  $("upload-folder-list").hidden = true;
  $("upload-folder-button").setAttribute("aria-expanded", "false");
}

$("upload-folder-button").addEventListener("click", (e) => {
  e.stopPropagation();
  const open = !foldersOpen();
  $("upload-folder-list").hidden = !open;
  $("upload-folder-button").setAttribute("aria-expanded", String(open));
});
document.addEventListener("click", (e) => {
  if (foldersOpen() && !$("folder-menu").contains(e.target)) closeFolders();
});

// The disk of the folder chosen: what is free, and how much is taken of the
// whole, as a pill filled as far as it is taken — amber once less than a
// tenth is free.
function showDisk() {
  const f = folders.find((x) => x.name === chosenFolder());
  const known = f && typeof f.free === "number" && typeof f.size === "number" && f.size > 0;
  $("upload-disk").hidden = !known;
  if (!known) return;
  const taken = Math.max(0, f.size - f.free);
  $("upload-disk").style.setProperty("--taken", (100 * taken / f.size).toFixed(1) + "%");
  $("upload-disk").classList.toggle("low", f.free < f.size / 10);
  $("upload-disk-free").textContent = t("{} free", formatSize(f.free));
  $("upload-disk-taken").textContent = t("{} taken of {}", formatSize(taken), formatSize(f.size));
}


const chosenFolder = () => chosen || (folders[0] && folders[0].name) || null;

export function openUploads() {
  card.hidden = false;
  showError(null);
  loadFolders();
  renderJobs();
  $("uploads-close").focus();
}

function closeUploads() {
  closeFolders();
  card.hidden = true;
}

function showError(message) {
  $("upload-error").textContent = fromServer(message) || "";
  $("upload-error").hidden = !message;
}

$("upload-button").addEventListener("click", openUploads);
$("uploads-close").addEventListener("click", closeUploads);
card.addEventListener("click", (e) => { if (e.target === card) closeUploads(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || card.hidden || !$("dialog").hidden) return;
  if (foldersOpen()) closeFolders(); // Escape closes the list first, then the card
  else closeUploads();
});

// ------------------------------------------------------------------- the jobs

const STATES = {
  queued: "Waiting", downloading: "Downloading", paused: "Paused", interrupted: "Interrupted", seeding: "Seeding",
  done: "Done", failed: "Failed",
};
const UNFINISHED = ["queued", "downloading", "paused", "interrupted"];

const ICONS = {
  pause: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="currentColor">'
    + '<rect x="6.5" y="5" width="3.6" height="14" rx="1"/><rect x="13.9" y="5" width="3.6" height="14" rx="1"/></svg>',
  resume: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="currentColor">'
    + '<path d="M8 5.2v13.6a1 1 0 0 0 1.5.86l10.8-6.8a1 1 0 0 0 0-1.72L9.5 4.34A1 1 0 0 0 8 5.2z"/></svg>',
  delete: '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" fill="none" stroke="currentColor"'
    + ' stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    + '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
};

// How long everything coming in still needs, as upload_button says it.
function shortTimeLeft(seconds) {
  if (seconds < 60) return t("<1 min");
  if (seconds < 3600) return t("{} min", formatNumber(Math.round(seconds / 60)));
  let h = Math.floor(seconds / 3600), m = Math.round((seconds % 3600) / 60);
  if (m === 60) { h += 1; m = 0; }
  return m ? t("{} h {} min", formatNumber(h), formatNumber(m)) : t("{} h", formatNumber(h));
}

function timeLeft(seconds) {
  if (!seconds || !isFinite(seconds)) return "";
  if (seconds < 60) return t("less than a minute left");
  if (seconds < 3600) return t("{} min left", formatNumber(Math.round(seconds / 60)));
  return t("{} h left", formatNumber(seconds / 3600, 1));
}

function jobItem(job) {
  const unfinished = UNFINISHED.includes(job.state);
  const fraction = job.size ? Math.min(1, job.done / job.size) : 0;
  const meta = [
    job.current,
    job.kind === "link" ? (unfinished ? Math.round(fraction * 100) + "%" : "")
      : !job.size ? "" : unfinished ? t("{} of {}", formatSize(job.done), formatSize(job.size)) : formatSize(job.size),
    job.speed ? t("{}/s", formatSize(job.speed)) : "",
    job.state === "downloading" ? timeLeft(job.eta) : "",
    job.kind === "torrent" && typeof job.peers === "number" && ["downloading", "seeding"].includes(job.state)
      ? tn(job.peers, "{} peer", "{} peers") : "",
    job.state === "seeding" && job.uploaded ? t("{} seeded", formatSize(job.uploaded)) : "",
    job.device ? t("from {}", job.device) : "",
  ].filter(Boolean).join(" · ");
  // pause for a torrent or a link on its way, resume for one paused or failed
  // with files still to come (downloads#pause); the bin on every one
  // (downloads#delete)
  const buttons = [];
  if (job.kind !== "upload" && ["queued", "downloading"].includes(job.state)) {
    buttons.push(iconButton("pause", t("Pause"), () => act("pause", job)));
  }
  if (job.resumable) buttons.push(iconButton("resume", t("Resume"), () => act("resume", job)));
  buttons.push(iconButton("delete", t("Delete"), () => remove(job)));
  // files it placed that are no longer where it put them
  const gone = job.placed > 0 && job.missing >= job.placed;
  const missing = !job.missing ? null : gone ? t("Its files are no longer on the computer")
    : tn(job.placed, "Of its {} files, {} are no longer on the computer",
      "Of its {} files, {} are no longer on the computer", formatNumber(job.missing));
  const bar = el("div", { class: "job-bar" }, el("div"));
  bar.firstChild.style.width = (fraction * 100).toFixed(1) + "%";
  return el("li", { class: "job" + (gone ? " gone" : ""), "data-id": job.id },
    el("div", { class: "job-head" },
      el("span", { class: "job-title", text: job.title, title: job.title }),
      el("span", { class: "job-state" + (job.state === "failed" ? " failed" : "") },
        el("span", { text: STATES[job.state] ? t(STATES[job.state]) : job.state }), ...buttons)),
    job.into ? el("div", { class: "job-into", text: "→ " + job.into }) : null,
    unfinished ? bar : null,
    meta ? el("div", { class: "job-meta", text: meta }) : null,
    job.reason ? el("div", { class: "job-reason", text: fromServer(job.reason) }) : null,
    missing ? el("div", { class: "job-missing", text: missing }) : null);
}

function iconButton(icon, label, onClick) {
  const b = el("button", { type: "button", class: "icon-button" + (icon === "delete" ? " delete" : ""),
    "aria-label": label, title: label });
  b.innerHTML = ICONS[icon];
  b.addEventListener("click", onClick);
  return b;
}

function renderJobs() {
  const jobs = state.jobs || [];
  if (!card.hidden) {
    $("jobs").replaceChildren(...jobs.map(jobItem));
    $("no-jobs").hidden = jobs.length > 0;
  }
  // upload_button as a pill while anything is coming in, on any device: how
  // long it all still needs — what is still to come over the speed it comes
  // at — or how much has come while no speed is known, and the fill
  const coming = jobs.filter((j) => ["queued", "downloading", "interrupted"].includes(j.state));
  const size = coming.reduce((n, j) => n + (j.size || 0), 0);
  const done = coming.reduce((n, j) => n + Math.min(j.done || 0, j.size || 0), 0);
  const speed = coming.reduce((n, j) => n + (j.state === "downloading" && j.speed > 0 ? j.speed : 0), 0);
  const button = $("upload-button");
  button.classList.toggle("coming", coming.length > 0);
  button.style.setProperty("--progress", (size ? (100 * done / size).toFixed(1) : 0) + "%");
  $("upload-left").textContent = !coming.length ? ""
    : speed > 0 && size ? shortTimeLeft((size - done) / speed)
      : formatNumber(size ? Math.floor(100 * done / size) : 0) + "%";
  $("upload-button").title = coming.length ? t("Upload · {} coming in", formatNumber(coming.length)) : t("Upload");
}

// A file that arrived is in the library: the catalogue is read again, so
// home and settings show it (behaviour#uploads#scenarios#folder).
let placed = null;

listen("jobs", async () => {
  renderJobs();
  const now = (state.jobs || []).reduce((n, j) => n + (j.placed || 0), 0);
  const more = placed !== null && now > placed;
  placed = now;
  if (more && state.catalogue) {
    try {
      await loadCatalogue();
      notify("rescanned");
    } catch (e) { /* the next one will do */ }
  }
});

// The bin: confirm_dialog says what goes and how much space that frees, and
// the job is deleted — stopped first while it is unfinished (downloads#delete).
async function remove(job) {
  const unfinished = UNFINISHED.includes(job.state);
  const size = formatSize(unfinished ? (job.kind === "link" ? null : job.done) : job.on_disk);
  const gone = job.placed > 0 && job.missing >= job.placed && !unfinished;
  const text = gone ? t("“{}” leaves the list. Its files are no longer on the computer.", job.title)
    : unfinished ? t("“{}” stops, and what has already arrived is deleted from the computer — {}. Files that were in the folder before it stay.", job.title, size)
      : t("Everything “{}” brought is deleted from the computer — {}. Files that were in the folder before it stay.", job.title, size);
  const sure = await confirmAction({
    title: unfinished ? t("Stop and delete this download?") : t("Delete this download?"),
    text: text.replace(" — .", "."), // no size known: nothing to say about it
    action: unfinished ? t("Stop and delete") : t("Delete"), danger: true,
  });
  if (sure) await act("delete", job);
}

async function act(action, job) {
  const r = await request("/api/downloads/" + action, { job: job.id });
  if (!r.ok) await tell(t("It could not be done"), r.error);
}

// ------------------------------------------------------------- sending files

// Files from this device: `.torrent`s each start a torrent, the rest go as
// one upload — a folder keeping its name (downloads#destination).
async function send(entries) {
  showError(null);
  if (!folders.length) await loadFolders(); // chosen before the card had read them
  const folder = chosenFolder();
  if (!folder) return showError(t("There is no library folder yet: add one in Settings, on the computer MiruTube runs on."));
  const torrents = entries.filter((x) => /\.torrent$/i.test(x.path) && !x.path.includes("/"));
  const files = entries.filter((x) => !torrents.includes(x));
  for (const torrent of torrents) {
    const r = await fetch("/api/downloads/torrent?folder=" + encodeURIComponent(folder)
      + "&device=" + encodeURIComponent(state.device.id), { method: "PUT", body: torrent.file });
    if (!r.ok) showError(torrent.path + ": " + fromServer(await r.text()));
  }
  if (files.length) upload(files, folder);
}

// One upload: its files in the order they are watched — `2` before `10` —
// each from where the server says it ends, so it goes on after a break or a
// reload of the server.
async function upload(entries, folder) {
  entries.sort((a, b) => natural(a.path, b.path));
  const r = await request("/api/downloads/upload", {
    folder, device: state.device.id, files: entries.map((x) => ({ path: x.path, size: x.file.size })),
  });
  if (!r.ok) return showError(r.error);
  const { job, received } = r.data;
  for (let i = 0; i < entries.length; i++) {
    let offset = received[i];
    const file = entries[i].file;
    while (offset < file.size) {
      let res;
      try {
        res = await fetch(`/api/downloads/${job}/${i}?offset=${offset}`,
          { method: "PUT", body: file.slice(offset, Math.min(file.size, offset + PIECE)) });
      } catch (e) {
        await new Promise((ok) => setTimeout(ok, RETRY_AFTER)); // the server is away: again
        continue;
      }
      if (res.ok || res.status === 409) {
        offset = (await res.json()).received;
      } else if (res.status >= 500 && res.status !== 507) {
        await new Promise((ok) => setTimeout(ok, RETRY_AFTER));
      } else {
        // cancelled, from here or another device, or refused: it stops
        if (res.status !== 422 && res.status !== 404) showError(file.name + ": " + fromServer(await res.text()));
        return;
      }
    }
  }
}

$("upload-files").addEventListener("click", () => $("upload-files-input").click());
$("upload-folder").addEventListener("click", () => $("upload-folder-input").click());
$("upload-files-input").addEventListener("change", (e) => {
  send([...e.target.files].map((file) => ({ file, path: file.name })));
  e.target.value = "";
});
$("upload-folder-input").addEventListener("change", (e) => {
  send([...e.target.files].map((file) => ({ file, path: file.webkitRelativePath || file.name })));
  e.target.value = "";
});

// a link: a site's video or playlist, a .torrent or a magnet (downloads#link)
$("upload-link").addEventListener("submit", async (e) => {
  e.preventDefault();
  const link = $("link-input").value.trim();
  if (!link) return;
  showError(null);
  const r = await request("/api/downloads/link", { folder: chosenFolder(), link, device: state.device.id });
  if (!r.ok) return showError(r.error);
  $("link-input").value = "";
});

// ---------------------------------------------------------------- drop_zone

// Files and folders dragged over any page: the browser never opens one in
// MiruTube's place, and a drop starts their upload with uploads_card open.
let dragging = 0;
const carriesFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");

window.addEventListener("dragenter", (e) => {
  if (!carriesFiles(e)) return;
  e.preventDefault();
  dragging++;
  $("drop-zone").hidden = false;
});
window.addEventListener("dragover", (e) => {
  if (!carriesFiles(e)) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "copy";
});
window.addEventListener("dragleave", (e) => {
  if (!carriesFiles(e)) return;
  dragging = Math.max(0, dragging - 1);
  if (!dragging) $("drop-zone").hidden = true;
});
window.addEventListener("drop", async (e) => {
  if (!carriesFiles(e)) return;
  e.preventDefault();
  dragging = 0;
  $("drop-zone").hidden = true;
  const roots = [...e.dataTransfer.items].map((item) => item.webkitGetAsEntry && item.webkitGetAsEntry())
    .filter(Boolean);
  const plain = roots.length ? null : [...e.dataTransfer.files].map((file) => ({ file, path: file.name }));
  openUploads();
  await loadFolders();
  send(plain || (await Promise.all(roots.map((entry) => walk(entry, "")))).flat());
});

// the language changed: the card and the button say it again
listen("language", () => {
  renderJobs();
  if (!card.hidden) loadFolders();
});

// Every file under a dropped entry, with its path from the entry's own name.
async function walk(entry, prefix) {
  const path = prefix + entry.name;
  if (entry.isFile) {
    return [{ file: await new Promise((ok, bad) => entry.file(ok, bad)), path }];
  }
  const reader = entry.createReader();
  const children = [];
  for (;;) {
    const batch = await new Promise((ok, bad) => reader.readEntries(ok, bad)); // a directory comes in batches
    if (!batch.length) break;
    children.push(...batch);
  }
  return (await Promise.all(children.map((c) => walk(c, path + "/")))).flat();
}
