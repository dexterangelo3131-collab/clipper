// Style Lab: edit timeline guide. The reference video plays on the left; under it every lane of the edit
// (shots/transitions, on-screen text, sound effects, music level + beat, speech, zooms) and the step-by-step
// beats. Clicking anything seeks the video; while it plays, the playhead and the current beat follow along.
let gvSel = {};          // style id -> selected reference video number
let gvLanes = null;      // lanes of the video on screen

const G_ICON = { cut: "✂", flash: "⚪", whip: "💨", blur: "🌫", glitch: "📺", fade: "⚫" };
const fmtT = (t) => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}`;

function guideSection(s) {
  const vids = (s.videos || []).filter((v) => v.status === "done");
  if (!vids.length) return "";
  const best = vids.slice().sort((a, b) => (b.views || 0) - (a.views || 0))[0];
  const n = gvSel[s.id] && vids.some((v) => v.n === gvSel[s.id]) ? gvSel[s.id] : best.n;
  gvSel[s.id] = n;
  const v = vids.find((x) => x.n === n);
  const g = v.guide;
  const dir = `/ws/styles/${s.id}/v${String(n).padStart(2, "0")}`;
  const pick = vids.length > 1 ? `<select id="gvPick">${vids.map((x) => `<option value="${x.n}" ${x.n === n ? "selected" : ""}>${x.n}. ${esc((x.title || x.file || "video").slice(0, 50))}</option>`).join("")}</select>` : "";
  const busy = v.guide_busy ? `<span class="hint">✍ writing the guide…</span>` : "";
  const beats = (g?.beats || []).map((b, i) => `
    <div class="gb" data-i="${i}" data-t="${b.start}">
      <button class="gb-time" data-seek="${b.start}">${fmtT(b.start)}–${fmtT(b.end)}</button>
      <div class="gb-body">
        <div class="gb-title">${esc(b.title)}${b.transition_in ? ` <span class="chip">${esc(b.transition_in)}</span>` : ""}</div>
        ${b.visual ? `<div class="gb-line">🎬 ${esc(b.visual)}</div>` : ""}
        ${b.on_screen_text ? `<div class="gb-line">🔤 ${esc(b.on_screen_text)}</div>` : ""}
        ${(b.effects || []).length ? `<div class="gb-line">✨ ${b.effects.map(esc).join(" · ")}</div>` : ""}
        ${(b.sounds || []).length ? `<div class="gb-line">🔊 ${b.sounds.map(esc).join(" · ")}</div>` : ""}
        ${b.how_to ? `<div class="gb-how">👉 ${esc(b.how_to)}</div>` : ""}
      </div>
    </div>`).join("");
  return `
  <div class="card tg" id="tg">
    <div class="tg-head">
      <h3>Edit timeline <span class="hint">play the reference and follow every cut, sound and caption</span></h3>
      <div class="actions">${pick}${busy}
        <button class="ghost" id="gvRewrite" title="Ask Claude to write the step-by-step guide again">${g ? "Rewrite guide" : "Write guide"}</button>
        <button class="ghost" id="gvCopy" ${g ? "" : "disabled"}>Copy guide</button></div>
    </div>
    <div class="tg-main">
      <video id="tgVid" src="${dir}/source.mp4" controls playsinline preload="metadata"></video>
      <div class="tg-right">
        ${g?.overview ? `<p class="tg-over">${esc(g.overview)}</p>` : ""}
        <div class="tg-lanes" id="tgLanes"><p class="hint">Loading the timeline…</p></div>
        <div class="tg-strip" id="tgStrip"></div>
      </div>
    </div>
    ${g ? `
    <div class="tg-cards">
      <div class="card"><h4>🎵 Music</h4><p>${esc(g.music?.description || "–")}</p><p class="hint" id="tgBeatInfo"></p>
        ${g.music?.how_to ? `<p>👉 ${esc(g.music.how_to)}</p>` : ""}</div>
      <div class="card"><h4>🔤 Text style</h4><p>${esc(g.text_style || "–")}</p></div>
      <div class="card"><h4>✅ Do this with your clip</h4>${li(g.checklist)}</div>
    </div>
    <h4 class="sec" style="margin-top:14px">Step by step</h4>
    <div class="tg-beats" id="tgBeats">${beats}</div>` : `<p class="hint">${v.guide_busy ? "Claude is writing the step-by-step guide…" : "No written guide yet – press Write guide."}</p>`}
  </div>`;
}

function laneRow(label, inner, cls = "") {
  return `<div class="ln ${cls}"><div class="ln-lab">${label}</div><div class="ln-track">${inner}</div></div>`;
}

function drawLanes(L, g) {
  const D = L.duration || 1, pct = (t) => `${Math.min(100, Math.max(0, (t / D) * 100)).toFixed(2)}%`;
  const mk = (t, html, title, cls = "") => `<button class="mk ${cls}" style="left:${pct(t)}" data-seek="${t}" title="${esc(title)}">${html}</button>`;
  const shots = (L.shots || []).map((s) => mk(s.t, G_ICON[s.type] || "✂", `${s.t}s ${s.type}${s.sfx ? " + " + s.sfx : ""}`, "mk-" + s.type)).join("");
  const texts = (g?.beats || []).filter((b) => b.on_screen_text).map((b) =>
    `<button class="span" style="left:${pct(b.start)};width:calc(${pct(b.end)} - ${pct(b.start)})" data-seek="${b.start}" title="${esc(b.on_screen_text)}">${esc(b.on_screen_text.replace(/\(.*?\)/g, "").slice(0, 40))}</button>`).join("");
  const sfx = (L.sfx || []).map((h) => mk(h.t, "🔊", `${h.t}s ${h.match ? h.match + " (your library, " + Math.round(h.similarity * 100) + "% match)" : h.kind}`, h.match ? "mk-match" : "")).join("");
  const lv = L.music?.level || [], step = L.music?.step || 0.5;
  const bars = lv.map((x, i) => `<i style="left:${pct(i * step)};width:${((step / D) * 100).toFixed(2)}%;height:${Math.round(x * 100)}%"></i>`).join("");
  const beats = (L.music?.beat?.beats || []).map((t) => `<b class="beat" style="left:${pct(t)}"></b>`).join("");
  const mev = (L.music?.events || []).map((e) => mk(e.t, e.what.includes("kicks") ? "▲" : "▼", `${e.t}s ${e.what}`, "mk-mus")).join("");
  const words = (L.speech || []).map((w) => `<span class="wd" style="left:${pct(w.t)}" data-seek="${w.t}" title="${w.t}s">${esc(w.w)}</span>`).join("");
  const zooms = (L.zooms || []).map((t) => mk(t, "🔍", `${t}s zoom punch-in`)).join("");
  const ticks = Array.from({ length: Math.floor(D) + 1 }, (_, i) => i).filter((i) => D < 30 || i % 5 === 0)
    .map((i) => `<span class="tick" style="left:${pct(i)}">${i}s</span>`).join("");
  $("#tgLanes").innerHTML = `
    ${laneRow("", ticks, "ln-ruler")}
    ${laneRow("Shots", shots || `<span class="hint">no transitions found</span>`)}
    ${laneRow("Text", texts || `<span class="hint">–</span>`)}
    ${laneRow("Sounds", sfx || `<span class="hint">no sound effects found</span>`)}
    ${laneRow("Music", `<div class="mus">${bars}</div>${beats}${mev}`, "ln-mus")}
    ${laneRow("Speech", words || `<span class="hint">no speech</span>`, "ln-speech")}
    ${laneRow("Zoom", zooms || `<span class="hint">–</span>`)}
    <div class="playhead" id="tgHead"></div>`;
  $("#tgStrip").innerHTML = (L.frames || []).map((f) => `<img src="${f.dir}/${f.file}" data-seek="${f.t}" title="${f.t}s">`).join("");
  const b = L.music?.beat;
  const bi = $("#tgBeatInfo");
  if (bi) bi.textContent = b ? `Beat ≈ ${b.bpm} BPM · transitions on the beat: ${b.cuts_on_beat}` : "No steady beat found.";
}

function wireGuide(s) {
  const tg = $("#tg");
  if (!tg) return;
  const n = gvSel[s.id], v = s.videos.find((x) => x.n === n), g = v?.guide;
  const dir = `/ws/styles/${s.id}/v${String(n).padStart(2, "0")}`;
  const vid = $("#tgVid");
  const seek = (t) => { vid.currentTime = Math.max(0, Number(t) - 0.15); vid.play().catch(() => {}); };
  tg.addEventListener("click", (e) => { const el = e.target.closest("[data-seek]"); if (el) seek(el.dataset.seek); });
  $("#gvPick")?.addEventListener("change", (e) => { gvSel[s.id] = Number(e.target.value); renderStyle(s); });
  $("#gvRewrite").onclick = async () => { await api(`/api/styles/${s.id}/guide/${n}`, { method: "POST" }); openStyle(s.id); };
  $("#gvCopy").onclick = () => {
    const lines = [g.overview, "", "MUSIC: " + (g.music?.description || ""), g.music?.how_to || "", "", "TEXT: " + (g.text_style || ""), "",
      ...(g.beats || []).map((b) => `${fmtT(b.start)}–${fmtT(b.end)} ${b.title}${b.transition_in ? " [" + b.transition_in + "]" : ""}\n` +
        [b.visual && "  Visual: " + b.visual, b.on_screen_text && "  Text: " + b.on_screen_text, (b.effects || []).length && "  Effects: " + b.effects.join(", "),
         (b.sounds || []).length && "  Sounds: " + b.sounds.join(", "), b.how_to && "  How: " + b.how_to].filter(Boolean).join("\n")),
      "", "CHECKLIST:", ...(g.checklist || []).map((c) => "- " + c)];
    navigator.clipboard.writeText(lines.join("\n"));
    const b = $("#gvCopy"); b.textContent = "✓ Copied"; setTimeout(() => (b.textContent = "Copy guide"), 1400);
  };
  fetch(`${dir}/lanes.json?${Date.now()}`).then((r) => (r.ok ? r.json() : null)).then((L) => {
    if (!L) { $("#tgLanes").innerHTML = `<p class="hint">No timeline for this video yet – press <b>Re-measure</b> below.</p>`; return; }
    L.frames = (L.frames || []).map((f) => ({ ...f, dir }));
    gvLanes = L;
    drawLanes(L, g);
  });
  const beatEls = [...document.querySelectorAll("#tgBeats .gb")];
  let lastI = -1;
  vid.ontimeupdate = () => {
    const t = vid.currentTime, L = gvLanes;
    const head = $("#tgHead");
    if (head && L) head.style.left = `calc(var(--lab-w) + (100% - var(--lab-w)) * ${Math.min(1, t / (L.duration || 1))})`;
    const i = (g?.beats || []).findIndex((b) => t >= b.start && t < b.end);
    if (i !== lastI) {
      beatEls.forEach((el, k) => el.classList.toggle("now", k === i));
      if (i >= 0 && !vid.paused) beatEls[i]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
      lastI = i;
    }
  };
}
