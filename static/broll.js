// B-roll tab: find free stock clips (Pixabay) + your own footage, tagged so renders can cut away on matching words.
let brData = null;
const brPost = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function hoverPlay(root) {
  root.querySelectorAll("video[data-hover]").forEach((v) => {
    const box = v.closest(".br-item") || v;
    box.onmouseenter = () => v.play().catch(() => {});
    box.onmouseleave = () => { v.pause(); v.currentTime = 0; };
  });
}

async function loadBroll() {
  brData = await api("/api/broll");
  const on = brData.clips.filter((c) => c.enabled).length;
  $("#brMeta").textContent = `${brData.clips.length} clips · ${on} used for cutaways` +
    (brData.clips.length ? "" : " · search below to add some");
  $("#brQuick").innerHTML = brData.presets.map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("");
  $("#brQuick").querySelectorAll(".chip").forEach((b) => (b.onclick = () => { $("#brQuery").value = b.dataset.q; brSearch(); }));
  renderBrLib();
}
window.loadBroll = loadBroll;

function renderBrLib() {
  const q = $("#brFilter").value.trim().toLowerCase();
  const by = {};
  brData.clips.filter((c) => !q || `${c.name} ${c.tags.join(" ")} ${c.topic}`.toLowerCase().includes(q))
    .forEach((c) => (by[c.topic] ||= []).push(c));
  $("#brLib").innerHTML = Object.keys(by).sort().map((t) => `
    <section class="card"><h4>${esc(t.replace(/_/g, " "))} <span class="hint">${by[t].length}</span></h4>
      <div class="br-grid">${by[t].map((c) => `
        <div class="br-item ${c.enabled ? "" : "off"}" data-path="${esc(c.path)}" data-drag-kind="broll">
          <div class="br-media"><video data-hover muted loop playsinline preload="none" src="/api/broll/file/${encodeURI(c.path)}"
            ${c.thumb ? `poster="/api/broll/file/${encodeURI(c.thumb)}"` : ""}></video>
            ${c.duration ? `<span class="br-dur">${c.duration.toFixed(1)} s</span>` : ""}</div>
          <div class="br-info">
            <div class="nm" title="${esc(c.name)}">${esc(c.name)}</div>
            <input class="tags" value="${esc(c.tags.join(", "))}" title="Words that trigger this clip (comma separated)">
            <div class="row">
              <label class="sw" title="Use for automatic cutaways"><input type="checkbox" class="on" ${c.enabled ? "checked" : ""}><i></i></label>
              ${capcutBtns("broll", c.path)}
              <button class="ghost tiny del" title="Delete" style="margin-left:auto">✕</button>
            </div>
          </div>
        </div>`).join("")}</div></section>`).join("")
    || `<p class="hint">${brData.clips.length ? "Nothing matches." : "Your B-roll library is empty. Try one of the quick searches above."}</p>`;
  hoverPlay($("#brLib")); bindCapcut($("#brLib"));
  $("#brLib").querySelectorAll(".br-item").forEach((el) => {
    const path = el.dataset.path;
    el.querySelector(".on").onchange = async (e) => { await brPost("/api/broll/toggle", { path, enabled: e.target.checked }); el.classList.toggle("off", !e.target.checked); };
    el.querySelector(".tags").onchange = async (e) => { await brPost("/api/broll/tags", { path, tags: e.target.value.split(",") }); };
    el.querySelector(".del").onclick = async () => { if (!confirm("Delete this clip from your B-roll library?")) return; await brPost("/api/broll/delete", { path }); loadBroll(); };
  });
}

async function brSearch() {
  const q = $("#brQuery").value.trim();
  if (!q) return $("#brQuery").focus();
  $("#brResults").innerHTML = `<p class="hint">Searching Pixabay… (reads 2 result pages in a hidden Edge window, ~20–30 s)</p>`;
  try {
    const items = await api(`/api/broll/search?q=${encodeURIComponent(q)}&pages=2`);
    const have = new Set(brData.clips.map((c) => (c.path.match(/_(\d+)\.mp4$/) || [])[1]));
    $("#brResults").innerHTML = items.map((it, i) => `
      <div class="br-item">
        <div class="br-media"><video data-hover muted loop playsinline preload="none" src="${esc(it.preview)}" poster="${esc(it.thumb)}"></video>
          <span class="br-dur">${it.quality ? it.quality + " · " : ""}${it.duration ? it.duration + " s" : ""}</span></div>
        <div class="br-info">
          <div class="nm" title="${esc(it.name)}">${esc(it.name)}</div>
          <div class="row"><a href="${esc(it.page)}" target="_blank" rel="noopener" class="hint">Pixabay ↗</a>
            <button class="add" data-i="${i}" style="margin-left:auto" ${have.has(it.id) ? "disabled" : ""}>${have.has(it.id) ? "✓ in library" : "+ Add"}</button></div>
        </div>
      </div>`).join("") || `<p class="hint">Nothing found. Try simpler words.</p>`;
    hoverPlay($("#brResults"));
    $("#brResults").querySelectorAll(".add").forEach((b) => (b.onclick = async () => {
      b.disabled = true; b.textContent = "Downloading…";
      try {
        await brPost("/api/broll/download", { item: items[b.dataset.i], topic: $("#brTopic").value.trim() || q, quality: $("#brQuality").value });
        b.textContent = "✓ added"; loadBroll();
      } catch (e) { alert(e.message); b.textContent = "+ Add"; b.disabled = false; }
    }));
  } catch (e) { $("#brResults").innerHTML = `<p class="err-text">${esc(e.message)}</p>`; }
}
$("#brSearch").onclick = brSearch;
$("#brQuery").onkeydown = (e) => { if (e.key === "Enter") brSearch(); };
$("#brFilter").oninput = () => brData && renderBrLib();
$("#brFolder").onclick = () => brPost("/api/open-folder", { path: "__broll__" }).catch((e) => alert(e.message));
dropZone($("#brDrop"), $("#brFiles"), async (files) => {
  await upload("/api/broll/upload", "topic", $("#brTopic").value.trim() || $("#brQuery").value.trim() || "misc", files);
  loadBroll();
});
