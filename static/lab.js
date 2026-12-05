// Style Lab tab
let styleCur = null, styleTimer = null;
const nf = (n) => (n == null ? "–" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "K" : String(n));
const li = (arr) => (arr && arr.length ? `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="hint">–</p>`);

const PANELS = ["today", "lab", "inspire", "sounds", "broll", "helpers", "scout", "live", "analytics"];
const LOADERS = {
  today: () => window.loadToday?.(), broll: () => window.loadBroll?.(),
  lab: () => refreshStyles(), inspire: () => window.loadInspire?.(), sounds: () => window.loadSounds?.(),
  helpers: () => window.loadHelpers?.(), scout: () => window.loadScout?.(), live: () => window.loadLive?.(),
  analytics: () => window.loadAnalytics?.(),
  engine: () => { loadStyleOptions(); window.loadCampaignOptions?.(); },
};
function showTab(name) {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === name));
  document.querySelector(".layout").classList.toggle("lab-mode", name !== "engine");
  PANELS.forEach((p) => { const el = document.getElementById(p); if (el) el.hidden = p !== name; });
  LOADERS[name]?.();
}
document.querySelectorAll(".tab").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));

async function loadStyleOptions() {
  const list = await api("/api/styles");
  const sel = $("#styleSel"), keep = sel.value;
  sel.innerHTML = `<option value="">Default settings</option>` +
    list.filter((s) => s.has_profile).map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  sel.value = keep;
}

async function refreshStyles() {
  const list = await api("/api/styles");
  $("#styleList").innerHTML = list.map((s) => `
    <div class="style-item ${s.id === styleCur ? "active" : ""}" data-id="${s.id}">
      <div><div>${esc(s.name)}</div><div class="s">${s.videos} videos · ${s.status === "ready" ? (s.engine === "claude" ? "AI profile" : "stats profile") : esc(s.stage)}</div></div>
      <span>›</span>
    </div>`).join("") || `<p class="hint">No styles yet.</p>`;
  document.querySelectorAll(".style-item").forEach((el) => (el.onclick = () => openStyle(el.dataset.id)));
  loadStyleOptions();
}

const sFiles = $("#styleFiles"), sDrop = $("#styleDrop");
sFiles.onchange = () => setStyleFiles();
sDrop.ondragover = (e) => { e.preventDefault(); sDrop.classList.add("over"); };
sDrop.ondragleave = () => sDrop.classList.remove("over");
sDrop.ondrop = (e) => { e.preventDefault(); sDrop.classList.remove("over"); sFiles.files = e.dataTransfer.files; setStyleFiles(); };
function setStyleFiles() {
  const n = sFiles.files.length;
  $("#styleDropText").textContent = n ? `${n} file${n > 1 ? "s" : ""} added` : "…or add video files";
  sDrop.classList.toggle("has", !!n);
}

$("#analyzeStyle").onclick = async () => {
  const fd = new FormData();
  fd.append("name", $("#styleName").value);
  fd.append("urls", $("#styleUrls").value);
  for (const f of sFiles.files) fd.append("files", f);
  const b = $("#analyzeStyle");
  b.disabled = true; b.textContent = "Starting…";
  try {
    const r = await api("/api/styles", { method: "POST", body: fd });
    $("#styleName").value = ""; $("#styleUrls").value = ""; sFiles.value = ""; setStyleFiles();
    styleCur = r.id; await refreshStyles(); openStyle(r.id);
  } catch (e) { alert(e.message); }
  b.disabled = false; b.textContent = "Break it down";
};

async function openStyle(id) {
  styleCur = id;
  document.querySelectorAll(".style-item").forEach((el) => el.classList.toggle("active", el.dataset.id === id));
  clearTimeout(styleTimer);
  const s = await api(`/api/styles/${id}`);
  renderStyle(s);
  if (s.status === "running" || (s.videos || []).some((v) => v.guide_busy)) styleTimer = setTimeout(() => { openStyle(id); refreshStyles(); }, 2000);
}

function renderStyle(s) {
  const v = $("#styleView");
  v.hidden = false;
  const p = s.profile, st = s.settings;
  const running = s.status === "running";
  const rows = s.videos.map((x) => `
    <tr>
      <td>${x.n}</td>
      <td><div>${esc(x.title || x.file || x.url || "")}</div><div class="hint">${esc(x.uploader || "")}${x.platform ? " · " + esc(x.platform) : ""}</div>
        ${x.status === "error" ? `<div class="err-text">${esc(x.error)}</div>` : ""}
        ${x.hook ? `<div class="hint">Hook: “${esc(x.hook)}”</div>` : ""}</td>
      <td class="num">${nf(x.views)}</td>
      <td class="num">${x.engagement != null ? x.engagement + "%" : "–"}</td>
      <td class="num">${x.duration ?? "–"}s</td>
      <td class="num">${x.words_per_sec ?? "–"}</td>
      <td class="num">${x.cuts_per_min ?? "–"}</td>
      <td><div class="frames">${(x.frames || []).slice(0, 3).map((f) => `<img src="/ws/styles/${s.id}/v${String(x.n).padStart(2, "0")}/${f}">`).join("")}</div>
        ${x.status !== "done" && x.status !== "error" ? `<span class="hint">${esc(x.status)}</span>` : ""}</td>
    </tr>`).join("");

  v.innerHTML = `
    <div class="sv-head">
      <div><h2>${esc(s.name)}</h2>
        <div class="meta">${s.videos.length} reference videos · ${running ? esc(s.stage) : s.status === "error" ? "error" : s.engine === "claude" ? "AI profile" : "stats-only profile (add an API key for the full breakdown)"}</div></div>
      <div class="actions">
        ${p ? `<button class="primary" id="useStyle">Clip with this style</button><button class="ghost" id="defStyle">Make default</button>` : ""}
        ${s.status === "error" ? `<button class="ghost" id="retryStyle">Retry</button>` : ""}
        <button class="ghost" id="delStyle">Delete</button>
      </div>
    </div>
    ${running ? `<div class="progress"><div id="sbar" style="width:${Math.round((s.progress || 0) * 100)}%"></div><span>${esc(s.stage)}</span></div>` : ""}
    ${s.status === "error" ? `<p class="err-text">${esc(s.error)}</p>` : ""}
    ${running ? "" : guideSection(s)}
    ${p ? `
    <div class="card"><h4 style="margin:0 0 6px;color:var(--muted);font-size:13px">Summary</h4>${esc(p.summary)}</div>
    <details class="card auto-copy"><summary><b>Auto-apply to my clips</b> <span class="hint">settings Clipper uses when you clip with this style (colour grade, transitions, captions…)</span></summary>
    ${recipeCard(p, st)}
    ${blueprintCard(s)}
    </details>
    <div class="cards">
      <div class="card"><h4>Clip settings it applies</h4><div class="chips">
        <span class="chip y">${st.min_seconds}–${st.max_seconds}s</span>
        <span class="chip">framing: ${esc(st.layout)}</span>
        <span class="chip">captions: ${st.caption_style === "none" ? "none" : esc(st.caption_color) + ", " + esc(st.caption_position)}</span>
        <span class="chip">${st.words_per_caption} words / caption</span>
        <span class="chip">${st.caption_uppercase ? "UPPERCASE" : "Sentence case"}</span>
        <span class="chip">hook title: ${st.show_title ? "on" : "off"}</span></div>
        <p class="hint" style="margin-top:8px">${esc(p.pacing)}</p></div>
      <div class="card"><h4>Moments to look for</h4>${li(p.moment_types)}</div>
      <div class="card"><h4>Hook patterns</h4>${li(p.hook_patterns)}</div>
      <div class="card"><h4>Hook title examples</h4>${li(p.title_examples)}</div>
      <div class="card"><h4>Visuals</h4><p>${esc(p.visual_notes) || "–"}</p><h4>Audio</h4><p>${esc(p.audio_notes) || "–"}</p></div>
      <div class="card"><h4>Do</h4>${li(p.do)}<h4 style="margin-top:10px">Don't</h4>${li(p.dont)}</div>
      <div class="card"><h4>Post caption</h4><p>${esc(p.post_caption_template) || "–"}</p>
        <div class="chips">${(p.hashtags || []).map((h) => `<span class="chip">${esc(h.startsWith("#") ? h : "#" + h)}</span>`).join("")}</div></div>
    </div>` : ""}
    <h3 class="sec">Reference videos</h3>
    <div style="overflow-x:auto"><table class="vids"><thead><tr><th>#</th><th>Video</th><th>Views</th><th>Likes/views</th><th>Length</th><th>Words/s</th><th>Cuts/min</th><th>Frames</th></tr></thead>
    <tbody>${rows}</tbody></table></div>
    <details class="log" style="margin-top:12px"><summary>Activity log</summary><pre>${esc((s.log || []).join("\n"))}</pre></details>`;

  if (!running) wireGuide(s);
  const on = (id, fn) => { const el = document.getElementById(id); if (el) el.onclick = fn; };
  on("useStyle", async () => {
    showTab("engine");
    await loadStyleOptions(); $("#styleSel").value = s.id; $("#url").focus();
  });
  on("defStyle", async () => { await api(`/api/styles/${s.id}/default`, { method: "POST" }); alert("Saved as your default clip settings."); });
  on("retryStyle", async () => { await api(`/api/styles/${s.id}/retry`, { method: "POST" }); openStyle(s.id); });
  on("remeasure", async () => { await api(`/api/styles/${s.id}/remeasure`, { method: "POST" }); openStyle(s.id); });
  on("saveRecipe", async () => {
    const body = {};
    v.querySelectorAll("[data-rk]").forEach((el) => {
      const k = el.dataset.rk;
      body[k] = el.type === "checkbox" ? el.checked : (el.type === "number" || el.type === "range") ? Number(el.value) : el.value;
    });
    await api(`/api/styles/${s.id}/settings`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const b = $("#saveRecipe"); b.textContent = "✓ Saved"; setTimeout(() => (b.textContent = "Save recipe"), 1400);
  });
  on("delStyle", async () => {
    if (!confirm("Delete this style and its downloaded reference videos?")) return;
    await api(`/api/styles/${s.id}`, { method: "DELETE" });
    styleCur = null; v.hidden = true; refreshStyles();
  });
}

const RECIPE_OPTS = {
  caption_style: [["pop", "Pop"], ["bold", "Bold (Hormozi)"], ["beast", "Beast"], ["karaoke", "Karaoke"], ["boxed", "Boxed"], ["minimal", "Minimal"], ["clean", "Clean"], ["none", "None"]],
  title_style: [["box", "White box"], ["tag", "Yellow tag"], ["outline", "Outlined"], ["none", "None"]],
  zoom: [["off", "Off"], ["subtle", "Subtle"], ["punchy", "Punchy"], ["crazy", "Crazy"]],
  jumpcut: [["off", "Off"], ["natural", "Natural"], ["tight", "Tight"]],
  sfx_density: [["light", "Light"], ["normal", "Normal"], ["heavy", "Heavy"], ["brainrot", "Brainrot"]],
  music_mood: [["auto", "Auto"], ...["hype", "chill", "sad", "suspense", "funny", "motivational", "phonk", "epic"].map((m) => [m, m])],
  transition: [["off", "Off"], ["cut", "Plain cuts"], ["flash", "White flash"], ["whip", "Whip pan"], ["blur", "Blur"], ["glitch", "Glitch"], ["fade", "Dip to black"]],
};

const T_ICON = { cut: "✂", flash: "⚪", whip: "💨", blur: "🌫", glitch: "📺", fade: "⚫" };
function blueprintCard(s) {
  const vids = (s.videos || []).filter((v) => v.status === "done" && (v.transitions || v.look));
  if (!vids.length) return `<div class="card"><h4>Blueprint</h4><p class="hint">Press <b>Measure the editing</b> above to read the transitions and colour grade of these videos.</p></div>`;
  const v = vids.slice().sort((a, b) => (b.views || 0) - (a.views || 0))[0];
  const lk = v.look, cc = v.capcut || {};
  const rgb = lk ? `rgb(${lk.mean.map(Math.round).join(",")})` : "#333";
  const tl = (v.transitions || []).map((e) => `<div class="bp-ev"><b>${e.t.toFixed(1)}s</b> ${T_ICON[e.type] || ""} ${esc(e.type)}${e.sfx ? ` <span class="chip">🔊 ${esc(e.sfx)}</span>` : ""}</div>`).join("") || `<p class="hint">No transitions found.</p>`;
  const zooms = (v.zoom_times || []).length ? `<p class="hint">Zoom punch-ins at ${v.zoom_times.map((t) => t + "s").join(", ")}</p>` : "";
  const cap = Object.keys(cc).length ? `<div class="recipe">${Object.entries(cc).map(([k, n]) => `<div><b>${k}</b><span>${n > 0 ? "+" : ""}${n}</span></div>`).join("")}</div>
      <p class="hint">Rough CapCut <i>Adjust</i> values to get this look by hand. Clipper matches the grade automatically when it renders.</p>` : "";
  return `<div class="card bp-card"><h4>Blueprint <span class="hint">how “${esc((v.title || v.file || "video " + v.n).slice(0, 60))}” is edited${v.aspect ? " · " + esc(v.aspect) : ""}</span></h4>
    <div class="bp-grid">
      <div><h4>Colour grade</h4><div class="bp-look"><span class="swatch" style="background:${rgb}"></span>${esc(v.look_text || "–")}</div>${cap}</div>
      <div><h4>Transitions (${(v.transitions || []).length}${v.transitions_per_min ? ", " + v.transitions_per_min + "/min" : ""})</h4><div class="bp-tl">${tl}</div>${zooms}</div>
    </div></div>`;
}
function recipeCard(p, st) {
  const sel = (k, label) => `<label>${label}<select data-rk="${k}">${RECIPE_OPTS[k].map(([v, t]) =>
    `<option value="${v}" ${String(st[k] ?? "") === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>`;
  const chk = (k, label, dflt = false) => `<label class="check"><input type="checkbox" data-rk="${k}" ${(st[k] ?? dflt) ? "checked" : ""}> ${label}</label>`;
  const m = p.edit?.measured || {};
  const meas = Object.keys(m).length ? `<div class="recipe">${[
    ["Zoom punches / min", m.zooms_per_min], ["Cuts / min", m.cuts_per_min], ["Sound hits / min", m.sfx_per_min],
    ["Flashes / min", m.flashes_per_min], ["Shakes / min", m.shakes_per_min], ["Pause between lines", m.median_pause != null ? m.median_pause + " s" : "–"],
    ["Music bed (guess)", m.music_in]].map(([k, val]) => `<div><b>${k}</b><span>${val ?? "–"}</span></div>`).join("")}</div>` : "";
  return `<div class="card recipe-card">
    <div class="sv-head" style="margin:0"><h4 style="margin:0">Edit recipe <span class="hint">what Clipper copies when you clip with this format – change anything that's off</span></h4>
      <div class="actions"><button class="ghost" id="remeasure" title="Measure transitions, colour grade, zooms, sound effects and music in the reference videos again">${st.grade ? "Re-measure" : "Measure the editing"}</button>
        <button class="primary" id="saveRecipe">Save recipe</button></div></div>
    ${meas}
    <div class="row recipe-row">${sel("caption_style", "Captions")}${sel("title_style", "Hook title")}${sel("zoom", "Zoom punch-ins")}${sel("jumpcut", "Jump cuts")}</div>
    <div class="row recipe-row">${sel("sfx_density", "Sound effects")}${sel("music_mood", "Music mood")}
      <label>Title seconds<input type="number" data-rk="title_seconds" min="1" max="90" step="0.5" value="${st.title_seconds ?? 4}"></label></div>
    <div class="row recipe-row">${sel("transition", "Transitions")}
      <label>Transitions / min<input type="number" data-rk="transition_rate" min="0" max="60" step="1" value="${st.transition_rate ?? 0}"></label>
      <label>Colour grade match<input type="range" data-rk="grade_strength" min="0" max="1" step="0.05" value="${st.grade_strength ?? 0.7}" ${st.grade ? "" : "disabled title='Measure the editing first'"}></label>
      ${chk("transition_sfx", "Sound on transitions", true)}</div>
    <div class="row recipe-row">${chk("music", "Background music", true)}${chk("flash", "Flashes")}${chk("progress_bar", "Progress bar")}${chk("sfx", "Sound effects on", true)}</div>
    ${p.edit?.notes ? `<p class="hint">${esc(p.edit.notes)}</p>` : ""}
  </div>`;
}

loadStyleOptions();
