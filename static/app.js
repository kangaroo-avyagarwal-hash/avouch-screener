let currentUser = null;
let authMode = "login";
let lastScanResult = null;
let lastScanPhotos = null;
let lastScanPhotoUrl = null;
let trainerPoll = null;
const $ = (id) => document.getElementById(id);
const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[ch]));

function setAuthMode(mode) {
  authMode = mode;
  $("tabLogin").className = mode === "login" ? "btn btn-grad" : "btn btn-dark";
  $("tabSignup").className = mode === "signup" ? "btn btn-grad" : "btn btn-dark";
  $("authName").classList.toggle("hidden", mode === "login");
  $("authRole").classList.toggle("hidden", mode === "login");
  $("authSubmitBtn").textContent = mode === "login" ? "Log In" : "Create Account";
  $("athleteSetupFields").classList.toggle("hidden", mode !== "signup" || $("authRole").value !== "athlete");
  $("authError").classList.add("hidden");
  toggleTeamCode();
}

function toggleTeamCode() {
  const show = authMode === "signup" && $("authRole").value === "athlete";
  $("authTeamCode").classList.toggle("hidden", !show);
  $("athleteSetupFields").classList.toggle("hidden", !show);
  $("signupAge").required = show;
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
      await loadTrainerReviews();
      if (trainerPoll) clearInterval(trainerPoll);
      trainerPoll = setInterval(loadTrainerReviews, 30000);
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
    if (payload.role === "athlete") {
      payload.age_years = Number($("signupAge").value);
      payload.allergies = $("signupAllergies").value.trim();
    }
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
    await loadTrainerReviews();
    if (trainerPoll) clearInterval(trainerPoll);
    trainerPoll = setInterval(loadTrainerReviews, 30000);
  } catch (err) {
    $("authError").textContent = err.message;
    $("authError").classList.remove("hidden");
  }
});

async function logout() {
  if (trainerPoll) clearInterval(trainerPoll);
  trainerPoll = null;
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
    $("ageYears").value = data.thresholds.age_years || "";
    $("allergiesText").value = data.profile?.allergies_text || "";
    $("ageLimitNote").classList.toggle("hidden", !data.thresholds.age_required);
    $("sportSelect").classList.toggle("hidden", currentUser?.role === "coach");
    renderFoodGuide(data.food_alternatives || {});
  } catch {}
}

async function saveAge() {
  const age = Number($("ageYears").value);
  if (!Number.isInteger(age) || age < 1 || age > 100) return;
  await api("/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ age_years: age }),
  });
  await loadLogs();
}

async function saveAllergies() {
  await api("/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ allergies: $("allergiesText").value.trim() }),
  });
}

function renderFoodGuide(data) {
  const low = data.low_risk || [];
  const watch = data.watch || [];
  $("foodGuide").innerHTML = `
    <strong class="status-green">Low-risk whole foods</strong>
    ${low.map((item) => `<div class="food-row"><b>${escapeHTML(item.food)}</b><div class="small-note">${escapeHTML(item.why)}</div><div class="small-note">Allergy notes: ${escapeHTML(item.allergy_notes)}</div></div>`).join("")}
    <strong class="status-yellow" style="display:block;margin-top:10px;">Foods to watch</strong>
    ${watch.map((item) => `<div class="food-row"><b>${escapeHTML(item.food)}</b><div class="small-note">${escapeHTML(item.why)}</div><div class="small-note">Allergy notes: ${escapeHTML(item.allergy_notes)}</div></div>`).join("")}`;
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
  const verified = typeof d.verified === "boolean" ? d.verified : d.status === "GREEN";
  const statusClass = verified ? "status-green" : d.status === "RED" ? "status-red" : "status-yellow";
  const registry = d.registry_match;
  const scoreInfo = d.screening_score || {};
  const score = Math.max(0, Math.min(100, Number(scoreInfo.score) || 0));
  const scoreColor = score >= 80 ? "#4ade80" : score >= 50 ? "#fbbf24" : "#f87171";
  const profileAllergies = d.profile_allergies || [];
  const allergyAlerts = d.allergy_alerts || [];
  const allergyHtml = allergyAlerts.length
    ? `<div class="allergy-callout danger"><span>!</span><div><b>PERSONAL ALLERGEN MATCH</b><small>${escapeHTML(allergyAlerts.join(", "))} matched visible label text. Check with your care team before use.</small></div></div>`
    : d.label_readable === false && profileAllergies.length
      ? `<div class="allergy-callout muted"><span>!</span><div><b>ALLERGY CHECK INCOMPLETE</b><small>The label wasn’t clear enough to check for ${escapeHTML(profileAllergies.join(", "))}.</small></div></div>`
    : profileAllergies.length
      ? `<div class="allergy-callout clear"><span>✓</span><div><b>NO SAVED ALLERGEN MATCH</b><small>Checked this label for ${escapeHTML(profileAllergies.join(", "))}.</small></div></div>`
      : `<div class="allergy-callout muted"><span>i</span><div><b>PERSONAL ALLERGY CHECK</b><small>Add allergies in your player profile to personalize this scan.</small></div></div>`;
  const scoreDetails = d.ingredient_details || [];
  const labelRows = (items, good, empty) => items.length ? items.slice(0, 3).map((item) => `<div class="label-detail-row"><span class="detail-dot ${good ? "good" : "bad"}">${good ? "✓" : "!"}</span><span><b>${escapeHTML(item.name)}</b><small>${escapeHTML(item.note)}</small></span></div>`).join("") : `<div class="detail-empty">${empty}</div>`;
  const negatives = scoreDetails.filter((item) => ["bad", "caution"].includes(item.status));
  const positives = scoreDetails.filter((item) => item.status === "good");
  const dailyTotals = d.daily_totals || {};
  const dailyBar = (label, amount, max) => { const pct = max > 0 ? Math.min(100, Math.round((Number(amount) || 0) / max * 100)) : 0; return `<div class="nutrient-line"><div><b>${label}</b><strong>${Math.round((Number(amount) || 0) * 10) / 10} <small>/ ${max || "—"} mg</small></strong></div><div class="nutrient-track"><i style="width:${pct}%;background:${pct >= 100 ? "#ff626b" : pct >= 75 ? "#ffd34e" : "#43dfaa"}"></i></div></div>`; };
  const factors = scoreInfo.factors || [];
  const factorHtml = factors.map((factor) => {
    const points = Number(factor.points) || 0;
    const tone = points > 0 ? "positive" : points < 0 ? "negative" : "neutral";
    return `<div class="score-factor"><span class="factor-points ${tone}">${points > 0 ? "+" : ""}${points}</span><div><b>${escapeHTML(factor.label)}</b><small>${escapeHTML(factor.reason)}</small></div></div>`;
  }).join("");
  const alternatives = (d.recommendations || []).slice(0, 3);
  const alternativesHtml = alternatives.length ? alternatives.map((item, index) => {
    const similar = (item.shared_ingredients || []).slice(0, 3).join(", ") || "Similar supplement type";
    const certName = item.certifier || "Certification registry";
    const certLower = certName.toLowerCase();
    const officialUrl = certLower.includes("nsf") ? "https://www.nsfsport.com/certified-products/" : certLower.includes("bscg") ? "https://www.bscg.org/certified-drug-free-database" : "https://sport.wetestyoutrust.com/supplement-search";
    return `<article class="simple-alt verified-alt"><span class="alt-number">0${index + 1}</span><div class="alt-main"><b>${escapeHTML(item.brand)} ${escapeHTML(item.product_name)}</b><span class="cert-chip">${escapeHTML(certName)} certified</span><small class="similar-line">Similar: ${escapeHTML(similar)}</small></div><a href="${officialUrl}" target="_blank" rel="noopener noreferrer" aria-label="Open ${escapeHTML(certName)} official listing">&rarr;</a></article>`;
  }).join("") : `<p class="simple-empty">No close registry alternatives were found for this label.</p>`;
  const homemade = (d.homemade_alternatives || []).slice(0, 3);
  const homemadeHtml = homemade.map((item, index) => `<article class="simple-alt homemade-alt"><span class="alt-number">0${index + 1}</span><div class="alt-main"><span class="homemade-tag">MAKE AT HOME</span><b>${escapeHTML(item.name)}</b><small class="recipe-ingredients">${escapeHTML(item.ingredients)}</small><details><summary>Why it works + allergy notes</summary><small>${escapeHTML(item.why)} ${escapeHTML(item.allergy_notes)}</small></details></div></article>`).join("");
  const certHtml = registry ? `<div class="simple-cert">Registry record: ${escapeHTML(registry.certifier)} | Checked ${escapeHTML(registry.last_checked)}${registry.official_url ? ` | <a href="${escapeHTML(registry.official_url)}" target="_blank" rel="noopener noreferrer">Official listing</a>` : ""}</div>` : "";
  const reviewHtml = d.trainer_share_url ? `<div class="simple-extra"><b>Trainer review link</b><input id="trainerShareLink" readonly value="${escapeHTML(d.trainer_share_url)}"/><button type="button" class="btn btn-dark btn-sm" onclick="copyTrainerLink()">Copy link</button></div>` : currentUser?.role === "athlete" ? `<button type="button" class="btn btn-dark btn-sm" style="margin-top:8px;" onclick="createTrainerLink()">Ask my trainer</button>` : "";
  $("scanResult").classList.remove("hidden");
  $("scanResult").innerHTML = `
    <div class="card simple-result ${statusClass}" style="margin:0;">
      <div class="product-summary">${lastScanPhotoUrl ? `<img class="product-photo" src="${escapeHTML(lastScanPhotoUrl)}" alt="Scanned front label"/>` : ""}<div class="product-summary-main"><div class="simple-verdict-top"><span class="verified-badge ${verified ? "yes" : "no"}"><span class="verdict-mark">${verified ? "&#10003;" : "!"}</span><span>${verified ? "VERIFIED" : "NOT VERIFIED"}<small>${verified ? "Exact registry match" : "Trainer check recommended"}</small></span></span><span class="simple-product">${escapeHTML(`${d.detected_brand || ""} ${d.detected_product || ""}`.trim())}</span></div><p class="simple-message">${escapeHTML(d.message)}</p>${certHtml}</div></div>
      <section class="score-panel"><div class="score-overview"><div class="score-ring" style="--score:${score}%;--score-color:${scoreColor}"><span>${score}<small>%</small></span></div><div><b>LABEL SAFETY SCORE</b><strong>${escapeHTML(scoreInfo.tier || "SCREENING ESTIMATE")}</strong><small>Based on the visible label and registry match</small></div></div>
        <div class="score-meter" role="img" aria-label="Label safety score ${score} percent"><span style="width:${score}%;background:${scoreColor}"></span></div>
        <details class="score-breakdown"><summary>Why this score?</summary><div class="score-factors">${factorHtml}</div></details>
        <p class="score-disclaimer">${escapeHTML(scoreInfo.disclaimer || "This label score is a screening estimate, not a safety guarantee.")}</p>
      </section>
      ${allergyHtml}
      <section class="simple-section nutrient-section"><div class="section-heading"><span class="section-icon nutrient-icon">↗</span><div><h3>TODAY’S TOTALS</h3><p class="simple-section-note">Includes this planned serving</p></div></div>${d.has_proprietary_blend ? `<div class="detail-empty">This label hides exact amounts, so we can’t total the caffeine or zinc.</div>` : `${dailyBar("Caffeine", dailyTotals.caffeine_mg, d.thresholds?.caffeine_mg)}${dailyBar("Zinc", dailyTotals.zinc_mg, d.thresholds?.zinc_mg)}`}</section>
      <section class="simple-section ingredient-section"><h3>LABEL BREAKDOWN</h3><div class="breakdown-columns"><div><div class="breakdown-title negative-title">WATCH OUT</div>${labelRows(negatives, false, "No flagged ingredients found on the visible label.")}</div><div><div class="breakdown-title positive-title">GOOD SIGNALS</div>${labelRows(positives, true, "No recognized positives identified.")}</div></div></section>
      ${d.intake_warning ? `<div class="simple-warning">${escapeHTML(d.intake_warning)}${d.over_limit_products?.length ? ` | Products: ${escapeHTML(d.over_limit_products.join(", "))}` : ""}</div>` : ""}
      ${d.proprietary_blend_warning ? `<div class="simple-warning">${escapeHTML(d.proprietary_blend_warning)}</div>` : ""}
      <section class="simple-section alternatives-section"><div class="section-heading"><span class="section-icon verified-icon">&#10003;</span><div><h3>VERIFIED ALTERNATIVES</h3><p class="simple-section-note">${alternatives.length} of 3 found · similar label ingredients</p></div></div>${alternativesHtml}</section>
      <section class="simple-section homemade-section"><div class="section-heading"><span class="section-icon homemade-icon">+</span><div><h3>HOMEMADE OPTIONS</h3><p class="simple-section-note">Three simple food-based swaps</p></div></div>${homemadeHtml}</section>
      <section class="simple-section lot-section"><div class="section-heading"><span class="section-icon lot-icon">#</span><div><h3>LOT CODE CHECK</h3><p class="simple-section-note">Verify this exact batch</p></div></div><div class="lot-entry"><input type="text" id="lotCodeInput" placeholder="Enter lot / batch code" style="margin:0;"/><button type="button" class="btn btn-grad" onclick="verifyLot()">Check</button></div><label class="lot-photo-label">Or add a photo of the lot code<input type="file" id="lotImageInput" accept="image/jpeg,image/png,image/webp" capture="environment"/></label><div id="lotResult" class="lot-result"></div></section>
      <details class="simple-more"><summary>More scan options</summary>${reviewHtml}${currentUser?.role === "athlete" ? `<label class="small-note doctor-check"><input type="checkbox" id="doctorRecommended"/> My doctor recommended this</label><button class="btn btn-grad" style="margin-top:8px;" onclick="logLastScan()">Save scan to today</button>` : ""}<details><summary>Ingredient notes</summary>${(d.ingredient_details || []).map((item) => `<div class="ingredient-row"><b>${escapeHTML(item.name)}</b><div class="ingredient-note">${escapeHTML(item.note)}</div></div>`).join("")}</details><details><summary>Correct a misread product name</summary><div class="edit-product-row"><input type="text" id="editBrand" value="${escapeHTML(d.detected_brand)}" placeholder="Brand"/><input type="text" id="editProduct" value="${escapeHTML(d.detected_product)}" placeholder="Product"/></div><button type="button" class="btn btn-dark btn-sm" onclick="recheckMatch()">Re-check match</button></details></details>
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
    lastScanPhotos = { front, ing };
    if (lastScanPhotoUrl) URL.revokeObjectURL(lastScanPhotoUrl);
    lastScanPhotoUrl = URL.createObjectURL(front);
    const fd = new FormData();
    fd.append("front_image", front);
    fd.append("ingredients_image", ing);
    fd.append("servings", $("scanServings").value || "1");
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
        label_readable: lastScanResult.label_readable !== false,
        flagged_terms: lastScanResult.flagged_terms || [],
        risk_terms: lastScanResult.risk_terms || [],
        good_ingredients: lastScanResult.good_ingredients || [],
        has_proprietary_blend: lastScanResult.has_proprietary_blend || false,
        allergy_alerts: lastScanResult.allergy_alerts || [],
      }),
    });
    const prior = lastScanResult;
    lastScanResult = prior.food_swap_triggered
      ? { ...prior, ...updated, status: prior.status, headline: prior.headline, message: prior.message }
      : { ...prior, ...updated };
    renderScanResult(lastScanResult);
  } catch (err) {
    $("scanError").textContent = err.message;
    $("scanError").classList.remove("hidden");
  }
}

async function verifyLot() {
  if (!lastScanResult) return;
  const lotCode = ($("lotCodeInput")?.value || "").trim();
  const lotPhoto = $("lotImageInput")?.files?.[0];
  if (!lotCode && !lotPhoto) {
    $("lotResult").innerHTML = `<span class="status-yellow">Enter a lot code first.</span>`;
    return;
  }
  const fd = new FormData();
  fd.append("brand", $("editBrand")?.value || lastScanResult.detected_brand || "");
  fd.append("product", $("editProduct")?.value || lastScanResult.detected_product || "");
  fd.append("lot_code", lotCode);
  if (lotPhoto) fd.append("lot_image", lotPhoto);
  try {
    const res = await api("/verify-lot", { method: "POST", body: fd });
    const cls = res.lot_verified ? "status-green" : "status-yellow";
    const sourceLinks = [
      ["NSF", res.nsf_verify_url],
      ["Informed Sport", res.informed_sport_verify_url],
      ["BSCG", res.bscg_verify_url],
      ["Open official listing", res.verify_url],
    ].filter(([, url]) => url);
    const linksHTML = sourceLinks.map(([label, url]) =>
      ` <a href="${escapeHTML(url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(label)}</a>`
    ).join(" · ");
    $("lotResult").innerHTML = `<span class="${cls}">${escapeHTML(res.message || (res.lot_verified ? "Lot verified!" : "Lot not confirmed."))}</span>${linksHTML}`;
  } catch (err) {
    $("lotResult").innerHTML = `<span class="status-red">${escapeHTML(err.message)}</span>`;
  }
}

async function logLastScan() {
  if (!lastScanResult) return;
  const d = lastScanResult;
  const est = d.nutrition_estimate || {};
  const form = new FormData();
  form.append("product_name", `${d.detected_brand || ""} ${d.detected_product || "Supplement"}`.trim());
  form.append("caffeine_mg", est.caffeine_mg || 0);
  form.append("zinc_mg", est.zinc_mg || 0);
  form.append("protein_supp_g", est.protein_g || 0);
  form.append("servings", d.servings || $("scanServings").value || 1);
  form.append("score", d.screening_score?.score ?? 0);
  form.append("status", d.status);
  form.append("is_non_prescribed", "true");
  form.append("doctor_recommended", $("doctorRecommended")?.checked ? "true" : "false");
  if (lastScanPhotos?.front) form.append("product_image", lastScanPhotos.front);
  await api("/logs", { method: "POST", body: form });
  switchTab("tabDashboard");
  await loadLogs();
}

async function copyTrainerLink() {
  const link = $("trainerShareLink")?.value;
  if (!link) return;
  try { await navigator.clipboard.writeText(link); }
  catch { $("trainerShareLink").select(); document.execCommand("copy"); }
}

async function createTrainerLink() {
  if (!lastScanResult) return;
  try {
    const result = await api("/trainer-reviews", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        product_name: `${lastScanResult.detected_brand || ""} ${lastScanResult.detected_product || "Supplement"}`.trim(),
        verdict: lastScanResult.headline,
        certifier: lastScanResult.certifier || "",
      }),
    });
    lastScanResult.trainer_share_url = result.share_url;
    renderScanResult(lastScanResult);
    await loadTrainerReviews();
  } catch (error) {
    $("scanError").textContent = error.message;
    $("scanError").classList.remove("hidden");
  }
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
      $("heroFootLeft").textContent = `Age-based general limits`;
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
      $("foodSwapBanner").innerHTML = `<strong style="color:var(--yellow);">Over the general limit</strong><div>${escapeHTML((data.over_limit_products || []).join(", ") || "Review today's supplement log.")}</div><div class="small-note">${data.food_swaps.map((s) => `${escapeHTML(s.food)} (${escapeHTML(s.cost)})`).join(" · ")}</div>`;
    } else {
      $("foodSwapBanner").classList.add("hidden");
    }
    renderFoodGuide(data.food_alternatives || {});

    if (!items.length) {
      $("boardList").innerHTML = `<div style="text-align:center;color:var(--muted);padding:20px;font-size:0.85rem;">No logs yet today. Tap <b>Scan</b> to check a tub.</div>`;
      return;
    }

    $("boardList").innerHTML = items.map((item) => {
      const cls = item.status === "GREEN" ? "status-green" : item.status === "RED" ? "status-red" : "status-yellow";
      const label = item.status === "GREEN" ? "Success" : item.status === "RED" ? "Flagged" : "Caution";
      const comments = (item.comments || [])
        .map((c) => `<div class="comment-item"><strong>${escapeHTML(c.author)}:</strong> ${escapeHTML(c.body)}</div>`)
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
                <div class="board-name">${escapeHTML(isCoach ? (item.athlete_name || "Athlete") : item.product_name)}</div>
                ${item.has_photo ? `<img src="/logs/${item.id}/photo" alt="Scanned supplement" style="width:48px;height:48px;object-fit:cover;border-radius:8px;margin-top:4px;"/>` : ""}
                <div class="board-date">${escapeHTML(item.created_at)}</div>
                ${item.doctor_recommended ? `<div class="small-note status-green">Doctor recommended</div>` : ""}
              </div>
            </div>
            <div class="board-mid">${isCoach ? escapeHTML(item.product_name) : `Score ${escapeHTML(item.score)}`}</div>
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

async function loadTrainerReviews() {
  const card = $("trainerReviewCard");
  if (!card || currentUser?.role !== "coach") {
    if (card) card.classList.add("hidden");
    return;
  }
  try {
    const data = await api("/trainer-reviews");
    const items = data.items || [];
    card.classList.toggle("hidden", items.length === 0);
    card.querySelector("div").textContent = `Trainer review requests · ${data.pending || 0} pending`;
    $("trainerReviewList").innerHTML = items.map((item) => `
      <div class="food-row">
        <b>${escapeHTML(item.athlete_name)} · ${escapeHTML(item.product_name)}</b>
        <div class="small-note">${escapeHTML(item.verdict)}${item.certifier ? ` · ${escapeHTML(item.certifier)}` : ""} · ${escapeHTML(item.created_at)}</div>
        ${item.question ? `<div style="margin-top:5px;">${escapeHTML(item.question)}</div>` : `<div class="small-note">Waiting for the athlete’s question.</div>`}
        ${item.lot_code ? `<div>Lot: ${escapeHTML(item.lot_code)} ${item.lot_photo_at ? `· Photo date ${escapeHTML(item.lot_photo_at)}` : ""}</div>` : ""}
        ${item.has_lot_photo ? `<img src="/trainer-reviews/${item.id}/lot-photo" alt="Lot photo" style="width:100%;max-height:220px;object-fit:contain;margin-top:6px;border-radius:8px;"/>` : ""}
        ${item.answer ? `<div class="status-green" style="margin-top:6px;">Answer: ${escapeHTML(item.answer)}</div>` : `<textarea id="trainer-answer-${item.id}" placeholder="Reply to athlete" style="width:100%;margin-top:6px;"></textarea><button class="btn btn-dark btn-sm" onclick="answerTrainerReview(${item.id})">Send answer</button>`}
      </div>`).join("");
  } catch (error) {
    console.error(error);
  }
}

async function answerTrainerReview(reviewId) {
  const answer = ($(`trainer-answer-${reviewId}`)?.value || "").trim();
  if (!answer) return;
  await api(`/trainer-reviews/${reviewId}/answer`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ answer }),
  });
  await loadTrainerReviews();
}

checkSession();
