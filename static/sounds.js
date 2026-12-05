// Sounds tab: sound-effect library (MyInstants + Freesound + packs + uploads) and music library.
let sndData = null, musData = null, sndPlayer = new Audio(), sndMode = "sfx";
const QUICK = ["vine boom", "bruh", "fahhh", "whoosh", "metal pipe", "rizz", "sigma", "emotional damage", "anime wow",
  "cash register", "record scratch", "bass drop", "huh", "sad violin", "dun dun dun", "error"];
const postJ = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

// ---- send library files to CapCut: copy the file to the clipboard (Ctrl+V in CapCut), show it, or drag the row ----
function toast(msg) {
  let t = document.getElementById("toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
  t.textContent = msg; t.classList.add("on");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("on"), 3800);
}
const LIB_URL = { sfx: "/api/sfx/file/", music: "/api/music/file/", broll: "/api/broll/file/" };
function capcutBtns(kind, path) {
  return `<button class="ghost tiny cc" data-kind="${kind}" data-path="${esc(path)}" title="Copy this file, then click in CapCut and press Ctrl+V">⧉ CapCut</button>` +
    `<button class="ghost tiny rv" data-kind="${kind}" data-path="${esc(path)}" title="Show the file in Explorer (drag it from there into CapCut)">📂</button>`;
}
function bindCapcut(root) {
  root.querySelectorAll("button.cc").forEach((b) => (b.onclick = async (e) => {
    e.preventDefault(); e.stopPropagation();
    try { const r = await postJ("/api/lib/copy", { kind: b.dataset.kind, path: b.dataset.path }); toast(`Copied “${r.file}”. In CapCut, click the timeline or Media panel and press Ctrl+V.`); b.textContent = "✓ copied"; setTimeout(() => (b.textContent = "⧉ CapCut"), 2500); }
    catch (err) { alert(err.message); }
  }));
  root.querySelectorAll("button.rv").forEach((b) => (b.onclick = (e) => {
    e.preventDefault(); e.stopPropagation();
    postJ("/api/lib/reveal", { kind: b.dataset.kind, path: b.dataset.path }).catch((err) => alert(err.message));
  }));
  // drag a row straight out of the browser (works where the drop target accepts browser file drags)
  root.querySelectorAll("[data-drag-kind]").forEach((el) => {
    el.draggable = true;
    el.ondragstart = (e) => {
      const kind = el.dataset.dragKind, path = el.dataset.path, name = path.split("/").pop();
      const mime = kind === "broll" ? "video/mp4" : name.endsWith(".wav") ? "audio/wav" : "audio/mpeg";
      e.dataTransfer.setData("DownloadURL", `${mime}:${name}:${location.origin}${LIB_URL[kind]}${encodeURI(path)}`);
    };
  });
}

function playSnd(src, btn) {
  const same = sndPlayer.src.endsWith(src) && !sndPlayer.paused;
  sndPlayer.pause();
  document.querySelectorAll(".play.on").forEach((b) => b.classList.remove("on"));
  if (same) return;
  sndPlayer = new Audio(src);
  sndPlayer.play().catch(() => {});
  btn?.classList.add("on");
  sndPlayer.onended = () => btn?.classList.remove("on");
}
function bindPlays(root) {
  root.querySelectorAll(".play").forEach((b) => (b.onclick = (e) => { e.preventDefault(); playSnd(b.dataset.src, b); }));
}

async function loadSounds() {
  if (sndMode === "music") return loadMusic();
  sndData = await api("/api/sfx");
  const cats = sndData.categories;
  const on = sndData.sounds.filter((s) => s.enabled).length;
  $("#sndMeta").textContent = `${sndData.sounds.length} sounds · ${on} switched on · Clipper places them by category when it renders`;
  const keep = $("#sfxCat").value;
  $("#sfxCat").innerHTML = cats.map((c) => `<option value="${c}">${c} – ${esc(sndData.help[c] || "")}</option>`).join("");
  $("#sfxCat").value = keep || "meme";
  $("#sfxSource").querySelector('[value="freesound"]').textContent = sndData.freesound ? "Freesound (CC0)" : "Freesound (add free key in Settings)";
  $("#sfxQuick").innerHTML = QUICK.map((q) => `<button class="chip" data-q="${q}">${q}</button>`).join("");
  $("#sfxQuick").querySelectorAll(".chip").forEach((b) => (b.onclick = () => { $("#sfxQuery").value = b.dataset.q; $("#sfxSource").value = "myinstants"; sfxSearch(); }));
  $("#sfxPacks").innerHTML = Object.entries(sndData.packs).map(([k, p]) => `
    <button class="pack" data-k="${k}"><b>${esc(p.label)}</b><span>${p.count} sounds</span></button>`).join("");
  $("#sfxPacks").querySelectorAll(".pack").forEach((b) => (b.onclick = async () => {
    b.disabled = true; const t = b.querySelector("span"); t.textContent = "adding… (~20 s)";
    try { const r = await postJ("/api/sfx/pack", { name: b.dataset.k }); t.textContent = `added ${r.added.length}` + (r.failed.length ? `, ${r.failed.length} failed` : ""); }
    catch (e) { t.textContent = e.message; }
    b.disabled = false; renderSfxLib();
  }));
  renderSfxLib();
}
window.loadSounds = loadSounds;

async function renderSfxLib() {
  sndData = await api("/api/sfx");
  const q = $("#sfxFilter").value.trim().toLowerCase(), onlyOn = $("#sfxOnlyOn").checked;
  const by = {};
  sndData.sounds.filter((s) => (!q || s.name.toLowerCase().includes(q)) && (!onlyOn || s.enabled))
    .forEach((s) => (by[s.category] ||= []).push(s));
  const catOpts = (sel) => sndData.categories.map((c) => `<option ${c === sel ? "selected" : ""}>${c}</option>`).join("");
  $("#sfxLib").innerHTML = sndData.categories.filter((c) => by[c]).map((c) => `
    <section class="card snd-cat"><h4>${c} <span class="hint">${by[c].length} · ${esc(sndData.help[c] || "")}</span></h4>
      ${by[c].map((s) => `
      <div class="snd-row ${s.enabled ? "" : "off"}" data-path="${esc(s.path)}" data-drag-kind="sfx" title="${esc(s.source)} · ${esc(s.license)}${s.credit ? " · " + esc(s.credit) : ""}">
        <button class="play" data-src="/api/sfx/file/${encodeURI(s.path)}">▶</button>
        <span class="nm">${esc(s.name)}</span>
        ${capcutBtns("sfx", s.path)}
        <select class="mv">${catOpts(s.category)}</select>
        <label class="sw"><input type="checkbox" class="on" ${s.enabled ? "checked" : ""}><i></i></label>
        <button class="ghost tiny del" title="Delete">✕</button>
      </div>`).join("")}</section>`).join("") || `<p class="hint">No sounds match.</p>`;
  bindPlays($("#sfxLib")); bindCapcut($("#sfxLib"));
  $("#sfxLib").querySelectorAll(".snd-row").forEach((row) => {
    const path = row.dataset.path;
    row.querySelector(".on").onchange = async (e) => { await postJ("/api/sfx/toggle", { path, enabled: e.target.checked }); row.classList.toggle("off", !e.target.checked); };
    row.querySelector(".mv").onchange = async (e) => { await postJ("/api/sfx/move", { path, category: e.target.value }); renderSfxLib(); };
    row.querySelector(".del").onclick = async () => { if (!confirm("Delete this sound from your library?")) return; await postJ("/api/sfx/delete", { path }); renderSfxLib(); };
  });
}

function resultRows(items, addLabel) {
  return items.map((it, i) => `
    <div class="snd-row"><button class="play" data-src="${esc(it.preview)}">▶</button>
      <span class="nm">${esc(it.name)}</span>
      <span class="hint">${it.duration ? it.duration + " s · " : ""}${esc(it.source === "freesound" ? "Freesound · " + it.user : "MyInstants")}</span>
      <button class="ghost add" data-i="${i}">${addLabel}</button></div>`).join("") || `<p class="hint">Nothing found.</p>`;
}

async function sfxSearch() {
  const q = $("#sfxQuery").value.trim();
  if (!q) return $("#sfxQuery").focus();
  $("#sfxResults").innerHTML = `<p class="hint">Searching…</p>`;
  try {
    const items = await api(`/api/sfx/search?q=${encodeURIComponent(q)}&source=${$("#sfxSource").value}`);
    $("#sfxResults").innerHTML = resultRows(items, "+ Add");
    bindPlays($("#sfxResults"));
    $("#sfxResults").querySelectorAll(".add").forEach((b) => (b.onclick = async () => {
      b.disabled = true; b.textContent = "Adding…";
      try { await postJ("/api/sfx/download", { item: items[b.dataset.i], category: $("#sfxCat").value }); b.textContent = "✓ " + $("#sfxCat").value; renderSfxLib(); }
      catch (e) { alert(e.message); b.textContent = "+ Add"; b.disabled = false; }
    }));
  } catch (e) { $("#sfxResults").innerHTML = `<p class="err-text">${esc(e.message)}</p>`; }
}
$("#sfxSearch").onclick = sfxSearch;
$("#sfxQuery").onkeydown = (e) => { if (e.key === "Enter") sfxSearch(); };
$("#sfxFilter").oninput = () => renderSfxLib();
$("#sfxOnlyOn").onchange = () => renderSfxLib();
$("#sfxFolder").onclick = () => postJ("/api/open-folder", { path: "__sfx__" }).catch((e) => alert(e.message));

function dropZone(zone, input, send) {
  input.onchange = () => input.files.length && send(input.files);
  zone.ondragover = (e) => { e.preventDefault(); zone.classList.add("over"); };
  zone.ondragleave = () => zone.classList.remove("over");
  zone.ondrop = (e) => { e.preventDefault(); zone.classList.remove("over"); if (e.dataTransfer.files.length) send(e.dataTransfer.files); };
}
async function upload(url, field, value, files) {
  const fd = new FormData(); fd.append(field, value);
  for (const f of files) fd.append("files", f);
  try { const r = await api(url, { method: "POST", body: fd }); return r.added.length; } catch (e) { alert(e.message); return 0; }
}
dropZone($("#sfxDrop"), $("#sfxFiles"), async (files) => { await upload("/api/sfx/upload", "category", $("#sfxCat").value, files); renderSfxLib(); });

// ---- music ----
async function loadMusic() {
  musData = await api("/api/music");
  $("#sndMeta").textContent = `${musData.tracks.length} tracks · auto-lowered under speech · ` +
    (musData.tracks.length ? "used when “Background music” is on in Settings" : "add a few tracks to switch music on");
  const keep = $("#musMood").value;
  $("#musMood").innerHTML = musData.moods.map((m) => `<option value="${m}">${m} – ${esc(musData.help[m])}</option>`).join("");
  $("#musMood").value = keep || "chill";
  $("#musSites").innerHTML = musData.sites.map((s) => `<div><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.name)} ↗</a> <span class="hint">${esc(s.note)}</span></div>`).join("");
  const by = {};
  musData.tracks.forEach((t) => (by[t.mood] ||= []).push(t));
  $("#musLib").innerHTML = musData.moods.map((m) => `
    <section class="card snd-cat"><h4>${m} <span class="hint">${(by[m] || []).length} · ${esc(musData.help[m])}</span></h4>
      ${(by[m] || []).map((t) => `
      <div class="snd-row ${t.enabled ? "" : "off"}" data-path="${esc(t.path)}" data-drag-kind="music" title="${esc(t.source)} · ${esc(t.license)}">
        <button class="play" data-src="/api/music/file/${encodeURI(t.path)}">▶</button>
        <span class="nm">${esc(t.name)}${t.content_id ? ` <span style="color:var(--warn);font-size:11px" title="Registered with YouTube Content ID: may get a claim on YouTube">⚠ Content ID</span>` : ""}</span>
        ${capcutBtns("music", t.path)}
        <label class="sw"><input type="checkbox" class="on" ${t.enabled ? "checked" : ""}><i></i></label>
        <button class="ghost tiny del" title="Delete">✕</button>
      </div>`).join("") || `<p class="hint">Empty.</p>`}</section>`).join("");
  bindPlays($("#musLib")); bindCapcut($("#musLib"));
  $("#musLib").querySelectorAll(".snd-row").forEach((row) => {
    const path = row.dataset.path;
    row.querySelector(".on").onchange = async (e) => { await postJ("/api/music/toggle", { path, enabled: e.target.checked }); row.classList.toggle("off", !e.target.checked); };
    row.querySelector(".del").onclick = async () => { if (!confirm("Delete this track?")) return; await postJ("/api/music/delete", { path }); loadMusic(); };
  });
  $("#musSearch").disabled = !musData.freesound;
  $("#musQuery").placeholder = musData.freesound ? "phonk, lofi, epic, suspense…" : "Add a free Freesound key in Settings to search";
}
async function musSearch() {
  const q = $("#musQuery").value.trim(); if (!q) return;
  $("#musResults").innerHTML = `<p class="hint">Searching…</p>`;
  try {
    const items = await api(`/api/music/search?q=${encodeURIComponent(q)}`);
    $("#musResults").innerHTML = resultRows(items, "+ Add");
    bindPlays($("#musResults"));
    $("#musResults").querySelectorAll(".add").forEach((b) => (b.onclick = async () => {
      b.disabled = true; b.textContent = "Adding…";
      try { await postJ("/api/music/download", { item: items[b.dataset.i], mood: $("#musMood").value }); b.textContent = "✓ added"; loadMusic(); }
      catch (e) { alert(e.message); b.textContent = "+ Add"; b.disabled = false; }
    }));
  } catch (e) { $("#musResults").innerHTML = `<p class="err-text">${esc(e.message)}</p>`; }
}
// ---- trending free music (Pixabay, ranked by downloads per day) ----
const TREND_MOODS = ["motivational", "phonk", "epic", "hype", "chill", "sad", "suspense", "funny"];
let trendMood = "motivational", trendItems = [];
function renderTrendMoods() {
  $("#musTrendMoods").innerHTML = TREND_MOODS.map((m) => `<button class="chip ${m === trendMood ? "on" : ""}" data-m="${m}">${m === "motivational" ? "💪 " : ""}${m}</button>`).join("");
  $("#musTrendMoods").querySelectorAll(".chip").forEach((b) => (b.onclick = () => { trendMood = b.dataset.m; $("#musTrendQ").value = ""; renderTrendMoods(); musTrend(); }));
}
const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
function renderTrend() {
  const hide = $("#musNoCid").checked;
  const have = new Set((musData?.tracks || []).map((t) => (t.path.match(/_(\d+)\.mp3$/) || [])[1]));
  const rows = trendItems.map((it, i) => ({ it, i })).filter(({ it }) => !hide || !it.content_id);
  $("#musTrend").innerHTML = rows.map(({ it, i }) => `
    <div class="snd-row" title="${esc(it.tags.join(", "))} · uploaded ${esc(it.uploaded)}">
      <button class="play" data-src="${esc(it.preview)}">▶</button>
      <span class="nm"><a href="${esc(it.page)}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">${esc(it.name)}</a>
        <span class="hint">· ${esc(it.user)}</span></span>
      <span class="hot" title="${nf(it.downloads)} downloads in ${it.days} days">🔥 ${it.per_day >= 10 ? Math.round(it.per_day) : it.per_day}/day</span>
      ${it.content_id ? `<span class="cid" title="Registered with YouTube Content ID">⚠ Content ID</span>` : ""}
      <span class="hint">${mmss(it.duration)}</span>
      <button class="ghost add" data-i="${i}" ${have.has(it.id) ? "disabled" : ""}>${have.has(it.id) ? "✓ added" : "+ Add"}</button>
    </div>`).join("") || `<p class="hint">Nothing found.</p>`;
  bindPlays($("#musTrend"));
  $("#musTrend").querySelectorAll(".add").forEach((b) => (b.onclick = async () => {
    const it = trendItems[b.dataset.i];
    const mood = TREND_MOODS.includes(trendMood) && !$("#musTrendQ").value.trim() ? trendMood : $("#musMood").value;
    b.disabled = true; b.textContent = "Adding…";
    try { await postJ("/api/music/download", { item: it, mood }); b.textContent = "✓ " + mood; loadMusic(); }
    catch (e) { alert(e.message); b.textContent = "+ Add"; b.disabled = false; }
  }));
}
async function musTrend() {
  const q = $("#musTrendQ").value.trim();
  $("#musTrend").innerHTML = `<p class="hint">Looking up what's trending on Pixabay… (~20–30 s)</p>`;
  try {
    const r = await api(`/api/music/trending?mood=${encodeURIComponent(trendMood)}&q=${encodeURIComponent(q)}`);
    trendItems = r.items; renderTrend();
  } catch (e) { $("#musTrend").innerHTML = `<p class="err-text">${esc(e.message)}</p>`; }
}
$("#musTrendGo").onclick = musTrend;
$("#musTrendQ").onkeydown = (e) => { if (e.key === "Enter") musTrend(); };
$("#musNoCid").onchange = renderTrend;
renderTrendMoods();

$("#musSearch").onclick = musSearch;
$("#musQuery").onkeydown = (e) => { if (e.key === "Enter") musSearch(); };
$("#musFolder").onclick = () => postJ("/api/open-folder", { path: "__music__" }).catch((e) => alert(e.message));
dropZone($("#musDrop"), $("#musFiles"), async (files) => { await upload("/api/music/upload", "mood", $("#musMood").value, files); loadMusic(); });

$("#sndMode").querySelectorAll("button").forEach((b) => (b.onclick = () => {
  sndMode = b.dataset.m;
  $("#sndMode").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
  $("#sfxPane").hidden = sndMode !== "sfx"; $("#musicPane").hidden = sndMode !== "music";
  sndPlayer.pause(); loadSounds();
}));
