// Analytics tab (Phase 6)
let anData = null, anTimer = null;
const big = (n) => (n == null ? "–" : n >= 1e9 ? (n / 1e9).toFixed(1) + "B" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e4 ? Math.round(n / 1e3) + "K" : n >= 1e3 ? (n / 1e3).toFixed(1) + "K" : String(Math.round(n)));
const usd = (n) => (n == null ? "–" : "$" + (n >= 1000 ? Math.round(n).toLocaleString() : n.toFixed(2)));
const PLAT = { youtube: "YT", tiktok: "TT", instagram: "IG", facebook: "FB", x: "X", other: "?" };

async function loadAnalytics() {
  anData = await api("/api/analytics");
  const st = anData.state, t = anData.totals, busy = st.status === "refreshing";
  $("#anMeta").textContent = t.posts
    ? `${t.tracked} of ${t.posts} posts tracked · ${anData.accounts.length} account(s) · ` +
      (st.last_refresh ? `updated ${ago(st.last_refresh)}` : "not refreshed yet") + " · auto-refresh every 3 h while Clipper is open"
    : "Link your channels to start tracking.";
  $("#anOnboard").hidden = anData.accounts.length > 0 || t.posts > 0;
  $("#anProgress").hidden = !busy && st.status !== "error";
  $("#anBar").style.width = `${Math.round((st.progress || 0) * 100)}%`;
  $("#anStage").textContent = st.status === "error" ? "Error: " + st.error : st.stage;
  $("#anRefresh").disabled = busy;
  $("#anTiles").innerHTML = [
    ["Views", big(t.views)], ["Est. earnings", usd(t.earnings)], ["Gained last 24 h", big(t.gain_24h)],
    ["Median views / post", big(t.median_views)], ["Posts tracked", t.tracked], ["Likes", big(t.likes)],
  ].map(([k, v]) => `<div class="tile"><div class="v">${v}</div><div class="k">${k}</div></div>`).join("");
  const opts = `<option value="">No campaign</option>` + anData.campaigns.map((c) => `<option value="${c.id}">${esc(c.name)} · $${c.cpm ?? "?"}/1K</option>`).join("");
  document.querySelectorAll(".an-camp").forEach((s) => { const v = s.value; s.innerHTML = opts; s.value = v; });
  renderAccounts(); renderInsights(); renderReport(anData.report); anRenderCamps(); renderPosts();
  clearTimeout(anTimer);
  if (busy) anTimer = setTimeout(loadAnalytics, 2500);
}
window.loadAnalytics = loadAnalytics;

function renderAccounts() {
  const a = anData.accounts;
  $("#anAccounts").innerHTML = a.length ? a.map((x) => {
    const camp = anData.campaigns.find((c) => c.id === x.campaign);
    const n = anData.posts.filter((p) => p.account === x.id).length;
    return `<div class="an-acc"><span class="plat">${PLAT[x.platform]}</span>
      <a href="${esc(x.url)}" target="_blank">${esc(x.name)}</a>
      <span class="hint">${n} posts · ${x.synced ? "synced " + ago(x.synced) : "not synced yet"}${camp ? " · " + esc(camp.name) : ""}</span>
      ${x.error ? `<span class="err-text">${esc(x.error)}</span>` : ""}
      <button class="ghost tiny" data-del="${x.id}" title="Stop syncing (keeps its posts)">✕</button></div>`;
  }).join("") : `<p class="hint">No channels linked yet.</p>`;
  document.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm("Unlink this channel? Its posts stay in the list until you remove them.")) return;
    await api(`/api/analytics/accounts/${b.dataset.del}`, { method: "DELETE" }); loadAnalytics();
  }));
}

function bars(title, rows, note) {
  if (!rows || !rows.length) return "";
  const max = Math.max(...rows.map((r) => r.median_views), 1);
  return `<div class="card"><h4>${title}</h4>${rows.map((r) => `
    <div class="bar-row"><span class="lbl">${esc(r.group)}</span>
      <span class="bar"><i style="width:${Math.max(2, (r.median_views / max) * 100)}%"></i></span>
      <span class="num">${big(r.median_views)}</span><span class="n">${r.posts}</span></div>`).join("")}
    ${note ? `<p class="hint">${note}</p>` : ""}</div>`;
}

function renderInsights() {
  const i = anData.insights;
  if (!i.enough) { $("#anInsights").innerHTML = `<p class="hint">Needs at least 3 posts with views.</p>`; return; }
  $("#anInsights").innerHTML =
    bars("Clip length", i.by_length) + bars("Platform", i.by_platform) + bars("Hook style (title)", i.by_hook) +
    bars("Posting time (your clock)", i.by_hour) +
    `<div class="card"><h4>Top posts</h4><ul>${i.top.map((p) => `<li><a href="${esc(p.url)}" target="_blank">${esc(p.title || p.url)}</a> – ${big(p.views)}</li>`).join("")}</ul>
      <p class="hint">Small groups (the grey number = posts) aren't proof yet — keep posting and watch the trend.</p></div>`;
}

function renderReport(r) {
  if (!r) return;
  const li2 = (arr) => (arr || []).map((x) => `<li>${esc(x)}</li>`).join("");
  $("#anReport").innerHTML = `<p class="an-headline">${esc(r.headline)}</p>
    <div class="an-rep"><div><h4>Working</h4><ul>${li2(r.working)}</ul></div><div><h4>Not working</h4><ul>${li2(r.not_working)}</ul></div></div>
    <h4>Replicate</h4><ul>${li2(r.replicate)}</ul>
    <h4>Clip next</h4><ul>${li2(r.next_clips)}</ul>
    <h4>Posting schedule</h4><p>${esc(r.schedule)}</p>
    <h4>Do this next</h4><ol>${li2(r.actions)}</ol>
    <p class="hint">Written ${ago(r.made)} from ${r.posts} posts.</p>`;
}

function anRenderCamps() {
  const c = anData.by_campaign;
  if (!c.length) return;
  $("#anCamps").innerHTML = `<table class="vids"><thead><tr><th>Campaign</th><th>Posts</th><th>Views</th><th>CPM</th><th>Est. $</th></tr></thead><tbody>
    ${c.map((x) => `<tr><td>${esc(x.name)}</td><td>${x.posts}</td><td>${big(x.views)}</td><td>$${x.cpm ?? "?"}</td><td><b>${usd(x.earnings)}</b></td></tr>`).join("")}
    </tbody></table><p class="hint">Estimate = views ÷ 1000 × CPM, capped at the campaign's max per clip. Only approved views get paid.</p>`;
}

function spark(pts) {
  if (!pts || pts.length < 2) return "";
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${(((p[0] - x0) / (x1 - x0 || 1)) * 78 + 1).toFixed(1)},${(23 - ((p[1] - y0) / (y1 - y0 || 1)) * 21).toFixed(1)}`).join("");
  return `<svg class="spark" viewBox="0 0 80 24"><path d="${d}"/></svg>`;
}

function renderPosts() {
  const q = $("#anSearch").value.trim().toLowerCase(), plat = $("#anPlat").value, sort = $("#anSort").value;
  let rows = anData.posts.filter((p) => (!q || (p.title || "").toLowerCase().includes(q)) && (!plat || p.platform === plat));
  rows = rows.slice().sort((a, b) => (b[sort] ?? -1) - (a[sort] ?? -1));
  $("#anPostCount").textContent = `(${rows.length})`;
  const opts = (sel) => `<option value="">–</option>` + anData.campaigns.map((c) => `<option value="${c.id}" ${c.id === sel ? "selected" : ""}>${esc(c.name.slice(0, 38))}</option>`).join("");
  $("#anRows").innerHTML = rows.map((p) => `
    <tr data-id="${p.id}">
      <td class="an-title"><span class="plat">${PLAT[p.platform] || "?"}</span><a href="${esc(p.url)}" target="_blank">${esc(p.title || p.url)}</a>
        ${p.duration ? `<span class="hint"> · ${Math.round(p.duration)} s</span>` : ""}
        ${p.error ? `<div class="err-text">${esc(p.error)}</div>` : ""}</td>
      <td>${p.posted ? ago(p.posted) : "–"}</td>
      <td><b>${big(p.views)}</b></td>
      <td>${spark(p.spark)}</td>
      <td>${p.gain_24h != null ? "+" + big(p.gain_24h) : "–"}</td>
      <td>${big(p.views_per_day)}</td>
      <td>${p.engagement != null ? p.engagement + "%" : "–"}</td>
      <td>${usd(p.earnings)}</td>
      <td><select class="pc">${opts(p.campaign)}</select></td>
      <td class="rowbtns">${p.error || p.manual || ["instagram", "facebook"].includes(p.platform) ? `<button class="ghost mv" title="Type the numbers in">Enter #</button>` : ""}
        <button class="ghost rm" title="Stop tracking">✕</button></td>
    </tr>`).join("") || `<tr><td colspan="10" class="hint">No posts yet.</td></tr>`;
  document.querySelectorAll("#anRows tr[data-id]").forEach((tr) => {
    const id = tr.dataset.id;
    tr.querySelector(".pc").onchange = async (e) => { await post(`/api/analytics/posts/${id}`, { campaign: e.target.value || null }); loadAnalytics(); };
    tr.querySelector(".rm").onclick = async () => { await api(`/api/analytics/posts/${id}`, { method: "DELETE" }); loadAnalytics(); };
    tr.querySelector(".mv")?.addEventListener("click", async () => {
      const v = prompt("Views right now?"); if (v == null || isNaN(+v)) return;
      const l = prompt("Likes? (optional)") || 0, c = prompt("Comments? (optional)") || 0;
      await post(`/api/analytics/posts/${id}`, { manual_views: +v, manual_likes: +l, manual_comments: +c }); loadAnalytics();
    });
  });
}

$("#anSearch").oninput = renderPosts; $("#anSort").onchange = renderPosts; $("#anPlat").onchange = renderPosts;
$("#anRefresh").onclick = async () => { await post("/api/analytics/refresh"); setTimeout(loadAnalytics, 500); };
$("#anAccAdd").onclick = async () => {
  const url = $("#anAccUrl").value.trim(); if (!url) return $("#anAccUrl").focus();
  try { await post("/api/analytics/accounts", { url, campaign: $("#anAccCamp").value || null }); $("#anAccUrl").value = ""; }
  catch (e) { return alert(e.message); }
  setTimeout(loadAnalytics, 500);
};
$("#anPostAdd").onclick = async () => {
  try { const r = await post("/api/analytics/posts", { urls: $("#anPostUrls").value, campaign: $("#anPostCamp").value || null });
    $("#anPostUrls").value = ""; if (!r.added) alert("Those posts are already tracked."); }
  catch (e) { return alert(e.message); }
  setTimeout(loadAnalytics, 500);
};
$("#anMakeReport").onclick = async () => {
  const b = $("#anMakeReport"); b.disabled = true; b.textContent = "Writing… (~1 min)";
  try { renderReport(await post("/api/analytics/report")); } catch (e) { alert(e.message); }
  b.disabled = false; b.textContent = "Write report";
};
$("#anReplicate").onclick = async () => {
  try { const r = await post("/api/analytics/replicate");
    alert(`Style Lab is studying your top ${r.count} posts. Open the Style Lab tab to see the profile, then “Clip with this style”.`); }
  catch (e) { alert(e.message); }
};
