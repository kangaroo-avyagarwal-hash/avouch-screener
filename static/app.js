let currentUser = null;
let authMode = "login";
let lastScanResult = null;

const $ = (id) => document.getElementById(id);

function setAuthMode(mode) {
  authMode = mode;
  $("tabLogin").classList.toggle("active", mode === "login");
  $("tabSignup").classList.toggle("active", mode === "signup");
  $("fieldName").classList.toggle("hidden", mode === "login");
  $("fieldRole").classList.toggle("hidden", mode === "login");
  $("authSubmitBtn").textContent = mode === "login" ? "Log In" : "Create Account";
  $("authError").classList.add("hidden");
  toggleTeamCodeField();
}

function toggleTeamCodeField() {
  const show = authMode === "signup" && $("authRole").value === "athlete";
  $("fieldTeamCode").classList.toggle("hidden", !show);
}

function showAuthError(msg) {
  const el = $("authError");
  el.textContent = msg;
  el.classList.remove("hidden");
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

function renderHeader() {
  const box = $("topBadges");
  if (!currentUser) {
    box.innerHTML = `<span class="pill pill-green">LIVE DB</span>`;
    return;
  }
  const roleClass = currentUser.role === "coach" ? "pill-yellow" : "pill-green";
  box.innerHTML = `
    <span class="pill ${roleClass}">${currentUser.role}</span>
    <span class="pill pill-code" title="Click to copy team code" onclick="copyCode('${currentUser.team_code}')">CODE: ${currentUser.team_code}</span>
    <button class="btn btn-secondary btn-sm" onclick="logout()">Out</button>
  `;
}

function copyCode(code) {
  navigator.clipboard?.writeText(code);
  alert(`Copied Team Code: ${code}`);
}

async function checkSession() {
  try {
    const data = await api("/auth/me");
    currentUser = data.user;
    if (currentUser) {
      $("authView").classList.add("hidden");
      $("appView").classList.remove("hidden");
      renderHeader();
      await loadSettings();
      await loadLogs();
    } else {
      $("authView").classList.remove("hidden");
      $("appView").classList.add("hidden");
      renderHeader();
    }
  } catch (e) {
    $("authView").classList.remove("hidden");
    $("appView").classList.add("hidden");
  }
}

$("authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("authError").classList.add("hidden");
  const payload = {
    email: $("authEmail").value.trim(),
    password: $("authPassword").value,
  };
  if (authMode === "signup") {
    payload.name = $("authName").value.trim();
    payload.role = $("authRole").value;
    payload.team_code = $("authTeamCode").value.trim().toUpperCase();
  }
  try {
    const endpoint = authMode === "login" ? "/auth/login" : "/auth/signup";
    const data = await api(endpoint, {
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
    showAuthError(err.message);
  }
});

async function logout() {
  await api("/auth/logout", { method: "POST" }).catch(() => {});
  currentUser = null;
  $("authView").classList.remove("hidden");
  $("appView").classList.add("hidden");
  renderHeader();
}

/* UPLOAD PREVIEW */
$("frontImage").addEventListener("change", (e) => {
  const f = e.target.files[0];
  $("frontTile").classList.toggle("has-file", !!f);
  $("frontLabelName").textContent = f ? f.name : "Tap to capture/upload";
});
$("ingImage").addEventListener("change", (e) => {
  const f = e.target.files[0];
  $("ingTile").classList.toggle("has-file", !!f);
  $("ingLabelName").textContent = f ? f.name : "Tap to capture/upload";
});

/* SETTINGS & SPORT SELECT */
async function loadSettings() {
  try {
    const data = await api("/settings");
    const sel = $("sportSelect");
    sel.innerHTML = Object.entries(data.sports)
      .map(([k, v]) => `<option value="${k}" ${k === data.thresholds.sport ? "selected" : ""}>${v.label}</option>`)
      .join("");
    sel.classList.toggle("hidden", currentUser?.role === "coach");
  } catch (_) {}
}

async function saveSport() {
  const sport = $("sportSelect").value;
  await api("/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sport }),
  });
  await loadLogs();
}

/* SCANNER */
$("scanForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("scanError").classList.add("hidden");
  const front = $("frontImage").files[0];
  const ing = $("ingImage").files[0];
  if (!front || !ing) return;

  const btn = $("scanBtn");
  btn.disabled = true;
  btn.textContent = "Scanning...";
  $("scanStatusPill").textContent = "ANALYZING";

  try {
    const fd = new FormData();
    fd.append("front_image", front);
    fd.append("ingredients_image", ing);
    const data = await api("/scan", { method: "POST", body: fd });
    lastScanResult = data;
    renderScanResult(data);
    $("scanStatusPill").textContent = data.status;
  } catch (err) {
    $("scanError").textContent = err.message;
    $("scanError").classList.remove("hidden");
    $("scanStatusPill").textContent = "ERROR";
  } finally {
    btn.disabled = false;
    btn.textContent = "Scan Tub Now";
  }
});

function renderScanResult(d) {
  const box = $("scanResult");
  box.classList.remove("hidden");
  const score = d.screening_score?.score ?? 0;
  const colorVar = d.status === "GREEN" ? "var(--green)" : d.status === "RED" ? "var(--red)" : "var(--yellow)";

  const flaggedHtml = (d.flagged_terms || [])
    .map((t) => `<span class="chip chip-bad">⚠ ${t}</span>`).join("");
  const goodHtml = (d.good_ingredients || [])
    .map((t) => `<span class="chip chip-good">${t}</span>`).join("");

  const swapsHtml = (d.food_swaps || []).length
    ? `<div style="margin-top:8px; font-size:0.78rem;">
         <strong>Food Swaps:</strong>
         ${d.food_swaps.map((s) => `<div style="margin-top:3px;">• <b>${s.food}</b> (${s.cost}) — ${s.why}</div>`).join("")}
       </div>`
    : "";

  const logBtnHtml = currentUser?.role === "athlete"
    ? `<button class="btn btn-primary" style="margin-top:10px;" onclick="logLastScan()">+ Log To Today's Scoreboard</button>`
    : "";

  box.innerHTML = `
    <div class="verdict ${d.status}">
      <div class="verdict-top">
        <div>
          <div style="font-size:0.72rem; font-weight:800; color:${colorVar}; letter-spacing:0.08em;">${d.headline}</div>
          <div style="font-size:1rem; font-weight:900;">${d.detected_brand || ""} ${d.detected_product || "Supplement"}</div>
        </div>
        <div class="verdict-score" style="color:${colorVar};">${score}</div>
      </div>
      <div style="font-size:0.82rem;">${d.message}</div>
      <div class="chip-list">${flaggedHtml}${goodHtml}</div>
      ${swapsHtml}
      ${logBtnHtml}
    </div>
  `;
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
  await loadLogs();
}

/* SCOREBOARD & LOGS */
async function loadLogs() {
  try {
    const data = await api("/logs");
    const isCoach = data.role === "coach";
    $("hudTitle").textContent = isCoach ? "Team Roster Activity (Today)" : "Today's Intake Scoreboard";
    $("logTitle").textContent = isCoach ? `Team Feed • Code ${data.team_code}` : `My Private Log • ${data.date}`;

    const t = data.totals;
    const lim = data.thresholds;
    const statCard = (label, val, max, unit) => {
      const pct = max > 0 ? Math.min(100, Math.round((val / max) * 100)) : 0;
      const barColor = pct >= 100 ? "var(--red)" : pct >= 75 ? "var(--yellow)" : "var(--green)";
      return `
        <div class="stat-box">
          <div class="stat-label">${label}</div>
          <div class="stat-val" style="color:${barColor};">${Math.round(val)}<span style="font-size:0.75rem;color:var(--muted);">${unit}</span></div>
          <div class="stat-cap">Cap: ${Math.round(max)}${unit}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:${barColor};"></div></div>
        </div>
      `;
    };

    $("hudGrid").innerHTML = isCoach
      ? `
        <div class="stat-box"><div class="stat-label">Team Code</div><div class="stat-val" style="color:var(--accent);font-family:monospace;">${data.team_code}</div><div class="stat-cap">Share with athletes</div></div>
        <div class="stat-box"><div class="stat-label">Logs Today</div><div class="stat-val">${data.items.length}</div><div class="stat-cap">Active entries</div></div>
        <div class="stat-box"><div class="stat-label">Flagged Red</div><div class="stat-val" style="color:var(--red);">${data.items.filter(i => i.status === 'RED').length}</div><div class="stat-cap">Review ASAP</div></div>
        <div class="stat-box"><div class="stat-label">NSF Green</div><div class="stat-val" style="color:var(--green);">${data.items.filter(i => i.status === 'GREEN').length}</div><div class="stat-cap">Verified tubs</div></div>
      `
      : [
          statCard("Caffeine", t.caffeine_mg, lim.caffeine_mg, "mg"),
          statCard("Zinc", t.zinc_mg, lim.zinc_mg, "mg"),
          statCard("Protein Supp", t.protein_supp_g, lim.protein_supp_g, "g"),
          statCard("Supplements", t.non_rx_count, lim.non_rx_count, " tubs"),
        ].join("");

    const swapBanner = $("foodSwapBanner");
    if (data.over_limit && data.food_swaps?.length) {
      swapBanner.classList.remove("hidden");
      swapBanner.innerHTML = `<div class="verdict YELLOW"><strong>DAILY LIMIT HIT — EAT REAL FOOD:</strong> ${data.food_swaps.map(s => `${s.food} (${s.cost})`).join(" • ")}</div>`;
    } else {
      swapBanner.classList.add("hidden");
    }

    const list = $("logList");
    if (!data.items.length) {
      list.innerHTML = `<div style="font-size:0.82rem;color:var(--muted);padding:6px 0;">No logs yet today.</div>`;
      return;
    }

    list.innerHTML = data.items.map((item) => {
      const badgeClass = item.status === "GREEN" ? "pill-green" : item.status === "RED" ? "pill-red" : "pill-yellow";
      const commentsHtml = (item.comments || [])
        .map((c) => `<div class="comment-item"><strong>${c.author}</strong> <span style="color:var(--muted);">(${c.created_at})</span>: ${c.body}</div>`)
        .join("");

      const coachForm = isCoach
        ? `<div class="comment-form">
             <input type="text" id="cmt-${item.id}" placeholder="Post coach note..." />
             <button class="btn btn-primary btn-sm" style="width:auto;" onclick="postComment(${item.id})">Send</button>
           </div>`
        : "";

      return `
        <div class="log-item">
          <div class="log-head">
            <div>
              <span class="pill ${badgeClass}">${item.status} • ${item.score}</span>
              <strong style="margin-left:6px;">${item.product_name}</strong>
            </div>
            <button class="btn btn-danger" onclick="deleteLog(${item.id})">Del</button>
          </div>
          <div class="log-meta">
            ${isCoach ? `<b>${item.athlete_name || "Athlete"}</b> • ` : ""}${item.created_at} • Caff: ${item.caffeine_mg}mg • Prot: ${item.protein_supp_g}g • Zinc: ${item.zinc_mg}mg
          </div>
          <div class="comment-box">
            ${commentsHtml || `<div style="font-size:0.72rem;color:var(--muted);">No coach comments yet.</div>`}
            ${coachForm}
          </div>
        </div>
      `;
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

async function deleteLog(logId) {
  await api(`/logs/${logId}`, { method: "DELETE" });
  await loadLogs();
}

checkSession();