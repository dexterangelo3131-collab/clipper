const $ = (s) => document.querySelector(s);
const api = async (path, opts = {}) => {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
};
const fmt = (t) => {
  if (t == null || isNaN(t)) return "–";
  const m = Math.floor(t / 60), s = (t % 60).toFixed(1).padStart(4, "0");
  return `${m}:${s}`;
};
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let current = null;      // job id
let job = null;          // job data
let selected = new Set();
let pollTimer = null;
let markIn = null, markOut = null;
let stopAt = null;
let lastMomentsKey = "";

// ---------- status & settings ----------
async function loadStatus() {
  const st = await api("/api/status");
  const pill = $("#aiPill");
  pill.textContent = st.ai ? `AI: on (${st.ai_backend === "plan" ? "Claude plan" : "API key"})` : "AI: off (offline mode)";
  pill.className = "pill" + (st.ai ? " on" : "");
  pill.title = st.ai ? "Claude picks the moments and powers the AI Helpers" : "Settings → AI: sign in with your Claude plan (or add an API key)";
  window.hasAI = st.ai;
  return st;
}

$("#openSettings").onclick = async () => {
  const st = await api("/api/status");
  const f = $("#settingsForm");
  for (const el of f.elements) {
    if (!el.name) continue;
    const v = st.settings[el.name];
    if (el.type === "checkbox") el.checked = !!v;
    else el.value = v ?? "";
  }
  $("#keyAnthropic").value = $("#keyFreesound").value = "";
  const k = await api("/api/keys");
  $("#keyState").textContent = `· Anthropic ${k.anthropic ? "✓ set" : "not set"} · Freesound ${k.freesound ? "✓ set" : "not set"}`;
  $("#settings").showModal();
  aiCheck(false);
};
async function aiCheck(refresh) {
  $("#aiState").textContent = "· checking…";
  const a = await api(`/api/ai?refresh=${refresh ? 1 : 0}`);
  $("#aiState").textContent = a.backend === "api" ? "· ✓ using your API key"
    : a.cli_logged_in ? "· ✓ using your Claude plan" : a.cli ? "· Claude Code found, not signed in" : "· Claude Code not found";
  $("#aiLogin").hidden = a.cli_logged_in || !a.cli;
  if (refresh) loadStatus();
}
$("#aiCheck").onclick = () => aiCheck(true);
$("#aiLogin").onclick = async () => {
  try { await api("/api/ai/login", { method: "POST" }); $("#aiState").textContent = "· finish signing in in the new window, then press Check"; }
  catch (e) { alert(e.message); }
};
$("#openSfx").onclick = () => { $("#settings").close(); showTab("sounds"); };
$("#saveSettings").onclick = async (e) => {
  e.preventDefault();
  const f = $("#settingsForm"), body = {};
  for (const el of f.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") body[el.name] = el.checked;
    else if (el.type === "number") body[el.name] = Number(el.value);
    else body[el.name] = el.value.trim() || (el.name === "language" ? null : "");
  }
  await api("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const keys = {};
  if ($("#keyAnthropic").value.trim()) keys.anthropic = $("#keyAnthropic").value.trim();
  if ($("#keyFreesound").value.trim()) keys.freesound = $("#keyFreesound").value.trim();
  if (Object.keys(keys).length) {
    try { await api("/api/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(keys) }); }
    catch (err) { return alert(err.message); }
    $("#keyAnthropic").value = $("#keyFreesound").value = "";
    loadStatus();
  }
  $("#settings").close();
};
// a pasted key is saved even if the dialog is closed with ✕ / Esc / a click outside instead of Save
$("#settings").addEventListener("close", async () => {
  const keys = {};
  if ($("#keyAnthropic").value.trim()) keys.anthropic = $("#keyAnthropic").value.trim();
  if ($("#keyFreesound").value.trim()) keys.freesound = $("#keyFreesound").value.trim();
  $("#keyAnthropic").value = $("#keyFreesound").value = "";
  if (!Object.keys(keys).length) return;
  try { await api("/api/keys", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(keys) }); loadStatus(); }
  catch (err) { alert("Couldn't save the key: " + err.message); }
});
$("#openExports").onclick = () => api("/api/open-folder", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: job?.export_dir || null }) });

// ---------- new job ----------
const fileInput = $("#file"), drop = $("#drop");
fileInput.onchange = () => setFile(fileInput.files[0]);
drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = (e) => {
  e.preventDefault(); drop.classList.remove("over");
  if (e.dataTransfer.files[0]) { fileInput.files = e.dataTransfer.files; setFile(e.dataTransfer.files[0]); }
};
function setFile(f) {
  $("#dropText").textContent = f ? `${f.name} (${(f.size / 1e6).toFixed(0)} MB)` : "Drop a video file here or click to choose";
  drop.classList.toggle("has", !!f);
}
$("#go").onclick = async () => {
  const fd = new FormData();
  const url = $("#url").value.trim();
  if ($("#styleSel").value) fd.append("style_id", $("#styleSel").value);
  if ($("#campSel").value) fd.append("campaign_id", $("#campSel").value);
  if ($("#huntIn").value.trim()) fd.append("hunt", $("#huntIn").value.trim());
  if (fileInput.files[0]) fd.append("file", fileInput.files[0]);
  else if (url) fd.append("url", url);
  else return alert("Paste a link or choose a video file.");
  $("#go").disabled = true; $("#go").textContent = fileInput.files[0] ? "Uploading…" : "Starting…";
  try {
    const r = await api("/api/jobs", { method: "POST", body: fd });
    $("#url").value = ""; $("#huntIn").value = ""; fileInput.value = ""; setFile(null);
    await refreshList();
    openJob(r.id);
  } catch (e) { alert(e.message); }
  $("#go").disabled = false; $("#go").textContent = "Find clips";
};

// ---------- job list ----------
async function refreshList() {
  const list = await api("/api/jobs");
  $("#jobList").innerHTML = list.map((j) => `
    <div class="job-item ${j.id === current ? "active" : ""}" data-id="${j.id}">
      <div class="t">${esc(j.title)}</div>
      <div class="s ${j.status === "error" ? "err" : ""}">${j.status === "error" ? "error" : esc(j.stage)} · ${j.clips} clips${j.rendered ? `, ${j.rendered} rendered` : ""}</div>
    </div>`).join("") || `<p class="hint">No videos yet.</p>`;
  document.querySelectorAll(".job-item").forEach((el) => (el.onclick = () => openJob(el.dataset.id)));
}

async function openJob(id) {
  current = id; selected = new Set(); lastMomentsKey = ""; markIn = markOut = null; updateInOut();
  $("#empty").hidden = true; $("#jobView").hidden = false;
  $("#player").removeAttribute("src");
  await loadJob();
  refreshList();
}

async function loadJob() {
  if (!current) return;
  job = await api(`/api/jobs/${current}`);
  renderJob();
  clearTimeout(pollTimer);
  if (["running", "rendering"].includes(job.status)) pollTimer = setTimeout(async () => { await loadJob(); refreshList(); }, 1500);
}

function renderJob() {
  $("#jobTitle").textContent = job.title || job.id;
  const info = job.info ? `${job.info.width}×${job.info.height} · ${fmt(job.info.duration)}` : "";
  const eng = job.engine ? ` · picked by ${job.engine === "claude" ? "AI" : "offline picker"}` : "";
  $("#jobMeta").textContent = info + eng;

  const busy = ["running", "rendering"].includes(job.status);
  const pw = $("#progressWrap");
  pw.classList.toggle("done", !busy && job.status !== "error");
  $("#bar").style.width = `${Math.round((job.progress || 0) * 100)}%`;
  $("#stage").textContent = job.status === "error" ? `Error: ${job.error}` : `${job.stage}${job.progress ? ` · ${Math.round(job.progress * 100)}%` : ""}`;
  $("#log").textContent = (job.log || []).join("\n");
  $("#renderSel").disabled = busy || !selected.size;
  $("#renderAll").disabled = busy || !(job.moments || []).length;
  $("#capcutSel").disabled = busy || !(job.moments || []).length;
  $("#capcutSel").textContent = selected.size ? "Send selected to CapCut" : "Send all to CapCut";
  $("#jobHuntGo").disabled = busy || !job.source;

  const player = $("#player");
  if (job.source && !player.getAttribute("src")) player.src = `/ws/${job.id}/${job.source}`;

  const key = JSON.stringify(job.moments || []);
  if (key !== lastMomentsKey) { lastMomentsKey = key; renderMoments(); }
  if (window.renderKits) window.renderKits(job);
}

function renderMoments() {
  const ms = job.moments || [];
  $("#momentCount").textContent = ms.length ? `· ${ms.length}` : "";
  // keep an open "⬇ Raw clip" menu (and its message) open while the list refreshes during renders
  const rawOpen = {};
  document.querySelectorAll(".m details.rawdl[open]").forEach((d) => {
    const c = d.closest(".m");
    rawOpen[c.dataset.id] = { msg: c.querySelector(".rawmsg")?.textContent || "", busy: !!c.querySelector(".rawmenu button:disabled") };
  });
  $("#moments").innerHTML = ms.map((m) => {
    const rendered = !!m.file;
    const media = rendered
      ? `<video src="/ws/${job.id}/${encodeURI(m.file)}?v=${Date.now()}" controls preload="metadata"></video>`
      : m.thumb ? `<img src="/ws/${job.id}/${m.thumb}" alt="">` : "";
    return `
    <div class="m ${selected.has(m.id) ? "sel" : ""}" data-id="${m.id}">
      <div class="media ${rendered ? "vertical" : ""}">${media}
        <span class="score ${m.manual ? "manual" : ""}">${m.manual ? "manual" : m.score ?? "–"}</span>
        <input type="checkbox" class="pick" ${selected.has(m.id) ? "checked" : ""} title="Select for rendering">
      </div>
      <div class="body">
        <input class="title" value="${esc(m.title)}" title="Hook title (shown at the top)">
        <div class="times">
          <input class="st" type="number" step="0.1" value="${m.start}"> →
          <input class="en" type="number" step="0.1" value="${m.end}">
          <span>${(m.end - m.start).toFixed(0)}s</span>
          ${rendered ? `<span class="badge">● rendered${m.layout ? " · " + m.layout : ""}${m.sfx_used?.length ? ` · ${m.sfx_used.length} SFX` : ""}</span>` : ""}
          ${m.capcut ? `<span class="badge cc" title="${esc(m.capcut)}">● CapCut</span>` : ""}
          ${rawBadges(m)}
        </div>
        <div class="reason">${m.hunt ? `<span class="badge hunt" title="Found by Moment Hunter">🎯 ${esc(m.hunt)}</span> ` : ""}${esc(m.reason)}</div>
        <div class="btns">
          <button class="prev">▶ Preview</button>
          <button class="rend">Render</button>
          <button class="ai ghost" title="Hooks, post captions, rule check and Edit Doctor for this clip">✨ AI</button>
          <button class="capfix ghost" title="Fix caption words (typos, names) before rendering">✏ Captions</button>
          ${rendered ? `<button class="posted ${m.posted_at ? "primary" : "ghost"}" title="Counts toward your daily goal (Today tab)">${m.posted_at ? "✓ Posted" : "Mark posted"}</button>` : ""}
          <button class="cc ghost" title="Make an editable CapCut project (video + caption layers + SFX track)">CapCut</button>
          <button class="del ghost">Delete</button>
          ${rendered ? `<a href="/ws/${job.id}/${encodeURI(m.file)}" download>Download</a>` : ""}
          <details class="rawdl">
            <summary class="ghost" title="Unedited file of this moment, to edit yourself">⬇ Raw clip</summary>
            <div class="rawmenu">
              <button data-kind="raw" data-pad="0">Raw cut ${rawReady(m, "raw")} <span class="hint">original size &amp; sound, no edits</span></button>
              <button data-kind="raw" data-pad="2">Raw + 2 s extra ${rawReady(m, "raw_pad")} <span class="hint">handles before / after for trimming</span></button>
              <button data-kind="clean" data-pad="0">Clean 9:16 ${rawReady(m, "clean")} <span class="hint">cropped / face-tracked, no captions, SFX or music</span></button>
              <div class="hint rawmsg"></div>
            </div>
          </details>
        </div>
        ${(m.variants || []).length ? `<div class="variants">A/B: ${m.variants.map((v) =>
          `<a href="/ws/${job.id}/${encodeURI(v.file)}" target="_blank" title="${esc(v.title)}">${v.letter}</a>`).join(" ")}</div>` : ""}
      </div>
    </div>`;
  }).join("");

  document.querySelectorAll(".m").forEach((card) => {
    const id = Number(card.dataset.id);
    const m = ms.find((x) => x.id === id);
    const ro = rawOpen[card.dataset.id];
    if (ro) {
      card.querySelector("details.rawdl").open = true;
      card.querySelector(".rawmsg").textContent = ro.msg;
      if (ro.busy) card.querySelectorAll(".rawmenu button").forEach((x) => (x.disabled = true));
    }
    const done = rawReadyLinks[id];
    if (done) {
      card.querySelector("details.rawdl").open = true;
      const box = card.querySelector(".rawmsg");
      box.innerHTML = `✓ Ready (${done.mb} MB)<a class="rawgo" href="${done.url}" download="${esc(done.name)}">⬇ Download ${esc(done.name)}</a>` +
        `<button class="ghost tiny rawshow">📂 Show file</button>`;
      box.querySelector(".rawgo").onclick = () => setTimeout(() => { delete rawReadyLinks[id]; }, 500);
      box.querySelector(".rawshow").onclick = () => api(`/api/jobs/${job.id}/moments/${id}/source/reveal`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ file: done.file }) }).catch((e) => alert(e.message));
    }
    card.querySelector(".pick").onchange = (e) => {
      e.target.checked ? selected.add(id) : selected.delete(id);
      card.classList.toggle("sel", e.target.checked);
      $("#renderSel").disabled = !selected.size || ["running", "rendering"].includes(job.status);
    };
    card.querySelector(".prev").onclick = () => preview(m.start, m.end);
    card.querySelector(".rend").onclick = () => doRender([id]);
    card.querySelector("button.cc").onclick = () => doCapcut([id]);
    card.querySelector("button.ai").onclick = () => window.openHelpers?.(job.id, id);
    card.querySelector("button.capfix").onclick = () => openCapFix(id);
    card.querySelectorAll(".rawmenu button").forEach((b) => (b.onclick = async () => {
      // the list can refresh while we wait (renders poll), so always act on the card that's on screen now
      const cur = () => document.querySelector(`.m[data-id="${id}"]`);
      const say = (t) => { const el = cur()?.querySelector(".rawmsg"); if (el) el.textContent = t; };
      const lock = (on) => cur()?.querySelectorAll(".rawmenu button").forEach((x) => (x.disabled = on));
      const jid = job.id;
      lock(true);
      say(b.dataset.kind === "clean"
        ? "Cropping to 9:16… (about as long as a render; waits if another render is running)"
        : "Cutting from the source… (~10–60 s)");
      try {
        const r = await api(`/api/jobs/${jid}/moments/${id}/source`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: b.dataset.kind, pad: Number(b.dataset.pad) }) });
        // browsers often block a download that doesn't come straight from a click (this one waited for ffmpeg),
        // so show a real link to click, plus "show file" for the copy in the export folder
        rawReadyLinks[id] = { url: encodeURI(r.url), name: r.name, mb: r.mb, file: r.file };
        lock(false);
        loadJob();   // re-draws the card: ⬇ RAW badge + the download link below
        return;
      } catch (e) { say(e.message); }
      lock(false);
    }));
    card.querySelector("button.posted")?.addEventListener("click", async () => {
      await api(`/api/jobs/${job.id}/moments/${id}/posted`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ posted: !m.posted_at }) });
      loadJob();
    });
    card.querySelector(".del").onclick = async () => {
      if (!confirm("Remove this moment from the list?")) return;
      await api(`/api/jobs/${job.id}/moments/${id}`, { method: "DELETE" });
      selected.delete(id); loadJob();
    };
    const save = async (patch) => {
      try { await api(`/api/jobs/${job.id}/moments`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, ...patch }) }); loadJob(); }
      catch (e) { alert(e.message); loadJob(); }
    };
    card.querySelector(".title").onchange = (e) => save({ title: e.target.value });
    card.querySelector(".st").onchange = (e) => save({ start: Number(e.target.value), end: m.end });
    card.querySelector(".en").onchange = (e) => save({ start: m.start, end: Number(e.target.value) });
  });
}

const rawReadyLinks = {};   // moment id -> the file just made (shown as a click-to-download link)
// raw / clean files made for a moment: fresh = cut from the moment's current start/end
const RAW_LABEL = { raw: "RAW", raw_pad: "RAW +2s", clean: "CLEAN 9:16" };
const rawFresh = (m, r) => r && Math.abs(r.start - m.start) < 0.05 && Math.abs(r.end - m.end) < 0.05;
function rawBadges(m) {
  return Object.entries(m.raw_files || {}).map(([slot, r]) => rawFresh(m, r)
    ? `<a class="badge rawb" href="/ws/${job.id}/${encodeURI(r.file)}" download title="Raw file ready for the current times – click to download">⬇ ${RAW_LABEL[slot] || slot}</a>`
    : `<span class="badge rawb old" title="Made for ${r.start}→${r.end}s; the times changed since. Export it again from ⬇ Raw clip.">${RAW_LABEL[slot] || slot} (old times)</span>`).join("");
}
function rawReady(m, slot) {
  const r = (m.raw_files || {})[slot];
  return !r ? "" : rawFresh(m, r) ? `<b class="rawok">✓ ready</b>` : `<b class="rawold">old times</b>`;
}

function preview(s, e) {
  const p = $("#player");
  p.currentTime = s; stopAt = e; p.play();
  p.scrollIntoView({ behavior: "smooth", block: "center" });
}
$("#player").ontimeupdate = (ev) => { if (stopAt && ev.target.currentTime >= stopAt) { ev.target.pause(); stopAt = null; } };

async function doRender(ids) {
  try {
    await api(`/api/jobs/${job.id}/render`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
    loadJob(); refreshList();
  } catch (e) { alert(e.message); }
}
$("#renderSel").onclick = () => doRender([...selected]);

// ---------- caption fixer ----------
let capClip = null, capWordsList = [], capEdits = {};
async function openCapFix(id) {
  capClip = id; capEdits = {};
  $("#capMsg").textContent = "";
  $("#capInfo").textContent = `· clip #${id}`;
  $("#capWords").innerHTML = `<p class="hint">Loading…</p>`;
  $("#capDlg").showModal();
  capWordsList = await api(`/api/jobs/${job.id}/clips/${id}/words`);
  renderCapWords();
}
function renderCapWords(aiFix = {}) {
  $("#capWords").innerHTML = capWordsList.map((w) => {
    const cur = capEdits[w.i] ?? w.word;
    const cls = capEdits[w.i] !== undefined ? (aiFix[w.i] ? "ai" : "ed") : "";
    return `<input class="cw ${cls}" data-i="${w.i}" value="${esc(cur)}" size="${Math.max(2, cur.length)}" title="${esc(aiFix[w.i] || fmt(w.start))}">`;
  }).join("");
  $("#capWords").querySelectorAll(".cw").forEach((el) => {
    el.oninput = () => { el.size = Math.max(2, el.value.length); };
    el.onchange = () => {
      const w = capWordsList.find((x) => x.i === +el.dataset.i);
      if (el.value.trim() === w.word) delete capEdits[w.i]; else capEdits[w.i] = el.value.trim();
      el.classList.toggle("ed", capEdits[w.i] !== undefined);
      $("#capMsg").textContent = `${Object.keys(capEdits).length} change(s)`;
    };
  });
}
$("#capAI").onclick = async () => {
  const b = $("#capAI"); b.disabled = true; b.textContent = "Reading…";
  try {
    const r = await api("/api/helpers/fixwords", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job: job.id, clip: capClip }) });
    const why = {};
    r.fixes.forEach((f) => { capEdits[f.i] = f.word; why[f.i] = "AI: " + f.why; });
    renderCapWords(why);
    $("#capMsg").textContent = r.fixes.length ? `AI fixed ${r.fixes.length} word(s) (purple). Check them, then save.` : "AI found nothing to fix.";
  } catch (e) { $("#capMsg").innerHTML = `<span class="err-text">${esc(e.message)}</span>`; }
  b.disabled = false; b.textContent = "✨ AI fix typos";
};
async function capSave(render) {
  if (Object.keys(capEdits).length) {
    await api(`/api/jobs/${job.id}/words`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ edits: capEdits }) });
  }
  $("#capDlg").close();
  if (render) doRender([capClip]); else loadJob();
}
$("#capSave").onclick = () => capSave(false).catch((e) => alert(e.message));
$("#capSaveRender").onclick = () => capSave(true).catch((e) => alert(e.message));

async function jobHunt() {
  const q = $("#jobHunt").value.trim();
  if (!q) return $("#jobHunt").focus();
  try {
    await api("/api/helpers/hunt", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job: job.id, hunt: q, count: Number($("#jobHuntN").value) }) });
    $("#jobHunt").value = "";
    loadJob(); refreshList();
  } catch (e) { alert(e.message); }
}
$("#jobHuntGo").onclick = jobHunt;
$("#jobHunt").onkeydown = (e) => { if (e.key === "Enter") jobHunt(); };
$("#renderAll").onclick = () => doRender(null);

// ---------- CapCut bridge ----------
async function doCapcut(ids) {
  try {
    await api(`/api/jobs/${job.id}/capcut`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });
    loadJob(); refreshList();
  } catch (e) { alert(e.message); }
}
$("#capcutSel").onclick = () => doCapcut(selected.size ? [...selected] : null);
async function capcutStatus() {
  try {
    const st = await api("/api/capcut");
    const bar = $("#capcutBar");
    $("#capcutSel").hidden = !st.available;
    bar.hidden = !st.pending;
    $("#capcutMsg").textContent = st.pending
      ? `${st.pending} CapCut project(s) ready. ${st.running ? "Close CapCut, then press Add to CapCut." : "Press Add to CapCut to list them."}`
      : "";
  } catch {}
}
$("#capcutRegister").onclick = async () => {
  try { await api("/api/capcut/register", { method: "POST" }); alert("Done: open CapCut, the new projects are at the top of your list."); }
  catch (e) { alert(e.message); }
  capcutStatus();
};
setInterval(capcutStatus, 5000);
capcutStatus();

// ---------- manual clipping ----------
function updateInOut() { $("#inOut").textContent = `IN ${fmt(markIn)} · OUT ${fmt(markOut)}`; }
$("#setIn").onclick = () => { markIn = $("#player").currentTime; updateInOut(); };
$("#setOut").onclick = () => { markOut = $("#player").currentTime; updateInOut(); };
$("#addManual").onclick = async () => {
  if (markIn == null || markOut == null || markOut <= markIn) return alert("Set IN, then OUT (OUT must be after IN).");
  try {
    await api(`/api/jobs/${job.id}/moments`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start: markIn, end: markOut, title: $("#manualTitle").value.trim() || null }) });
    markIn = markOut = null; updateInOut(); $("#manualTitle").value = "";
    loadJob();
  } catch (e) { alert(e.message); }
};

// ---------- dialogs: X button in the corner + tap outside to close ----------
document.querySelectorAll("dialog").forEach((d) => {
  const x = document.createElement("button");
  x.type = "button"; x.className = "dlg-x"; x.title = "Close"; x.setAttribute("aria-label", "Close"); x.textContent = "✕";
  x.onclick = () => d.close();
  d.prepend(x);
  d.addEventListener("click", (e) => {
    if (e.target !== d) return; // only clicks on the dim backdrop, not inside the window
    const r = d.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close();
  });
});

// ---------- boot ----------
(async () => {
  await loadStatus();
  await refreshList();
  const first = document.querySelector(".job-item");
  if (first) openJob(first.dataset.id);
})();
