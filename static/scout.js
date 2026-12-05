// Whop Scout tab + campaign hooks in the Clip Engine
let scoutData = null, scoutTimer = null;
const money = (n) => (n == null ? "–" : "$" + (n >= 1000 ? (n / 1000).toFixed(n >= 1e4 ? 0 : 1) + "K" : Math.round(n)));
const ago = (ts) => { if (!ts) return "never"; const m = Math.round((Date.now() / 1000 - ts) / 60); return m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`; };
const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

async function loadScout() {
  scoutData = await api("/api/scout");
  const s = scoutData.state;
  $("#scoutMeta").textContent = scoutData.count
    ? `${scoutData.count} campaigns · scanned ${ago(scoutData.scanned_at)} · ${scoutData.detailed} with full stats` +
      (scoutData.logged_in ? " · signed in" : " · not signed in")
    : "No scan yet. Press “Scan campaigns”.";
  const busy = ["scanning", "login"].includes(s.status);
  $("#scoutProgress").hidden = !busy && s.status !== "error";
  $("#scoutBar").style.width = `${Math.round((s.progress || 0) * 100)}%`;
  $("#scoutStage").textContent = s.status === "error" ? `Error: ${s.error}` : s.stage;
  $("#scanNow").disabled = busy; $("#scoutLogin").disabled = busy;
  renderCamps();
  clearTimeout(scoutTimer);
  if (busy) scoutTimer = setTimeout(loadScout, 1500);
}
window.loadScout = loadScout;

function filtered() {
  const q = $("#fSearch").value.trim().toLowerCase(), minCpm = +$("#fCpm").value || 0, minLeft = +$("#fLeft").value || 0;
  const plat = $("#fPlat").value, w = scoutData.watchlist || {};
  return (scoutData.campaigns || []).filter((c) => {
    if (q && !`${c.name} ${c.org} ${(c.categories || []).join(" ")} ${c.description || ""}`.toLowerCase().includes(q)) return false;
    if ((c.cpm || 0) < minCpm && c.payout_type !== "pool") return false;
    if ((c.remaining ?? 0) < minLeft) return false;
    if (plat && c.platforms?.length && !c.platforms.includes(plat)) return false;
    if ($("#fNoApply").checked && c.requires_application) return false;
    if ($("#fNoCrowd").checked && (c.flags || []).includes("crowded")) return false;
    if ($("#fNew").checked && !c.new) return false;
    if ($("#fWatch").checked && !w[c.id]) return false;
    return true;
  });
}

const SORTS = {
  score: (c) => c.score || 0, est: (c) => c.est_per_clip || 0, cpm: (c) => c.cpm || 0,
  remaining: (c) => c.remaining || 0, per_creator: (c) => c.remaining_per_creator || 0,
  fresh: (c) => -(c.days_live ?? 1e9), views: (c) => c.views_per_clip || 0,
};
let scoutView = localStorage.scoutView || "grid";
const cpmText = (c) => c.payout_type === "pool" ? "Prize pool" : c.cpm_min && c.cpm_min !== c.cpm ? `$${c.cpm_min}–${c.cpm}` : c.cpm ? "$" + c.cpm : "–";
const imgFail = "this.remove()";

function campCard(c, w) {
  const initials = esc((c.org || c.name || "?").trim().slice(0, 2).toUpperCase());
  return `<div class="ccard" data-id="${c.id}">
    <a class="thumb" href="${esc(c.url)}" target="_blank" rel="noopener" title="Open on Content Rewards">
      <span class="ph">${initials}</span>
      ${c.thumb ? `<img src="${esc(c.thumb)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="${imgFail}" style="position:relative">` : ""}
      <span class="scorebox ${c.score >= 70 ? "hi" : ""}" title="Opportunity score">${c.score}</span>
      <span class="cr-open">Open on Content Rewards ↗</span>
    </a>
    <div class="body">
      <div class="org">${c.logo ? `<img src="${esc(c.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="${imgFail}">` : `<i class="lg"></i>`}
        <span>${esc(c.org || "")}${c.verified ? " ✔" : ""}${c.age ? " · " + esc(c.age) : ""}</span>
        <button class="ghost star ${w[c.id] ? "on" : ""}" title="Watchlist" style="margin-left:auto;padding:0 6px">★</button></div>
      <a class="cname" href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.name)}</a>
      <div class="stats">
        <div><b>${cpmText(c)}</b><small>per 1K views</small></div>
        <div><b>${c.est_per_clip != null ? "~$" + (c.est_per_clip >= 100 ? Math.round(c.est_per_clip) : c.est_per_clip.toFixed(2)) : "–"}</b><small>est. per clip</small></div>
        <div><b>${c.creators ?? "–"}</b><small>creators</small></div>
      </div>
      <div class="sub" style="font-size:12px;color:var(--muted)">${money(c.remaining)} left of ${money(c.budget)}${c.days_left != null ? ` · ~${c.days_left} d runway` : ""}${c.views_per_clip ? ` · ${nf(c.views_per_clip)} views/clip` : ""}</div>
      <div class="bar"><i style="width:${Math.max(0, 100 - (c.spent_pct || 0))}%"></i></div>
      <div class="flags">${(c.platforms || []).map((p) => `<span class="plat">${esc(p)}</span>`).join(" · ")}
        ${c.new ? `<span class="flag new">new</span>` : ""}${(c.flags || []).map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</div>
      <div class="acts">
        <a class="cr" href="${esc(c.url)}" target="_blank" rel="noopener">Open on Content Rewards ↗</a>
        <button class="ghost det">Details</button>
        <button class="clip">Clip it</button>
      </div>
    </div>
  </div>`;
}

function wireCamp(el) {
  const id = el.dataset.id;
  el.querySelector(".star").onclick = async (e) => {
    e.preventDefault();
    scoutData.watchlist = await post(`/api/scout/watch/${id}`, { status: (scoutData.watchlist || {})[id] ? null : "watching" });
    renderCamps(); loadCampaignOptions();
  };
  el.querySelector(".det").onclick = () => openCampaign(id);
  el.querySelector(".clip").onclick = () => clipCampaign(id);
}

function renderCamps() {
  if (!scoutData) return;
  const w = scoutData.watchlist || {};
  const key = SORTS[$("#fSort").value] || SORTS.score;
  const list = filtered().sort((a, b) => key(b) - key(a));
  document.querySelectorAll("#scoutView button").forEach((b) => b.classList.toggle("active", b.dataset.v === scoutView));
  $("#campGrid").hidden = scoutView !== "grid"; $("#campTableWrap").hidden = scoutView !== "table";
  // top picks: best 3 by score that are open to everyone and not crowded
  const picks = (scoutData.campaigns || []).filter((c) => c.score > 0 && !c.requires_application && !(c.flags || []).includes("crowded")
    && !(c.flags || []).includes("almost out of budget")).slice(0, 3);
  $("#topPicks").innerHTML = picks.length && scoutView === "grid"
    ? `<h3>⭐ Top picks right now</h3><div class="camp-grid">${picks.map((c) => campCard(c, w)).join("")}</div>` : "";
  if (scoutView === "grid") {
    const pickIds = new Set(picks.map((c) => c.id));
    $("#campGrid").innerHTML = list.filter((c) => !pickIds.has(c.id)).slice(0, 150).map((c) => campCard(c, w)).join("")
      || `<p class="hint">No campaigns match. ${scoutData.count ? "Loosen the filters." : "Run a scan first."}</p>`;
    document.querySelectorAll("#campGrid .ccard, #topPicks .ccard").forEach(wireCamp);
    return;
  }
  const rows = list.slice(0, 250).map((c) => `
    <tr data-id="${c.id}">
      <td><span class="scorebox ${c.score >= 70 ? "hi" : ""}">${c.score}</span></td>
      <td><a class="cname" href="${esc(c.url)}" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">${esc(c.name)} <span style="color:var(--accent)">↗</span></a>
        <div class="sub">${esc(c.org || "")}${c.age ? " · " + esc(c.age) : ""}${(c.categories || []).length ? " · " + esc(c.categories.slice(0, 2).join(", ")) : ""}</div>
        ${c.new ? `<span class="flag new">new</span>` : ""}${(c.flags || []).map((f) => `<span class="flag">${esc(f)}</span>`).join("")}</td>
      <td class="num">${c.payout_type === "pool" ? "pool" : c.cpm_min && c.cpm_min !== c.cpm ? `$${c.cpm_min}–${c.cpm}` : c.cpm ? "$" + c.cpm : "–"}</td>
      <td class="num">${money(c.remaining)} <span class="sub">/ ${money(c.budget)}</span>
        <div class="bar"><i style="width:${Math.max(0, 100 - (c.spent_pct || 0))}%"></i></div></td>
      <td class="num">${c.creators ?? "–"}</td>
      <td class="num">${c.views_per_clip ? nf(c.views_per_clip) : "–"}</td>
      <td class="num">${c.days_left != null ? `${c.days_left} d` : "–"}</td>
      <td class="sub">${(c.platforms || []).join(", ") || "–"}</td>
      <td><div class="rowbtns">
        <button class="ghost star ${w[c.id] ? "on" : ""}" title="Watchlist">★</button>
        <button class="ghost det">Details</button>
        <button class="clip">Clip it</button>
      </div></td>
    </tr>`).join("");
  $("#campRows").innerHTML = rows || `<tr><td colspan="9" class="hint">No campaigns match. ${scoutData.count ? "Loosen the filters." : "Run a scan first."}</td></tr>`;
  document.querySelectorAll("#campRows tr[data-id]").forEach(wireCamp);
}
["#fSearch", "#fCpm", "#fLeft", "#fPlat", "#fNoApply", "#fNoCrowd", "#fNew", "#fWatch", "#fSort"].forEach((s) => ($(s).oninput = renderCamps));
document.querySelectorAll("#scoutView button").forEach((b) => (b.onclick = () => { scoutView = localStorage.scoutView = b.dataset.v; renderCamps(); }));

$("#scanNow").onclick = async () => {
  try { await post("/api/scout/scan", { kinds: $("#scanUgc").checked ? ["clipping", "featured", "ugc"] : ["clipping", "featured"] }); }
  catch (e) { alert(e.message); }
  loadScout();
};
$("#scoutLogin").onclick = async () => {
  try {
    await post("/api/scout/browser", {});
    alert("An Edge window is opening. Sign in there yourself (you can use “Continue with Whop”), then close that window.");
  } catch (e) { alert(e.message); }
  loadScout();
};

const campById = (id) => (scoutData?.campaigns || []).find((c) => c.id === id);

async function openCampaign(id) {
  const c = campById(id);
  const body = $("#campDlgBody");
  body.innerHTML = `${c.thumb ? `<a href="${esc(c.url)}" target="_blank" rel="noopener"><img src="${esc(c.thumb)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()" style="width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:10px;margin-bottom:8px"></a>` : ""}
    <h3>${esc(c.name)}</h3>
    ${c.est_per_clip != null ? `<p class="hint">Rough earnings for an average approved clip here: ~$${c.est_per_clip} (avg views per clip × CPM${c.max_payout ? `, capped at the $${c.max_payout} max` : ""}).</p>` : ""}<p class="meta">${esc(c.org || "")} · score ${c.score} · CPM ${c.cpm ? "$" + c.cpm : "–"} · ${money(c.remaining)} left of ${money(c.budget)} · ${c.creators ?? "?"} creators${c.views_per_clip ? ` · ~${nf(c.views_per_clip)} views per approved clip` : ""}</p>
    ${c.description ? `<p>${esc(c.description)}</p>` : ""}
    ${c.min_payout ? `<p class="hint">Payout per clip: $${c.min_payout} min – $${c.max_payout} max</p>` : ""}
    <div class="kit-actions">
      <a class="primary" href="${esc(c.url)}" target="_blank" rel="noopener" style="padding:8px 14px;border-radius:10px;background:var(--accent);color:var(--accent-ink);text-decoration:none;font-weight:600">Open on Content Rewards ↗</a>
      <button id="dlgClip">Clip it</button>
      <button class="ghost" id="dlgOpen" title="Opens the page in Clipper's own Edge window, where you signed in from the Scout">Open in Clipper's Edge</button>
    </div>
    <div id="dlgDetails"><p class="hint">Reading the campaign page…</p></div>`;
  $("#campDlg").showModal();
  $("#dlgClip").onclick = () => { $("#campDlg").close(); clipCampaign(id); };
  $("#dlgOpen").onclick = async () => { try { await post("/api/scout/browser", { campaign_id: id }); } catch (e) { alert(e.message); } };
  try {
    const d = await api(`/api/scout/details/${id}`);
    const vids = d.video_links || [];
    $("#dlgDetails").innerHTML = `
      ${d.locked ? `<p class="hint">Rules and reference files are hidden until you join. Sign in, join the campaign in Edge, then <a href="#" id="dlgRefresh" style="color:var(--accent)">refresh details</a>.</p>` : ""}
      ${vids.length ? `<h4>Source videos found</h4><div class="linklist">${vids.map((u) => `<div><a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a><button class="ghost useLink" data-u="${esc(u)}">Clip this</button></div>`).join("")}</div>
        <button class="ghost" id="dlgStyle">Study these in Style Lab</button>` : ""}
      <h4>Campaign page</h4><pre>${esc(d.text)}</pre>`;
    const r = document.getElementById("dlgRefresh");
    if (r) r.onclick = async (e) => { e.preventDefault(); $("#dlgDetails").innerHTML = `<p class="hint">Refreshing…</p>`; await api(`/api/scout/details/${id}?refresh=true`); openCampaign(id); };
    document.querySelectorAll(".useLink").forEach((b) => (b.onclick = () => { $("#campDlg").close(); clipCampaign(id, b.dataset.u); }));
    const st = document.getElementById("dlgStyle");
    if (st) st.onclick = () => {
      $("#campDlg").close(); showTab("lab");
      $("#styleName").value = c.name; $("#styleUrls").value = vids.filter((u) => !/drive\.google|dropbox/.test(u)).join("\n");
    };
  } catch (e) { $("#dlgDetails").innerHTML = `<p class="err-text">${esc(e.message)}</p>`; }
}

async function clipCampaign(id, url) {
  showTab("engine");
  await loadCampaignOptions(id);
  $("#campSel").value = id;
  if (url) $("#url").value = url;
  $("#url").focus();
}

// ---- campaign picker in the Clip Engine sidebar ----
async function loadCampaignOptions(ensureId) {
  if (!scoutData) { try { scoutData = await api("/api/scout"); } catch { return; } }
  const w = scoutData.watchlist || {}, sel = $("#campSel"), keep = ensureId || sel.value;
  const camps = scoutData.campaigns || [];
  const watched = camps.filter((c) => w[c.id]);
  const top = camps.filter((c) => !w[c.id]).slice(0, 25);
  if (ensureId && !watched.concat(top).some((c) => c.id === ensureId)) { const c = campById(ensureId); if (c) top.unshift(c); }
  const opt = (c) => `<option value="${c.id}">${esc(c.name.slice(0, 48))}${c.cpm ? ` · $${c.cpm}/1K` : ""}</option>`;
  sel.innerHTML = `<option value="">None</option>` +
    (watched.length ? `<optgroup label="Watchlist">${watched.map(opt).join("")}</optgroup>` : "") +
    (top.length ? `<optgroup label="Top ranked">${top.map(opt).join("")}</optgroup>` : "");
  sel.value = keep || "";
}
window.loadCampaignOptions = loadCampaignOptions;
loadCampaignOptions();

// ---- submission kits in the job view ----
window.renderKits = function (job) {
  const camp = job.campaign;
  $("#jobCampaign").textContent = camp ? `· ${camp.name}` : "";
  $("#openCampaign").hidden = !camp;
  const rendered = (job.moments || []).some((m) => m.file);
  $("#makeKits").disabled = !rendered || ["running", "rendering"].includes(job.status);
  $("#makeKits").title = rendered ? "" : "Render clips first";
  const kits = job.kits || [];
  const key = JSON.stringify(kits);
  if ($("#kits").dataset.key === key) return;
  $("#kits").dataset.key = key;
  $("#kits").innerHTML = kits.map((k) => `
    <div class="kit">
      <strong>#${k.id} ${esc(k.title || "")}</strong>
      <textarea rows="4">${esc(k.post_text)}</textarea>
      <div class="hint">YouTube title: ${esc(k.youtube_title || "")}</div>
      <div class="hint">Post on: ${esc((k.platforms || []).join(", "))}</div>
      <div class="row">
        <button class="copyPost">Copy caption</button>
        <button class="ghost copyYt">Copy YT title</button>
        <a href="/ws/${job.id}/${encodeURI(k.file)}" download style="color:var(--accent);align-self:center;font-size:12px">Download clip</a>
      </div>
    </div>`).join("");
  document.querySelectorAll(".kit").forEach((el, i) => {
    el.querySelector(".copyPost").onclick = () => navigator.clipboard.writeText(el.querySelector("textarea").value);
    el.querySelector(".copyYt").onclick = () => navigator.clipboard.writeText(kits[i].youtube_title || "");
  });
};
$("#makeKits").onclick = async () => {
  const b = $("#makeKits"); b.disabled = true; b.textContent = "Writing…";
  try { await post(`/api/jobs/${job.id}/kits`); await loadJob(); } catch (e) { alert(e.message); }
  b.disabled = false; b.textContent = "Write post captions";
};
$("#openCampaign").onclick = async () => {
  try { await post("/api/scout/browser", { campaign_id: job.campaign.id }); alert("Opening the campaign in Edge. Paste your posted clip links there and submit yourself."); }
  catch (e) { alert(e.message); }
};
