const RING_CIRCUMFERENCE = 345.58;
let lastScan = null;

const $ = (id) => document.getElementById(id);

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $(`tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "track") loadLogs();
  });
});

function bindDropzone(inputId, nameId, dzId) {
  $(inputId).addEventListener("change", () => {
    const f = $(inputId).files[0];
    $(dzId).classList.toggle("has-file", Boolean(f));
    $(nameId).textContent = f ? f.name : "Tap to snap";
  });
}
bindDropzone("front-file", "front-name", "dz-front");
bindDropzone("ing-file", "ing-name", "dz-ing");

function showError(msg) {
  const b = $("error-banner");
  b.textContent = msg;
  b.style.display = "block";
}

function animateScore(target, color) {
  const fg = $("ring-fg");
  fg.style.stroke = color;
  fg.style.strokeDashoffset = RING_CIRCUMFERENCE - (target / 100) * RING_CIRCUMFERENCE;
  const start = performance.now();
  function tick(now) {
    const p = Math.min((now - start) / 650, 1);
    $("ring-num").textContent = Math.round(p * target);
    if (p < 1) requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}

$("scan-btn").addEventListener("click", async () => {
  $("error-banner").style.display = "none";
  const front = $("front-file").files[0];
  const ing = $("ing-file").files[0];
  if (!front || !ing) return showError("Upload both photos first.");

  const btn = $("scan-btn");
  btn.disabled = true;
  btn.textContent = "Scanning with Vision AI...";
  $("verdict-card").style.display = "none";

  const form = new FormData();
  form.append("front_image", front);
  form.append("ingredients_image", ing);

  try {
    const res = await fetch("/scan", { method: "POST", body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "Our label scanner is briefly unavailable. Please retry in a moment.");
    lastScan = data;
    renderVerdict(data);
  } catch (err) {
    showError(err.message || "Scan failed. Try again.");
  } finally {
    btn.disabled = false;
    btn.textContent = "Check This Tub";
  }
});

function renderVerdict(data) {
  const status = (data.status || "YELLOW").toUpperCase();
  const cls = status === "GREEN" ? "green" : status === "RED" ? "red" : "yellow";
  const color = status === "GREEN" ? "var(--turf)" : status === "RED" ? "var(--vermilion)" : "var(--mustard)";

  $("verdict-card").className = `verdict-card ${cls}`;
  $("verdict-card").style.display = "block";
  $("verdict-badge").textContent = status === "GREEN" ? (data.certifier || "CERTIFIED") : status === "RED" ? "DO NOT TAKE" : "UNVERIFIED";
  $("verdict-headline").textContent = data.headline || "";
  $("verdict-action").textContent = data.message || "";
  $("verdict-disclaimer").textContent = data.screening_score?.disclaimer || "";
  animateScore(Number(data.screening_score?.score || 0), color);

  const ingList = $("ing-list");
  ingList.innerHTML = "";
  if (data.has_proprietary_blend) {
    ingList.innerHTML += `<div class="ing-row bad"><strong>⚠ Proprietary Blend Detected</strong>Hidden dosages increase contamination risk.</div>`;
  }
  (data.ingredient_details || []).forEach((item) => {
    ingList.innerHTML += `<div class="ing-row ${item.status === "bad" ? "bad" : ""}"><strong>${item.status === "bad" ? "✕" : "✓"} ${item.name}</strong>${item.note}</div>`;
  });

  $("lot-box").style.display = status === "GREEN" ? "block" : "none";
  $("lot-result").textContent = "";

  const swapsBox = $("swaps-box");
  const swapsList = $("swaps-list");
  swapsList.innerHTML = "";
  if (data.food_swap_triggered && (data.food_swaps || []).length) {
    swapsBox.style.display = "block";
    swapsBox.querySelector("strong").textContent = "Food Swaps (Daily Limit Hit — Skip More Supplements)";
    data.food_swaps.forEach((f) => {
      swapsList.innerHTML += `<div class="ing-row"><strong>${f.food} (${f.cost})</strong>${f.why}</div>`;
    });
  } else if (status !== "GREEN" && (data.recommendations || []).length) {
    swapsBox.style.display = "block";
    swapsBox.querySelector("strong").textContent = "3 Certified Swaps";
    data.recommendations.forEach((r) => {
      swapsList.innerHTML += `<div class="ing-row"><strong>${r.brand} ${r.product_name}</strong>${r.certifier}${r.shared_ingredients?.length ? " • Matches: " + r.shared_ingredients.join(", ") : ""}</div>`;
    });
  } else {
    swapsBox.style.display = "none";
  }
}

$("lot-btn").addEventListener("click", async () => {
  if (!lastScan) return;
  const lotFile = $("lot-file").files[0];
  const manual = $("lot-input").value.trim();
  if (!lotFile && !manual) {
    $("lot-result").textContent = "Snap the lot code or type it in first.";
    return;
  }
  $("lot-result").textContent = "Checking lot...";
  const form = new FormData();
  form.append("brand", lastScan.detected_brand || "");
  form.append("product", lastScan.detected_product || "");
  form.append("lot_code", manual);
  if (lotFile) form.append("lot_image", lotFile);

  try {
    const res = await fetch("/verify-lot", { method: "POST", body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || "Lot check failed.");
    const link = data.verify_url ? ` <a href="${data.verify_url}" target="_blank" style="color:var(--cobalt);font-weight:900;">Open NSF</a>` : "";
    $("lot-result").innerHTML = `${data.lot_verified ? "✓" : "⚠"} ${data.message}${link}`;
  } catch (err) {
    $("lot-result").textContent = err.message;
  }
});

$("track-scanned-btn").addEventListener("click", async () => {
  if (!lastScan) return;
  const est = lastScan.nutrition_estimate || {};
  try {
    const res = await fetch("/logs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        product_name: `${lastScan.detected_brand || ""} ${lastScan.detected_product || "Supplement"}`.trim(),
        caffeine_mg: est.caffeine_mg || 0,
        zinc_mg: est.zinc_mg || 0,
        protein_supp_g: est.protein_g || 0,
        is_non_prescribed: true,
        score: lastScan.screening_score?.score || 0,
        status: lastScan.status || "YELLOW",
      }),
    });
    if (!res.ok) throw new Error("Could not save to daily log.");
    document.querySelector('[data-tab="track"]').click();
  } catch (err) {
    showError(err.message);
  }
});

async function loadSettings() {
  try {
    const res = await fetch("/settings");
    if (!res.ok) return;
    const data = await res.json();
    const sel = $("sport-select");
    sel.innerHTML = "";
    Object.entries(data.sports || {}).forEach(([key, val]) => {
      const opt = document.createElement("option");
      opt.value = key;
      opt.textContent = val.label;
      if (key === data.thresholds?.sport) opt.selected = true;
      sel.appendChild(opt);
    });
  } catch (err) {
    console.error("Failed to load settings:", err);
  }
}

$("sport-select").addEventListener("change", async (e) => {
  await fetch("/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sport: e.target.value }),
  });
  loadLogs();
});

async function loadLogs() {
  try {
    const res = await fetch("/logs");
    if (!res.ok) return;
    const data = await res.json();
    const t = data.totals, th = data.thresholds;

    $("caff-total").textContent = t.caffeine_mg; $("caff-limit").textContent = th.caffeine_mg;
    $("zinc-total").textContent = t.zinc_mg; $("zinc-limit").textContent = th.zinc_mg;
    $("prot-total").textContent = t.protein_supp_g; $("prot-limit").textContent = th.protein_supp_g;
    $("count-total").textContent = t.non_rx_count; $("count-limit").textContent = th.non_rx_count;

    $("caff-box").classList.toggle("over", t.caffeine_mg > th.caffeine_mg);
    $("zinc-box").classList.toggle("over", t.zinc_mg > th.zinc_mg);
    $("prot-box").classList.toggle("over", t.protein_supp_g > th.protein_supp_g);
    $("count-box").classList.toggle("over", t.non_rx_count > th.non_rx_count);

    const warn = $("over-warning");
    const fbox = $("food-trigger-box");
    if (data.over_limit) {
      warn.style.display = "block";
      warn.textContent = "Limit reached — switching from supplements to budget whole-food fuel:";
      fbox.innerHTML = (data.food_swaps || [])
        .map((f) => `<div class="food-card"><strong>${f.food} (${f.cost})</strong><br/>${f.why}</div>`)
        .join("");
    } else {
      warn.style.display = "none";
      fbox.innerHTML = "";
    }

    const list = $("log-list");
    list.innerHTML = "";
    (data.items || []).forEach((entry) => {
      const commentsHtml = (entry.comments || [])
        .map((c) => `<div class="comment"><strong>${c.author}:</strong> ${c.body} <span style="color:var(--muted);">(${c.created_at})</span></div>`)
        .join("");
      const el = document.createElement("div");
      el.className = "log-item";
      el.innerHTML = `
        <div class="log-head">
          <div><strong>${entry.product_name}</strong><div style="font-size:0.72rem;color:var(--muted);">${entry.caffeine_mg}mg caff • ${entry.zinc_mg}mg zinc • ${entry.protein_supp_g}g prot</div></div>
          <button style="background:none;border:none;color:var(--vermilion);font-weight:900;cursor:pointer;" data-del="${entry.id}">✕</button>
        </div>
        <div class="comment-thread">
          ${commentsHtml}
          <form class="comment-form" data-log="${entry.id}">
            <input type="text" placeholder="Add coach comment..." required />
            <button type="submit">Post</button>
          </form>
        </div>`;
      list.appendChild(el);
    });

    list.querySelectorAll("[data-del]").forEach((b) =>
      b.addEventListener("click", async () => {
        await fetch(`/logs/${b.dataset.del}`, { method: "DELETE" });
        loadLogs();
      })
    );
    list.querySelectorAll(".comment-form").forEach((f) =>
      f.addEventListener("submit", async (e) => {
        e.preventDefault();
        const input = f.querySelector("input");
        await fetch(`/logs/${f.dataset.log}/comments`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ author: "Coach", body: input.value.trim() }),
        });
        loadLogs();
      })
    );
  } catch (err) {
    console.error("Failed to load logs:", err);
  }
}

loadSettings().then(loadLogs);