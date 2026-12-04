// Transcript Import: a Premiere Pro UXP panel (part of the premiere-pro-automation skill).
//
// Puts transcripts written by scripts/transcribe.py onto their source clips in the open project.
// Reads <folder>/import_jobs.json ({ project?, clips: [{ path, name, file, words }] }) and <folder>/clips/<file>
// (Adobe transcript JSON). For each clip found by its media path:
//   1. a clip that already has a transcript gets it exported to <folder>/backup/<file> first
//   2. Transcript.importFromJSON + createImportTextSegmentsAction inside a transaction (Adobe's sample, transcript.ts)
//   3. the result is read back with exportToJSON and compared (word count, first / last word time)
// Before the first import the project is saved and a copy kept in <folder>/project_snapshots/. A report of every run is
// written to <folder>/reports/. <folder>/imported_clips.json records which clips carry an imported transcript.
//
// House rules: plain JS, no bundler; errors go to the panel log, never swallowed; nothing but clip transcripts changes.

const ppro = require("premierepro");
const uxp = require("uxp");
const storage = uxp.storage;
const lfs = storage.localFileSystem;

const els = {};
for (const id of ["folder", "load", "jobs-line", "project-line", "check", "run", "restore", "stop", "progress", "log"]) els[id] = document.getElementById(id);
let jobs = null, busy = false, stopRequested = false, root = "";

function log(msg, cls) {
  const line = document.createElement("div");
  if (cls) line.className = cls;
  line.textContent = `${new Date().toLocaleTimeString()}  ${msg}`;
  els.log.appendChild(line); els.log.scrollTop = els.log.scrollHeight;
}
window.addEventListener("error", (e) => log(`ERROR: ${e.message}`, "err"));
window.addEventListener("unhandledrejection", (e) => log(`ERROR: ${e.reason && e.reason.message || e.reason}`, "err"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Adobe's typings are wrong about sync / async: await whatever comes back, and turn a throw into a value
async function tryAsync(fn) { try { const r = fn(); return (r && typeof r.then === "function") ? await r : r; } catch (e) { return `<error: ${e.message}>`; } }
const isErr = (v) => typeof v === "string" && v.startsWith("<error:");
function normPath(p) { let s = String(p || ""); if (s.normalize) s = s.normalize("NFC"); return s.replace(/\/+$/, ""); }

// ---------- files
async function entryByPath(p) {
  let last = null;
  for (const u of ["file:" + p, "file://" + p, "file:" + encodeURI(p), "file://" + encodeURI(p)]) {
    try { const e = await lfs.getEntryWithUrl(u); if (e) return e; } catch (e) { last = e; }
  }
  throw last || new Error(`no entry for ${p}`);
}
async function folderByPath(p) {
  try { return await entryByPath(p); } catch (e) {
    const parent = await entryByPath(p.slice(0, p.lastIndexOf("/")));
    return await parent.createFolder(p.slice(p.lastIndexOf("/") + 1));
  }
}
async function writeJson(folderPath, name, obj) {
  const folder = await folderByPath(folderPath);
  const f = await folder.createFile(name, { overwrite: true });
  await f.write(JSON.stringify(obj), { format: storage.formats.utf8 });
  return f.nativePath;
}
async function readText(p) { const f = await entryByPath(p); return await f.read({ format: storage.formats.utf8 }); }
async function exists(p) { try { await entryByPath(p); return true; } catch (e) { return false; } }
async function report(name, data) {
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  try { const p = await writeJson(`${root}/reports`, `transcript-${name}-${stamp}.json`, data); log(`report: ${p}`); } catch (e) { log(`could not write the report: ${e.message}`, "err"); }
}

// ---------- project
async function activeProject() {
  const project = await ppro.Project.getActiveProject();
  if (!project) throw new Error("No active project. Open the project first.");
  const name = await tryAsync(() => project.name), path = await tryAsync(() => project.path);
  els["project-line"].textContent = `project: ${isErr(path) ? name : path}`;
  const file = String(isErr(path) ? name : path).split("/").pop();
  if (jobs && jobs.project && file !== jobs.project && name !== jobs.project) {
    throw new Error(`the import list was made for "${jobs.project}", the open project is "${name}"; refusing to run`);
  }
  return project;
}
async function clipsByPath(project) {
  const out = new Map();
  async function walk(folder) {
    for (const it of await folder.getItems()) {
      let clip = null;
      try { clip = ppro.ClipProjectItem.cast(it); } catch (e) { clip = null; }
      if (clip && typeof clip.getMediaFilePath === "function") {
        const seq = typeof clip.isSequence === "function" ? await tryAsync(() => clip.isSequence()) : false;
        if (seq !== true) {
          const p = await tryAsync(() => clip.getMediaFilePath());
          if (typeof p === "string" && p && !isErr(p)) { if (!out.has(normPath(p))) out.set(normPath(p), clip); continue; }
        }
      }
      // FolderItem.cast succeeds on non-folders: the reliable bin test is "does getItems() resolve"
      let folder2 = null;
      try { folder2 = ppro.FolderItem.cast(it); await folder2.getItems(); } catch (e) { folder2 = null; }
      if (folder2) await walk(folder2);
    }
  }
  await walk(await project.getRootItem());
  return out;
}
function runTransaction(project, label, build) {             // actions must be made INSIDE the transaction callback
  let committed = false, actionError = null;
  project.lockedAccess(() => {
    committed = project.executeTransaction((compound) => {
      try { build(compound); } catch (e) { actionError = e; }
    }, label);
  });
  if (actionError) throw actionError;
  if (!committed) throw new Error(`executeTransaction returned false: ${label}`);
}
function wordsOf(doc) { return (doc && doc.segments || []).reduce((a, s) => a.concat(s.words || []), []); }
async function snapshotProject(project, why) {
  const saved = await tryAsync(() => project.save());
  if (saved !== true) throw new Error(`project save returned ${saved}; nothing imported`);
  const path = await tryAsync(() => project.path);
  if (isErr(path) || !path) throw new Error(`no project path (${path}); nothing imported`);
  const src = await entryByPath(String(path));
  const buf = await src.read({ format: storage.formats.binary });
  const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
  const name = String(path).split("/").pop().replace(/\.prproj$/, `_${why}_${stamp}.prproj`);
  const dst = await (await folderByPath(`${root}/project_snapshots`)).createFile(name, { overwrite: false });
  await dst.write(buf, { format: storage.formats.binary });
  log(`project saved; copy kept: project_snapshots/${name}`, "ok");
  return name;
}
async function importedClips() {
  try { return JSON.parse(await readText(`${root}/imported_clips.json`)); } catch (e) { return {}; }
}

function setBusy(b) {
  busy = b;
  els.load.disabled = b;
  for (const id of ["check", "run", "restore"]) els[id].disabled = b || !jobs;
  els.stop.disabled = !b;
}

async function loadJobs() {
  root = normPath(String(els.folder.value || "").trim());
  jobs = null;
  if (!root) { els["jobs-line"].textContent = "Paste the transcripts folder path first."; setBusy(false); return; }
  try {
    jobs = JSON.parse(await readText(`${root}/import_jobs.json`));
    if (!jobs || !Array.isArray(jobs.clips)) throw new Error("import_jobs.json has no clips list");
    try { localStorage.setItem("transcript-import-folder", root); } catch (e) { /* not fatal */ }
    const words = jobs.clips.reduce((a, c) => a + (c.words || 0), 0);
    els["jobs-line"].textContent = `${jobs.clips.length} clips, ${words} words · written ${jobs.written || "?"}` + (jobs.project ? ` · for ${jobs.project}` : "");
    log(`import list loaded: ${jobs.clips.length} clips`, "ok");
  } catch (e) {
    jobs = null; els["jobs-line"].textContent = `could not read ${root}/import_jobs.json: ${e.message}`; log(e.message, "err");
  }
  setBusy(false);
}

// the dry run: is every clip in the project, and what does it carry now? Changes nothing.
async function checkImport() {
  if (busy || !jobs) return;
  setBusy(true);
  const rep = { mode: "check", started: new Date().toISOString(), clips: [] };
  try {
    const project = await activeProject();
    log("finding the clips in the project…");
    const clips = await clipsByPath(project);
    const imported = await importedClips();
    const n = { found: 0, missing: 0, ours: 0, other: 0, none: 0, noFile: 0 };
    for (const job of jobs.clips) {
      const clip = clips.get(normPath(job.path));
      const r = { name: job.name, path: job.path, words: job.words };
      rep.clips.push(r);
      if (!(await exists(`${root}/clips/${job.file}`))) { n.noFile++; r.no_file = true; log(`${job.name}: transcript file missing (clips/${job.file})`, "err"); }
      if (!clip) { n.missing++; r.found = false; log(`${job.name}: NOT IN THE PROJECT (${job.path})`, "err"); continue; }
      n.found++; r.found = true;
      const had = await tryAsync(() => ppro.Transcript.hasTranscript(clip));
      r.has_transcript = had === true; r.ours = !!imported[normPath(job.path)];
      if (had !== true) n.none++; else if (r.ours) n.ours++; else { n.other++; log(`${job.name}: already has a transcript: it will be backed up to backup/ first`, "warn"); }
    }
    rep.summary = n;
    log(`check: ${jobs.clips.length} clips · ${n.found} found · ${n.missing} not in the project · ${n.none} without a transcript · ` +
      `${n.ours} with an earlier import (replaced) · ${n.other} with another transcript (backed up first)` + (n.noFile ? ` · ${n.noFile} transcript files missing` : ""),
      (n.missing || n.noFile) ? "warn" : "ok");
  } catch (e) { log(`ERROR: ${e.message}`, "err"); rep.error = e.message; }
  finally { rep.finished = new Date().toISOString(); await report("check", rep); setBusy(false); }
}

async function importAll(restore) {
  if (busy || !jobs) return;
  setBusy(true); stopRequested = false;
  const rep = { mode: restore ? "restore" : "import", started: new Date().toISOString(), clips: [] };
  try {
    const project = await activeProject();
    rep.snapshot = await snapshotProject(project, restore ? "before-transcript-restore" : "before-transcripts");
    log("finding the clips in the project…");
    const clips = await clipsByPath(project);
    const imported = await importedClips();
    let ok = 0, failed = 0, done = 0;
    for (const job of jobs.clips) {
      if (stopRequested) { log("stopped", "warn"); break; }
      els.progress.textContent = `${++done}/${jobs.clips.length}: ${job.name}`;
      if (done % 10 === 0) await writeJson(root, "imported_clips.json", imported);   // kept as it goes
      const r = { path: job.path, name: job.name, file: job.file };
      rep.clips.push(r);
      const clip = clips.get(normPath(job.path));
      if (!clip) { r.error = "not in the project"; failed++; log(`${job.name}: not in the project`, "err"); continue; }
      const backup = `${root}/backup/${job.file}`;
      let text;
      try {
        if (restore) {
          if (!(await exists(backup))) { r.skipped = "no backup (the clip had no transcript before)"; log(`${job.name}: no backup, left as is`, "warn"); continue; }
          text = await readText(backup);
        } else {
          const had = await tryAsync(() => ppro.Transcript.hasTranscript(clip));
          r.had_transcript = had === true;
          if (had === true && !imported[normPath(job.path)] && !(await exists(backup))) {
            const old = await tryAsync(() => ppro.Transcript.exportToJSON(clip));
            if (isErr(old) || !old) { r.error = `could not back up the existing transcript: ${old}`; failed++; log(`${job.name}: ${r.error}; not imported`, "err"); continue; }
            await writeJson(`${root}/backup`, job.file, typeof old === "string" ? JSON.parse(old) : old);
            log(`${job.name}: its existing transcript backed up`);
          }
          text = await readText(`${root}/clips/${job.file}`);
        }
      } catch (e) { r.error = e.message; failed++; log(`${job.name}: ${e.message}`, "err"); continue; }
      const want = wordsOf(JSON.parse(text));
      try {
        runTransaction(project, `Import transcript ${job.name}`, (compound) => {
          const segs = ppro.Transcript.importFromJSON(text);
          if (!segs) throw new Error("importFromJSON returned nothing");
          const a = ppro.Transcript.createImportTextSegmentsAction(segs, clip);
          if (!a) throw new Error("createImportTextSegmentsAction returned a falsy action");
          compound.addAction(a);
        });
      } catch (e) { r.error = e.message; failed++; log(`${job.name}: import failed: ${e.message}`, "err"); continue; }
      // read back what Premiere now holds (it may apply the action a moment later)
      let got = [];
      for (const w of [200, 800, 2000, 4000]) {
        await sleep(w);
        const j = await tryAsync(() => ppro.Transcript.exportToJSON(clip));
        if (!isErr(j) && j) { try { got = wordsOf(typeof j === "string" ? JSON.parse(j) : j); } catch (e) { got = []; } }
        if (got.length >= want.length) break;
      }
      r.words_sent = want.length; r.words_read_back = got.length;
      const dt = got.length && want.length ? Math.max(Math.abs(got[0].start - want[0].start), Math.abs(got[got.length - 1].start - want[want.length - 1].start)) : null;
      r.max_time_diff_s = dt;
      const good = got.length >= 0.98 * want.length && got.length <= 1.02 * want.length && dt !== null && dt < 0.05;
      if (good && !restore) imported[normPath(job.path)] = { name: job.name, at: new Date().toISOString(), words: got.length, list_written: jobs.written || null };
      if (restore) delete imported[normPath(job.path)];
      if (good) ok++; else failed++;
      log(`${job.name}: ${restore ? "restored" : "imported"} ${got.length}/${want.length} words` + (dt !== null ? `, first/last word within ${(dt * 1000).toFixed(0)} ms` : ""), good ? "ok" : "warn");
    }
    await writeJson(root, "imported_clips.json", imported);
    const saved = await tryAsync(() => project.save());
    rep.saved = saved;
    log(saved === true ? "project saved" : `project save returned ${saved}`, saved === true ? "ok" : "warn");
    rep.summary = { ok, failed };
    els.progress.textContent = `${restore ? "restored" : "imported"}: ${ok} clips ok, ${failed} with problems`;
    log(els.progress.textContent, failed ? "warn" : "ok");
  } catch (e) { log(`ERROR: ${e.message}`, "err"); rep.error = e.message; }
  finally { rep.finished = new Date().toISOString(); await report(restore ? "restore" : "import", rep); setBusy(false); }
}

els.load.addEventListener("click", () => loadJobs().catch((e) => log(e.message, "err")));
els.check.addEventListener("click", checkImport);
els.run.addEventListener("click", () => importAll(false));
els.restore.addEventListener("click", () => importAll(true));
els.stop.addEventListener("click", () => { stopRequested = true; log("will stop after this clip", "warn"); });
try { const last = localStorage.getItem("transcript-import-folder"); if (last) { els.folder.value = last; loadJobs().catch((e) => log(e.message, "err")); } } catch (e) { /* first run */ }
