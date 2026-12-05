// Inspiration tab: find working shorts, pick some, copy their format (Format Copier) or save them to a board.
let inspKind = "hashtag", inspView = "find", inspItems = [], inspBoard = [], inspPicked = new Map();
const kfmt = (n) => (n == null ? "–" : n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? Math.round(n / 1e3) + "K" : String(n));
const PF = { youtube: "YT", tiktok: "TT", instagram: "IG", other: "?" };

async function loadInspire() {
  const d = await api("/api/inspire/board");
  inspBoard = d.board;
  $("#inspSavedN").textContent = inspBoard.length ? `(${inspBoard.length})` : "";
  $("#inspNiches").innerHTML = d.niches.map((n) => `<button class="chip" data-q="${n}">${n}</button>`).join("");
  $("#inspNiches").querySelectorAll(".chip").forEach((b) => (b.onclick = () => { setKind("hashtag"); $("#inspQ").value = b.dataset.q; inspSearch(); }));
  if (inspView === "board") renderInsp(inspBoard);
}
window.loadInspire = loadInspire;

function setKind(k) {
  inspKind = k;
  $("#inspKind").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.k === k));
  $("#inspQ").hidden = k === "links"; $("#inspLinks").hidden = k !== "links";
  $("#inspQ").placeholder = k === "creator" ? "youtube.com/@channel  ·  @handle  ·  tiktok.com/@user" : "e.g. trading motivation, podcast clips, sigma";
}
$("#inspKind").querySelectorAll("button").forEach((b) => (b.onclick = () => setKind(b.dataset.k)));

async function inspSearch() {
  const q = inspKind === "links" ? $("#inspLinks").value : $("#inspQ").value.trim();
  if (!q.trim()) return;
  setView("find");
  $("#inspStatus").textContent = inspKind === "links" ? "Reading the posts…" : "Searching…";
  $("#inspGrid").innerHTML = "";
  $("#inspGo").disabled = true;
  try {
    inspItems = await api(`/api/inspire/search?kind=${inspKind}&q=${encodeURIComponent(q)}`);
    const outl = inspItems.filter((x) => (x.outlier || 0) >= 3).length;
    $("#inspStatus").textContent = `${inspItems.length} posts` + (outl ? ` · ${outl} outliers (3×+ the usual views)` : "");
    renderInsp(inspItems);
  } catch (e) { $("#inspStatus").innerHTML = `<span class="err-text">${esc(e.message)}</span>`; }
  $("#inspGo").disabled = false;
}
$("#inspGo").onclick = inspSearch;
$("#inspQ").onkeydown = (e) => { if (e.key === "Enter") inspSearch(); };

function renderInsp(items) {
  $("#inspGrid").innerHTML = items.map((it, i) => `
    <div class="card insp ${inspPicked.has(it.id) ? "picked" : ""}" data-i="${i}">
      <a class="th" href="${esc(it.url)}" target="_blank" rel="noopener" style="${it.thumb ? `background-image:url('${esc(it.thumb)}')` : ""}">
        <span class="pf plat">${PF[it.platform] || "?"}</span>
        ${it.views != null ? `<span class="views">▶ ${kfmt(it.views)}${(it.outlier || 0) >= 3 ? ` · <b class="ox">${it.outlier >= 10 ? Math.round(it.outlier) : it.outlier}×</b>` : ""}</span>` : ""}
        ${it.duration ? `<span class="dur">${Math.round(it.duration)}s</span>` : ""}
      </a>
      <div class="bd">
        <div class="tt">${esc(it.title || (it.error ? "Couldn't read this post" : "(no title)"))}</div>
        <div class="by">${esc(it.channel || "")}${it.error ? ` · <span class="err-text">${esc(it.error)}</span>` : ""}</div>
        <div class="ac">
          <button class="${inspPicked.has(it.id) ? "primary" : "ghost"} pick">${inspPicked.has(it.id) ? "✓ Picked" : "Pick"}</button>
          ${inspView === "board" ? `<button class="ghost uns" title="Remove from board">✕</button>` : ""}
        </div>
      </div>
    </div>`).join("") || `<p class="hint">${inspView === "board" ? "Nothing saved yet. Pick posts and press “Save to board”." : ""}</p>`;
  $("#inspGrid").querySelectorAll(".insp").forEach((card) => {
    const it = items[+card.dataset.i];
    card.querySelector(".pick").onclick = () => {
      inspPicked.has(it.id) ? inspPicked.delete(it.id) : inspPicked.set(it.id, it);
      renderInsp(items); updateBar();
    };
    card.querySelector(".uns")?.addEventListener("click", async () => {
      inspBoard = await api("/api/inspire/unsave", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: it.id }) });
      $("#inspSavedN").textContent = inspBoard.length ? `(${inspBoard.length})` : ""; renderInsp(inspBoard);
    });
  });
}

function updateBar() {
  $("#inspBar").hidden = !inspPicked.size;
  $("#inspPickN").textContent = inspPicked.size;
}
function setView(v) {
  inspView = v;
  $("#inspView").querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.v === v));
  $("#inspFind").hidden = v !== "find";
  $("#inspStatus").hidden = v !== "find";
  renderInsp(v === "board" ? inspBoard : inspItems);
}
$("#inspView").querySelectorAll("button").forEach((b) => (b.onclick = () => setView(b.dataset.v)));
$("#inspClear").onclick = () => { inspPicked.clear(); updateBar(); renderInsp(inspView === "board" ? inspBoard : inspItems); };
$("#inspSave").onclick = async () => {
  inspBoard = await api("/api/inspire/board", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ items: [...inspPicked.values()] }) });
  $("#inspSavedN").textContent = `(${inspBoard.length})`;
  const b = $("#inspSave"); b.textContent = "✓ Saved"; setTimeout(() => (b.textContent = "Save to board"), 1300);
};
$("#inspCopy").onclick = async () => {
  const picked = [...inspPicked.values()];
  if (picked.length > 12) return alert("Pick at most 12 posts to copy a format from.");
  const name = prompt("Name this format:", (inspKind === "creator" ? picked[0].channel : $("#inspQ").value.trim()) || "My format");
  if (name == null) return;
  const fd = new FormData();
  fd.append("name", name); fd.append("urls", picked.map((p) => p.url).join("\n"));
  try {
    const r = await api("/api/styles", { method: "POST", body: fd });
    inspPicked.clear(); updateBar();
    showTab("lab"); styleCur = r.id; await refreshStyles(); openStyle(r.id);
  } catch (e) { alert(e.message); }
};
