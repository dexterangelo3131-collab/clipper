// AI Helpers tab: hooks, post writer, Edit Doctor, Moment Hunter, Campaign Matcher, Trend Scout, Clip Coach.
let hpJobs = [], hpJobData = null, hpCoach = [];
const hpPost = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const hpCard = (h) => document.querySelector(`.helper[data-h="${h}"]`);
const hpOut = (h) => hpCard(h).querySelector(".out");
const hpList = (xs) => (xs || []).map((x) => `<li>${esc(x)}</li>`).join("");
const hpOffline = (r) => (r.offline ? `<p class="hint off">Offline version: add your Anthropic key in Settings for the real thing.</p>` : "");

async function hpLoad(jobId, clipId) {
  const st = await api("/api/status");
  $("#hpNoKey").hidden = st.ai;
  hpJobs = (await api("/api/jobs")).filter((j) => j.clips > 0 || j.status === "ready");
  const want = jobId || $("#hpJob").value || (typeof current !== "undefined" && current) || hpJobs[0]?.id;
  $("#hpJob").innerHTML = hpJobs.map((j) => `<option value="${j.id}">${esc(j.title)}</option>`).join("") || `<option value="">No videos yet</option>`;
  if (want && hpJobs.some((j) => j.id === want)) $("#hpJob").value = want;
  await hpLoadJob(clipId);
}
let hpWant = null;  // {job, clip} when opened from a clip card
window.loadHelpers = () => { const w = hpWant; hpWant = null; return hpLoad(w?.job, w?.clip); };
window.openHelpers = (jobId, clipId) => { hpWant = { job: jobId, clip: clipId }; showTab("helpers"); };

async function hpLoadJob(clipId) {
  const id = $("#hpJob").value;
  hpJobData = id ? await api(`/api/jobs/${id}`) : null;
  const ms = hpJobData?.moments || [];
  const prev = clipId || Number($("#hpClip").value);
  $("#hpClip").innerHTML = ms.map((m) => `<option value="${m.id}">#${m.id} · ${esc(m.title)}${m.file ? " ●" : ""}</option>`).join("") || `<option value="">No clips</option>`;
  if (prev && ms.some((m) => m.id === prev)) $("#hpClip").value = prev;
  $("#hpPickHint").textContent = ms.length ? "● = rendered (the Edit Doctor needs a rendered clip)" : "";
}
$("#hpJob").onchange = () => hpLoadJob();
$("#hpKeyBtn").onclick = () => $("#openSettings").click();

async function hpRun(h, fn) {
  const card = hpCard(h), btn = card.querySelector(".run"), out = hpOut(h), label = btn.textContent;
  btn.disabled = true; btn.textContent = "Thinking…"; out.innerHTML = `<p class="hint">Working on it…</p>`;
  try { await fn(out); } catch (e) { out.innerHTML = `<p class="err-text">${esc(e.message)}</p>`; }
  btn.disabled = false; btn.textContent = label;
}
const hpSel = () => {
  const job = $("#hpJob").value, clip = Number($("#hpClip").value);
  if (!job) throw new Error("Pick a video first (make one in the Clip Engine).");
  return { job, clip };
};
const hpNeedClip = () => { const s = hpSel(); if (!s.clip) throw new Error("This video has no clips yet."); return s; };
const hpCopyBtn = (text) => `<button class="ghost tiny copy" data-copy="${esc(text)}">Copy</button>`;
document.addEventListener("click", (e) => {
  const b = e.target.closest("button.copy");
  if (!b) return;
  navigator.clipboard.writeText(b.dataset.copy);
  const t = b.textContent; b.textContent = "✓"; setTimeout(() => (b.textContent = t), 900);
});
async function hpUseTitle(job, clip, title) {
  await hpPost(`/api/jobs/${job}/moments`, { id: clip, title });
  await hpLoadJob(clip);
  if (typeof current !== "undefined" && current === job) loadJob();
}

// ---- Hook Writer ----
hpCard("hooks").querySelector(".run").onclick = () => hpRun("hooks", async (out) => {
  const s = hpNeedClip();
  const r = await hpPost("/api/helpers/hooks", { ...s, niche: hpCard("hooks").querySelector(".hp-niche").value });
  out.innerHTML = hpOffline(r) + `<p class="hint">Tap a hook to use it, or tick 2–4 and render A/B versions to test on different accounts.</p>
    <ol class="hooks">${r.hooks.map((x, i) => `
    <li><div class="hook-row"><input type="checkbox" class="ab" data-i="${i}"><button class="hook" data-i="${i}">${esc(x.text)}</button></div>
      <span class="hint">${esc(x.type)} · ${esc(x.why)}</span></li>`).join("")}</ol>
    <button class="primary" id="abGo" disabled>Render A/B versions</button>`;
  out.querySelectorAll(".hook").forEach((b) => (b.onclick = async () => {
    await hpUseTitle(s.job, s.clip, r.hooks[+b.dataset.i].text);
    out.querySelectorAll(".hook").forEach((x) => x.classList.remove("used")); b.classList.add("used");
  }));
  const picked = () => [...out.querySelectorAll(".ab:checked")].map((c) => r.hooks[+c.dataset.i].text);
  out.querySelectorAll(".ab").forEach((c) => (c.onchange = () => {
    const n = picked().length;
    if (n > 4) { c.checked = false; return; }
    $("#abGo").disabled = n < 2;
    $("#abGo").textContent = n >= 2 ? `Render ${n} A/B versions` : "Render A/B versions";
  }));
  $("#abGo").onclick = async (e) => {
    try {
      await hpPost(`/api/jobs/${s.job}/variants`, { clip: s.clip, titles: picked() });
      e.target.disabled = true; e.target.textContent = "✓ Rendering… (see the clip in Clip Engine)";
    } catch (err) { alert(err.message); }
  };
});

// ---- Rule Checker ----
hpCard("rules").querySelector(".run").onclick = () => hpRun("rules", async (out) => {
  const r = await hpPost("/api/helpers/rules", hpNeedClip());
  const icon = { ok: "✅", warn: "⚠️", fail: "❌", pass: "✅" };
  out.innerHTML = hpOffline(r) + `
    <div class="rule-verdict ${r.verdict}">${icon[r.verdict] || ""} <b>${r.verdict === "pass" ? "Good to post" : r.verdict === "warn" ? "Check these first" : "Will likely be rejected"}</b></div>
    <p>${esc(r.summary)}</p>
    <ul class="rules">${r.checks.map((c) => `<li class="${c.status}"><span>${icon[c.status]}</span><div><b>${esc(c.rule)}</b><div class="hint">${esc(c.note)}</div></div></li>`).join("")}</ul>`;
});

// ---- Post Writer ----
hpCard("post").querySelector(".run").onclick = () => hpRun("post", async (out) => {
  const r = await hpPost("/api/helpers/post", hpNeedClip());
  const block = (name, c) => { const txt = c.caption + "\n\n" + c.hashtags.map((t) => "#" + t).join(" "); return `
    <div class="pw"><b>${name}</b>${hpCopyBtn(txt)}<pre>${esc(txt)}</pre></div>`; };
  out.innerHTML = hpOffline(r) + block("TikTok", r.tiktok) + block("Instagram Reels", r.instagram) +
    `<div class="pw"><b>YouTube titles (A/B)</b><ul>${r.youtube_titles.map((t) => `<li>${esc(t)} ${hpCopyBtn(t)}</li>`).join("")}</ul></div>
     <div class="pw"><b>YouTube description</b>${hpCopyBtn(r.youtube_description)}<pre>${esc(r.youtube_description)}</pre></div>
     <div class="pw"><b>YouTube tags</b>${hpCopyBtn(r.youtube_tags.join(", "))}<pre>${esc(r.youtube_tags.join(", "))}</pre></div>`;
});

// ---- Edit Doctor ----
hpCard("doctor").querySelector(".run").onclick = () => hpRun("doctor", async (out) => {
  const s = hpNeedClip();
  const r = await hpPost("/api/helpers/doctor", s);
  out.innerHTML = `
    <div class="doc-score"><b>${r.score}</b><span>/100</span><p>${esc(r.verdict)}</p></div>
    ${r.good.length ? `<h4>Working</h4><ul class="good">${hpList(r.good)}</ul>` : ""}
    ${r.fix.length ? `<h4>Fix</h4><ul class="fix">${hpList(r.fix)}</ul>` : ""}
    ${r.better_hook ? `<h4>Hook</h4><p>${esc(r.better_hook)} <button class="ghost tiny" id="docHook">Use this hook</button></p>` : ""}
    ${r.changes.length ? `<h4>Suggested settings</h4>${r.changes.map((c, i) => `
      <label class="chg"><input type="checkbox" checked data-i="${i}"> <b>${esc(c.key)}</b>: ${esc(String(c.current))} → <b>${esc(String(c.value))}</b>
      <span class="hint">${esc(c.why)}</span></label>`).join("")}
      <button class="primary" id="docApply">Apply &amp; re-render this clip</button>` : ""}`;
  $("#docHook")?.addEventListener("click", (e) => { hpUseTitle(s.job, s.clip, r.better_hook); e.target.textContent = "✓ Used"; });
  $("#docApply")?.addEventListener("click", async (e) => {
    const patch = {};
    out.querySelectorAll(".chg input:checked").forEach((x) => { const c = r.changes[+x.dataset.i]; patch[c.key] = c.value; });
    e.target.disabled = true;
    try {
      if (Object.keys(patch).length) await hpPost(`/api/jobs/${s.job}/settings`, patch);
      await hpPost(`/api/jobs/${s.job}/render`, { ids: [s.clip] });
      e.target.textContent = "✓ Re-rendering… (see the Clip Engine)";
    } catch (err) { e.target.disabled = false; alert(err.message); }
  });
});

// ---- Moment Hunter ----
hpCard("hunt").querySelector(".run").onclick = () => hpRun("hunt", async (out) => {
  const s = hpSel();
  const q = hpCard("hunt").querySelector(".hp-hunt").value.trim();
  if (!q) throw new Error("Say what kind of moments to look for.");
  const before = (hpJobData?.moments || []).length;
  await hpPost("/api/helpers/hunt", { job: s.job, hunt: q, count: 5 });
  for (let i = 0; i < 300; i++) {
    await new Promise((r) => setTimeout(r, 2000));
    const j = await api(`/api/jobs/${s.job}`);
    out.innerHTML = `<p class="hint">${esc(j.stage)}…</p>`;
    if (!["running", "rendering"].includes(j.status)) {
      const added = (j.moments || []).length - before;
      out.innerHTML = j.status === "error" ? `<p class="err-text">${esc(j.error)}</p>`
        : `<p>Found <b>${added}</b> new clip${added === 1 ? "" : "s"}.</p><button class="ghost" id="huntOpen">Open in Clip Engine</button>`;
      $("#huntOpen")?.addEventListener("click", () => { showTab("engine"); openJob(s.job); });
      await hpLoadJob();
      return;
    }
  }
});

// ---- Campaign Matcher ----
hpCard("campaigns").querySelector(".run").onclick = () => hpRun("campaigns", async (out) => {
  const r = await hpPost("/api/helpers/campaigns", { job: hpSel().job });
  out.innerHTML = hpOffline(r) + (r.matches.length ? `<div class="matches">${r.matches.map((m) => `
    <div class="match"><div><b>${esc(m.name)}</b> <span class="hint">${esc(m.org || "")}${m.cpm ? ` · $${m.cpm}/1K` : ""}</span></div>
      <div class="fit"><i style="width:${m.fit}%"></i></div>
      <p>${esc(m.why)}</p>${m.angle ? `<p class="hint">Clip: ${esc(m.angle)}</p>` : ""}
      ${m.url ? `<a href="${esc(m.url)}" target="_blank" rel="noopener">Open campaign ↗</a>` : ""}</div>`).join("")}</div>`
    : `<p class="hint">No campaign fits this video well.</p>`);
});

// ---- Trend Scout ----
hpCard("trends").querySelector(".run").onclick = () => hpRun("trends", async (out) => {
  const src = hpCard("trends").querySelector(".hp-src").value;
  const items = src === "board" ? null : (typeof inspItems !== "undefined" ? inspItems : []);
  if (src === "search" && !items.length) throw new Error("Search something in the Inspiration tab first (or pick “Saved board”).");
  const r = await hpPost("/api/helpers/trends", { items, niche: hpCard("trends").querySelector(".hp-tniche").value });
  out.innerHTML = hpOffline(r) + `<p>${esc(r.summary)}</p>
    ${r.patterns.map((p) => `<div class="pattern"><b>${esc(p.name)}</b><code>${esc(p.formula)}</code><p class="hint">${esc(p.why)}</p>
      ${p.examples.length ? `<ul>${hpList(p.examples)}</ul>` : ""}</div>`).join("")}
    ${r.hook_templates.length ? `<h4>Hook templates</h4><ul>${r.hook_templates.map((t) => `<li>${esc(t)} ${hpCopyBtn(t)}</li>`).join("")}</ul>` : ""}
    <h4>Best length</h4><p>${esc(r.best_length)}</p>
    ${r.topics.length ? `<h4>Hot topics</h4><div class="chips">${r.topics.map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</div>` : ""}
    ${r.ideas.length ? `<h4>Clip ideas</h4><ol>${hpList(r.ideas)}</ol>` : ""}`;
});

// ---- Clip Coach ----
function hpRenderCoach() {
  $("#coachLog").innerHTML = hpCoach.map((m) => `<div class="msg ${m.role}">${esc(m.content).replace(/\n/g, "<br>")}</div>`).join("")
    || `<p class="hint">Try: “Which niche is easiest for a new clip page?” or “My clips get 300 views, what am I doing wrong?”</p>`;
  $("#coachLog").scrollTop = 1e9;
}
async function hpAsk() {
  const q = $("#coachQ").value.trim();
  if (!q) return;
  hpCoach.push({ role: "user", content: q }); $("#coachQ").value = ""; hpRenderCoach();
  $("#coachGo").disabled = true;
  try {
    const r = await hpPost("/api/helpers/coach", { history: hpCoach });
    hpCoach.push({ role: "assistant", content: r.reply });
  } catch (e) { hpCoach.pop(); alert(e.message); }
  $("#coachGo").disabled = false; hpRenderCoach();
}
$("#coachGo").onclick = hpAsk;
$("#coachQ").onkeydown = (e) => { if (e.key === "Enter") hpAsk(); };
hpRenderCoach();
