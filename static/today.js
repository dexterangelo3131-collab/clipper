// Today tab: daily goal, streak, earnings, Auto-Clipper inbox and watched channels.
let tdTimer = null;
const tdPost = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const tdAgo = (t) => {
  if (!t) return "never";
  const m = Math.round((Date.now() / 1000 - t) / 60);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
};

async function tdLoad() {
  const d = await api("/api/today");
  $("#tdPosted").textContent = d.posted_today;
  $("#tdGoal").textContent = d.goal;
  $("#tdGoalBar").style.width = Math.min(100, (100 * d.posted_today) / d.goal) + "%";
  const left = d.goal - d.posted_today;
  $("#tdGoalMsg").textContent = left > 0 ? `${left} to go today` : "Goal done 🎉 Anything more is a bonus.";
  $("#tdStreak").textContent = d.streak;
  const mx = Math.max(1, ...d.week.map((w) => w.posts));
  $("#tdWeek").innerHTML = d.week.map((w) => `<div title="${w.posts} posts"><i style="height:${Math.max(3, (100 * w.posts) / mx)}%" class="${w.posts ? "on" : ""}"></i><span>${w.day[0]}</span></div>`).join("");
  $("#tdEarn").textContent = (d.earnings || 0).toFixed(2);
  $("#tdViews").textContent = d.tracked ? `${kfmt(d.views)} views on ${d.tracked} tracked posts` : "Track posts in Analytics to see earnings.";

  $("#tdInbox").innerHTML = d.inbox.map((x) => `
    <div class="card td-in" data-job="${x.job}">
      <div><b>${esc(x.title)}</b><div class="hint">${esc(x.channel)} · ${tdAgo(x.created)}</div></div>
      <div class="actions">
        <span class="${x.status === "error" ? "err-text" : "hint"}">${x.status === "ready" ? `${x.ready} clip${x.ready === 1 ? "" : "s"} ready` : esc(x.stage || x.status)}</span>
        <button class="ghost open">Open</button>
      </div>
    </div>`).join("") || `<p class="hint">Nothing yet. Watch a channel below and new videos will show up here as finished clips.</p>`;
  $("#tdInbox").querySelectorAll(".td-in .open").forEach((b) => (b.onclick = () => { showTab("engine"); openJob(b.closest(".td-in").dataset.job); }));

  $("#awList").innerHTML = d.watches.map((w) => `
    <div class="aw" data-id="${w.id}">
      <div><b>${esc(w.name)}</b> <span class="hint">${esc(w.url)}</span>
        <div class="hint">checked ${tdAgo(w.last_check)} · ${(w.made || []).length} video${(w.made || []).length === 1 ? "" : "s"} clipped${w.hunt ? ` · looking for “${esc(w.hunt)}”` : ""}${w.render ? "" : " · find only"}</div></div>
      <button class="ghost tiny rm" title="Stop watching">✕</button>
    </div>`).join("") || `<p class="hint">No channels watched yet.</p>`;
  $("#awList").querySelectorAll(".aw .rm").forEach((b) => (b.onclick = async () => {
    if (!confirm("Stop watching this channel?")) return;
    await api(`/api/auto/${b.closest(".aw").dataset.id}`, { method: "DELETE" }); tdLoad();
  }));
  $("#awState").textContent = d.auto.checking ? "Checking…" : `Checks every ${d.auto.every_hours} h while Clipper is open · last check ${tdAgo(d.auto.last)}`;
  $("#awLog").textContent = d.auto.log.join("\n") || "—";

  clearTimeout(tdTimer);
  const busy = d.auto.checking || d.inbox.some((x) => ["running", "rendering"].includes(x.status));
  if (busy && !$("#today").hidden) tdTimer = setTimeout(tdLoad, 4000);
}

async function tdOptions() {
  const [styles, sc] = await Promise.all([api("/api/styles"), api("/api/scout").catch(() => ({ campaigns: [] }))]);
  $("#awStyle").innerHTML = `<option value="">Default settings</option>` +
    styles.filter((s) => s.has_profile).map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  $("#awCamp").innerHTML = `<option value="">No campaign</option>` +
    (sc.campaigns || []).slice(0, 120).map((c) => `<option value="${c.id}">${esc(c.name)}${c.cpm ? ` · $${c.cpm}/1K` : ""}</option>`).join("");
}

window.loadToday = () => { tdLoad(); tdOptions(); };
$("#tdRefresh").onclick = tdLoad;
$("#awAdd").onclick = async () => {
  const b = $("#awAdd");
  b.disabled = true; b.textContent = "Checking the channel…";
  try {
    await tdPost("/api/auto", { url: $("#awUrl").value, style_id: $("#awStyle").value, campaign_id: $("#awCamp").value,
      hunt: $("#awHunt").value, render: $("#awRender").checked });
    $("#awUrl").value = $("#awHunt").value = "";
    await tdPost("/api/auto/check");
    setTimeout(tdLoad, 800);
  } catch (e) { alert(e.message); }
  b.disabled = false; b.textContent = "Watch channel";
};
$("#awCheck").onclick = async () => { await tdPost("/api/auto/check"); setTimeout(tdLoad, 800); };
