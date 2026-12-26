let currentUser = null;
let authMode = "login";
let lastScanResult = null;
const $ = (id) => document.getElementById(id);

function setAuthMode(mode) {
  authMode = mode;
  $("tabLogin").className = mode === "login" ? "btn btn-grad" : "btn btn-dark";
  $("tabSignup").className = mode === "signup" ? "btn btn-grad" : "btn btn-dark";
  $("authName").classList.toggle("hidden", mode === "login");
  $("authRole").classList.toggle("hidden", mode === "login");
  $("authSubmitBtn").textContent = mode === "login" ? "Log In" : "Create Account";
  $("authError").classList.add("hidden");
  toggleTeamCode();
}

function toggleTeamCode() {
  const show = authMode === "signup" && $("authRole").value === "athlete";
  $("authTeamCode").classList.toggle("hidden", !show);
}

function switchTab(tabId) {
  ["tabDashboard", "tabScan", "tabStats"].forEach((id) => $(id).classList.toggle("hidden", id !== tabId));
  $("navDash").classList.toggle("active", tabId === "tabDashboard");
  $("navScan").classList.toggle("active", tabId === "tabScan");
  $("navStats").classList.toggle("active", tabId === "tabStats");
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Error ${res.status}`);
  return data;
}

// Shrink huge phone photos client-side (max 1200px wide) before upload
async function compressImage(file, maxWidth = 1200, quality = 0.82) {
  return new Promise((resolve) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      URL.revokeObjectURL(url);
      let { width, height } = img;
      if (width > maxWidth) {
        height = Math.round((height * maxWidth) / width);
        width = maxWidth;
      }
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      canvas.getContext("2d").drawImage(img, 0, 0, width, height);
      canvas.toBlob(
        (blob) => resolve(blob ? new File([blob], "label.jpg", { type: "image/jpeg" }) : file),
        "image/jpeg",
        quality
      );
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      resolve(file);
    };
    img.src = url;
  });
}

function copyTeamCode() {
  if (!currentUser) return;
  navigator.clipboard?.writeText(currentUser.team_code);
  alert(`Copied Team Code: ${currentUser.team_code}`);
}

function renderHeader() {
  if (!currentUser) return;
  const initials = (currentUser.name || "AV").split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  $("headerName").textContent = currentUser.name;
  $("headerGreeting").textContent = currentUser.role === "coach" ? "Coach Dashboard" : "How's it goin'";
  $("headerRoleLabel").textContent = currentUser.role === "coach" ? "Team Roster" : "Player";
  $("headerCode").textContent = `CODE: ${currentUser.team_code}`;
  $("headerAvatar").textContent = initials;
  $("action1Label").textContent = currentUser.role === "coach" ? "Roster" : "Coach";
  $("boardTitle").textContent = currentUser.role === "coach" ? "Team Roster" : "Leader Board";
}

async function checkSession() {
  try {
    const data = await api("/auth/me");
    currentUser = data.user;
    $("authView").classList.toggle("hidden", !!currentUser);
    $("appView").classList.toggle("hidden", !currentUser);
    if (currentUser) {
      renderHeader();
      await loadSettings();
      await loadLogs();
    }
  } catch {
    $("authView").classList.remove("hidden");
    $("appView").classList.add("hidden");
  }
}

$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("authError").classList.add("hidden");
  const payload = { email: $("authEmail").value.trim(), password: $("authPassword").value };
  if (authMode === "signup") {
    payload.name = $("authName").value.trim();
    payload.role = $("authRole").value;
    payload.team_code = $("authTeamCode").value.trim().toUpperCase();
  }
  try {
    const data = await api(authMode === "login" ? "/auth/login" : "/auth/signup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    currentUser = data.user;
    $("authView").classList.add("hidden");
    $("appView").classList.remove("hidden");
    renderHeader();
    await loadSettings();
    await loadLogs();
  } catch (err) {
    $("authError").textContent = err.message;
    $("authError").classList.remove("hidden");
  }
});

async function logout() {
  await api("/auth/logout", { method: "POST" }).catch(() => {});
  currentUser = null;
  $("authView").classList.remove("hidden");
  $("appView").classList.add("hidden");
}

$("frontImage").addEventListener("change", (e) => {
  const f = e.target.files[0];
  $("frontTile").classList.toggle("has-file", !!f);
  $("frontName").textContent = f ? f.name : "Tap to upload";
});
$("ingImage").addEventListener("change", (e) => {
  const f = e.target.files[0];
  $("ingTile").classList.toggle("has-file", !!f);
  $("ingName").textContent = f ? f.name : "Tap to upload";
});

async function loadSettings() {
  try {
    const data = await api("/settings");
    $("sportSelect").innerHTML = Object.entries(data.sports)
      .map(([k, v]) => `<option value="${k}" ${k === data.thresholds.sport ? "selected" : ""}>${v.label}</option>`)
      .join("");
    $("sportSelect").classList.toggle("hidden", currentUser?.role === "coach");
  } catch {}
}

async function saveSport() {
  await api("/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sport: $("sportSelect").value }),
  });
  await loadLogs();
}

function renderScanResult(d) {
  const cls = d.status === "GREEN" ? "status-green" : d.status === "RED" ? "status-red" : "status-yellow";
  $("scanResult").classList.remove("hidden");
  $("scanResult").innerHTML = `
    <div style="padding:12px; border-radius:12px; background:var(--surface-2);">
      <div style="display:flex; justify-content:space-between; align-items:center;">
        <strong class="${cls}">${d.headline}</strong>
        <strong style="font-size:1.3rem;">${d.screening_score?.score ?? 0}</strong>
      </div>
      <div style="font-size:0.8rem; color:var(--muted); margin-top:4px;">${d.message}</div>

      <div style="margin-top:10px; font-size:0.72rem; color:var(--muted); font-weight:700;">Misread from glare? Edit &amp; re-check:</div>
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:6px; margin-top:4px;">
        <input type="text" id="editBrand" value="${(d.detected_brand || "").replace(/"/g, "&quot;")}" placeholder="Brand" style="margin:0; padding:7px 9px; font-size:0.8rem;" />
        <input type="text" id="editProduct" value="${(d.detected_product || "").replace(/"/g, "&quot;")}" placeholder="Product" style="margin:0; padding:7px 9px; font-size:0.8rem;" />
      </div>
      <button type="button" class="btn btn-dark btn-sm" style="width:100%; margin-top:6px;" onclick="recheckMatch()">Re-check Registry Match</button>

      <div style="margin-top:10px; display:flex; gap:6px;">
        <input type="text" id="lotCodeInput" placeholder="Lot code (optional)" style="margin:0; padding:7px 10px; font-size:0.8rem;" />
        <button type="button" class="btn btn-dark btn-sm" onclick="verifyLot()">Verify Lot</button>
      </div>
      <div id="lotResult" style="font-size:0.78rem; margin-top:6px;"></div>
      ${currentUser?.role === "athlete" ? `<button class="btn btn-grad" style="margin-top:10px;" onclick="logLastScan()">+ Log to Today</button>` : ""}
    </div>`;
}

$("scanForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("scanError").classList.add("hidden");
  const frontRaw = $("frontImage").files[0];
  const ingRaw = $("ingImage").files[0];
  if (!frontRaw || !ingRaw) return;

  $("scanBtn").disabled = true;
  $("scanBtn").textContent = "Compressing & Scanning...";
  try {
    const [front, ing] = await Promise.all([compressImage(frontRaw), compressImage(ingRaw)]);
    const fd = new FormData();
    fd.append("front_image", front);
    fd.append("ingredients_image", ing);
    lastScanResult = await api("/scan", { method: "POST", body: fd });
    renderScanResult(lastScanResult);
  } catch (err) {
    $("scanError").textContent = err.message;
    $("scanError").classList.remove("hidden");
  } finally {
    $("scanBtn").disabled = false;
    $("scanBtn").textContent = "Scan Tub Now";
  }
});

async function recheckMatch() {
  if (!lastScanResult) return;
  const brand = ($("editBrand")?.value || "").trim();
  const product = ($("editProduct")?.value || "").trim();
  try {
    const updated = await api("/recheck", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        brand,
        product,
        flagged_terms: lastScanResult.flagged_terms || [],
        good_ingredients: lastScanResult.good_ingredients || [],
        has_proprietary_blend: lastScanResult.has_proprietary_blend || false,
      }),
    });
    lastScanResult = { ...lastScanResult, ...updated };
    renderScanResult(lastScanResult);
  } catch (err) {
    $("scanError").textContent = err.message;
    $("scanError").classList.remove("hidden");
  }
}

async function verifyLot() {
  if (!lastScanResult) return;
  const lotCode = ($("lotCodeInput")?.value || "").trim();
  if (!lotCode) {
    $("lotResult").innerHTML = `<span class="status-yellow">Enter a lot code first.</span>`;
    return;
  }
  const fd = new FormData();
  fd.append("brand", $("editBrand")?.value || lastScanResult.detected_brand || "");
  fd.append("product", $("editProduct")?.value || lastScanResult.detected_product || "");
  fd.append("lot_code", lotCode);
  try {
    const res = await api("/verify-lot", { method: "POST", body: fd });
    const cls = res.lot_verified ? "status-green" : "status-yellow";
    $("lotResult").innerHTML = `<span class="${cls}">${res.message || (res.lot_verified ? "Lot verified!" : "Lot not confirmed.")}</span>`;
  } catch (err) {
    $("lotResult").innerHTML = `<span class="status-red">${err.message}</span>`;
  }
}

async function logLastScan() {
  if (!lastScanResult) return;
  const d = lastScanResult;
  const est = d.nutrition_estimate || {};
  await api("/logs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      product_name: `${d.detected_brand || ""} ${d.detected_product || "Supplement"}`.trim(),
      caffeine_mg: est.caffeine_mg || 0,
      zinc_mg: est.zinc_mg || 0,
      protein_supp_g: est.protein_g || 0,
      score: d.screening_score?.score ?? 0,
      status: d.status,
      is_non_prescribed: true,
    }),
  });
  switchTab("tabDashboard");
  await loadLogs();
}

async function loadLogs() {
  try {
    const data = await api("/logs");
    const isCoach = data.role === "coach";
    const items = data.items || [];
    const greenCount = items.filter((i) => i.status === "GREEN").length;
    const redCount = items.filter((i) => i.status === "RED").length;

    if (isCoach) {
      $("heroKicker").textContent = redCount > 0 ? `${redCount} Flagged` : "All Clear";
      $("heroStat").textContent = `${items.length} Team Logs Today`;
      $("heroFootLeft").textContent = `Share Code: ${data.team_code}`;
    } else {
      $("heroKicker").textContent = redCount > 0 ? "Check Label" : "Locked In";
      $("heroStat").textContent = `${greenCount} Clean Logs Today`;
      $("heroFootLeft").textContent = `NSF Verified`;
    }

    const t = data.totals;
    const lim = data.thresholds;
    const box = (label, val, max, unit) => {
      const pct = max > 0 ? Math.min(100, Math.round((val / max) * 100)) : 0;
      return `
        <div class="stat-box">
          <div class="stat-label">${label}</div>
          <div class="stat-num">${Math.round(val)}<span style="font-size:0.75rem;color:var(--muted);">/${Math.round(max)}${unit}</span></div>
          <div class="bar"><div class="bar-fill" style="width:${pct}%"></div></div>
        </div>`;
    };
    $("statGrid").innerHTML = isCoach
      ? box("Team Logs", items.length, 20, "") + box("Flagged Red", redCount, Math.max(1, items.length), "")
      : box("Caffeine", t.caffeine_mg, lim.caffeine_mg, "mg") +
        box("Zinc", t.zinc_mg, lim.zinc_mg, "mg") +
        box("Protein", t.protein_supp_g, lim.protein_supp_g, "g") +
        box("Tubs", t.non_rx_count, lim.non_rx_count, "");

    if (data.over_limit && data.food_swaps?.length) {
      $("foodSwapBanner").classList.remove("hidden");
      $("foodSwapBanner").innerHTML = `<strong style="color:var(--yellow);">Limit Hit — Food Swaps:</strong> ${data.food_swaps.map((s) => `${s.food} (${s.cost})`).join(" • ")}`;
    } else {
      $("foodSwapBanner").classList.add("hidden");
    }

    if (!items.length) {
      $("boardList").innerHTML = `<div style="text-align:center;color:var(--muted);padding:20px;font-size:0.85rem;">No logs yet today. Tap <b>Scan</b> to check a tub.</div>`;
      return;
    }

    $("boardList").innerHTML = items.map((item) => {
      const cls = item.status === "GREEN" ? "status-green" : item.status === "RED" ? "status-red" : "status-yellow";
      const label = item.status === "GREEN" ? "Success" : item.status === "RED" ? "Flagged" : "Caution";
      const comments = (item.comments || [])
        .map((c) => `<div class="comment-item"><strong>${c.author}:</strong> ${c.body}</div>`)
        .join("");
      const coachInput = isCoach
        ? `<div class="comment-row">
             <input type="text" id="cmt-${item.id}" placeholder="Add coach note..." />
             <button class="btn btn-grad btn-sm" onclick="postComment(${item.id})">Send</button>
           </div>`
        : "";
      return `
        <div>
          <div class="board-row">
            <div class="board-left">
              <div class="board-icon">
                <svg viewBox="0 0 24 24"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
              </div>
              <div>
                <div class="board-name">${isCoach ? (item.athlete_name || "Athlete") : item.product_name}</div>
                <div class="board-date">${item.created_at}</div>
              </div>
            </div>
            <div class="board-mid">${isCoach ? item.product_name : `Score ${item.score}`}</div>
            <div class="board-status ${cls}">${label}</div>
          </div>
          ${comments}
          ${coachInput}
        </div>`;
    }).join("");
  } catch (e) {
    console.error(e);
  }
}

async function postComment(logId) {
  const input = $(`cmt-${logId}`);
  const body = (input.value || "").trim();
  if (!body) return;
  await api(`/logs/${logId}/comments`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ body }),
  });
  await loadLogs();
}

checkSession();