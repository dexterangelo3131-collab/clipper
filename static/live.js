// Live Clipper tab (Phase 5)
let liveCur = null, liveTimer = null, liveMarksKey = "";
const hms = (t) => { t = Math.max(0, Math.round(t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t / 60) % 60, s = t % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0"); };
const LIVE_ACTIVE = ["starting", "recording", "offline", "retrying"];
const STATUS_TXT = { starting: "starting…", recording: "● recording", offline: "offline – waiting for the stream",
  retrying: "reconnecting…", stopped: "stopped", error: "error" };

async function loadLive() {
  const list = await api("/api/live");
  $("#liveList").innerHTML = list.length ? list.map((x) => `
    <div class="job-item live-item ${x.id === liveCur ? "active" : ""}" data-id="${x.id}">
      <div class="t">${esc(x.channel)} <span class="live-st ${LIVE_ACTIVE.includes(x.status) ? "on" : ""}">${esc(STATUS_TXT[x.status] || x.status)}</span></div>
      <div class="s">${new Date(x.started * 1000).toLocaleString()} · ${hms(x.recorded)} recorded · ${x.marks} marks</div>
    </div>`).join("") : `<p class="hint">No sessions yet.</p>`;
  document.querySelectorAll(".live-item").forEach((el) => (el.onclick = () => openLive(el.dataset.id)));
  if (!liveCur && list.length && LIVE_ACTIVE.includes(list[0].status)) openLive(list[0].id);
}
window.loadLive = loadLive;

async function openLive(id) {
  liveCur = id; liveMarksKey = "";
  $("#liveView").hidden = false;
  document.querySelectorAll(".live-item").forEach((el) => el.classList.toggle("active", el.dataset.id === id));
  await refreshLive();
}

async function refreshLive() {
  clearTimeout(liveTimer);
  if (!liveCur || $("#live").hidden) return;
  let st;
  try { st = await api(`/api/live/${liveCur}`); } catch { liveCur = null; $("#liveView").hidden = true; return; }
  const active = LIVE_ACTIVE.includes(st.status);
  $("#liveTitle").textContent = st.channel + (st.title ? " – " + st.title : "");
  const det = [st.chat ? `chat (${st.chat_total || 0} msgs)` : "", st.audio ? "loudness" : ""].filter(Boolean).join(" + ") || "manual only";
  $("#liveMeta").innerHTML = `<b class="live-st ${active ? "on" : ""}">${esc(STATUS_TXT[st.status] || st.status)}</b> · ` +
    `${hms(st.recorded)} recorded · buffer ${hms(Math.max(0, (st.covered || 0) - (st.buffer_from || 0)))} of ${st.buffer_minutes} min · ` +
    `detecting: ${det} · sensitivity ${st.sensitivity}` + (st.error ? ` · <span class="err">${esc(st.error)}</span>` : "");
  $("#liveClip").disabled = !["recording", "starting", "retrying"].includes(st.status);
  $("#liveStop").hidden = !active; $("#liveDelete").hidden = active;
  $("#liveViewMode").value = st.mode; $("#liveViewMode").disabled = !active;
  $("#liveLog").textContent = (st.log || []).join("\n");
  drawChart(st);
  renderMarks(st);
  liveTimer = setTimeout(refreshLive, active || (st.marks || []).some((m) => ["waiting", "clipping"].includes(m.status)) ? 2500 : 15000);
}

function drawChart(st) {
  const c = $("#liveChart"), rate = st.chat_rate || [];
  c.hidden = !st.chat;
  if (!st.chat) return;
  c.width = c.clientWidth * devicePixelRatio; c.height = 70 * devicePixelRatio;
  const g = c.getContext("2d"), W = c.width, H = c.height, max = Math.max(5, ...rate.map((r) => r[1]));
  g.clearRect(0, 0, W, H);
  const bw = W / 120;
  const css = getComputedStyle(document.documentElement);
  g.fillStyle = css.getPropertyValue("--muted");
  rate.forEach((r, i) => { const h = (r[1] / max) * (H - 14); g.fillRect(i * bw + 1, H - h, bw - 2, h); });
  const t0 = rate.length ? rate[0][0] : 0, t1 = rate.length ? rate[rate.length - 1][0] : 0;
  g.fillStyle = css.getPropertyValue("--accent");
  (st.marks || []).forEach((m) => { if (m.t >= t0 && m.t <= t1 && t1 > t0) { const x = ((m.t - t0) / (t1 - t0)) * (rate.length - 1) * bw; g.fillRect(x, 0, 3 * devicePixelRatio, H); } });
  g.fillStyle = css.getPropertyValue("--muted"); g.font = `${11 * devicePixelRatio}px sans-serif`;
  g.fillText(`chat messages per 5 s (last 10 min) · peak ${max}`, 6, 12 * devicePixelRatio);
}

const MARK_TXT = { waiting: "recording…", ready: "ready", clipping: "making clip…", done: "clip ready", failed: "failed", ignored: "ignored" };

function renderMarks(st) {
  const marks = (st.marks || []).filter((m) => m.status !== "ignored").slice().reverse();
  $("#liveCount").textContent = marks.length ? `(${marks.length})` : "";
  const key = JSON.stringify(marks.map((m) => [m.id, m.status, m.kind, m.job_stage, m.clip_file]));
  if (key === liveMarksKey) return;
  liveMarksKey = key;
  $("#liveMarks").innerHTML = marks.length ? marks.map((m) => `
    <div class="card moment live-mark" data-id="${m.id}">
      ${m.file ? `<video src="/ws/live/${st.id}/${m.file}" poster="/ws/live/${st.id}/mark_${m.id}.jpg" controls preload="none"></video>`
               : `<div class="ph">${m.status === "waiting" ? "Recording this moment…" : esc(m.error || "")}</div>`}
      <div class="m-head"><b>#${m.id} · ${hms(m.t)}</b> <span class="badge kind-${m.kind.split("+")[0]}">${esc(m.kind)}</span>
        <span class="badge">${esc(MARK_TXT[m.status] || m.status)}${m.status === "clipping" && m.job_stage ? " · " + esc(m.job_stage) : ""}</span></div>
      <div class="reason">${esc(m.label)} · ${Math.round(m.end - m.start)} s</div>
      <div class="m-actions">
        ${m.status === "ready" ? `<button class="primary mk">Make clip</button><button class="ghost ig">Ignore</button>` : ""}
        ${m.job ? `<button class="ghost oj">Open in Clip Engine</button>` : ""}
        ${m.status === "failed" && m.error ? `<span class="err">${esc(m.error)}</span>` : ""}
      </div>
    </div>`).join("") : `<p class="hint">No marks yet. They appear when chat spikes, the stream gets loud, or you press “Clip that” (or C).</p>`;
  document.querySelectorAll(".live-mark").forEach((el) => {
    const id = +el.dataset.id, m = marks.find((x) => x.id === id);
    el.querySelector(".mk")?.addEventListener("click", async (e) => {
      e.target.disabled = true;
      try { await post(`/api/live/${st.id}/marks/${id}/clip`); } catch (err) { alert(err.message); }
      refreshLive();
    });
    el.querySelector(".ig")?.addEventListener("click", async () => { await post(`/api/live/${st.id}/marks/${id}/ignore`); refreshLive(); });
    el.querySelector(".oj")?.addEventListener("click", () => { showTab("engine"); openJob(m.job); });
  });
}

$("#liveStart").onclick = async () => {
  const url = $("#liveUrl").value.trim();
  if (!url) return $("#liveUrl").focus();
  $("#liveStart").disabled = true;
  try {
    const r = await post("/api/live", { url, mode: $("#liveMode").value, sensitivity: $("#liveSens").value,
      buffer_minutes: +$("#liveBuf").value, quality: $("#liveQ").value, chat: $("#liveChat").checked,
      audio: $("#liveAudio").checked });
    $("#liveUrl").value = "";
    await loadLive(); await openLive(r.id);
  } catch (e) { alert(e.message); }
  $("#liveStart").disabled = false;
};
// loudness detection defaults: on for Kick/YouTube (no chat reader), off for Twitch (chat is the better signal)
$("#liveUrl").addEventListener("input", () => { $("#liveAudio").checked = !/twitch\.tv/i.test($("#liveUrl").value); });

async function clipThat() {
  if (!liveCur || $("#liveClip").disabled) return;
  const b = $("#liveClip"); b.textContent = "✂ Marked!";
  try { await post(`/api/live/${liveCur}/mark`, { seconds: 30 }); } catch (e) { alert(e.message); }
  setTimeout(() => (b.textContent = "✂ Clip that (last 30 s)"), 1200);
  liveMarksKey = ""; refreshLive();
}
$("#liveClip").onclick = clipThat;
document.addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() === "c" && !$("#live").hidden && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)
      && !e.ctrlKey && !e.metaKey && !e.altKey) clipThat();
});
$("#liveStop").onclick = async () => { await post(`/api/live/${liveCur}/stop`); setTimeout(() => { loadLive(); refreshLive(); }, 1500); };
$("#liveDelete").onclick = async () => {
  if (!confirm("Delete this session and its recorded moments? Clips already made stay in the Clip Engine.")) return;
  await api(`/api/live/${liveCur}`, { method: "DELETE" });
  liveCur = null; $("#liveView").hidden = true; loadLive();
};
$("#liveViewMode").onchange = async (e) => { await post(`/api/live/${liveCur}/settings`, { mode: e.target.value }); refreshLive(); };
setInterval(() => { if (!$("#live").hidden) loadLive(); }, 10000);
