const RING_CIRCUMFERENCE = 345.58;

const els = {
  tabs: document.querySelectorAll(".tab-btn"),
  panels: document.querySelectorAll(".panel"),
  frontFile: document.getElementById("front-file"),
  ingFile: document.getElementById("ing-file"),
  frontName: document.getElementById("front-name"),
  ingName: document.getElementById("ing-name"),
  dzFront: document.getElementById("dz-front"),
  dzIng: document.getElementById("dz-ing"),
  scanBtn: document.getElementById("scan-btn"),
  errorBanner: document.getElementById("error-banner"),
  verdictCard: document.getElementById("verdict-card"),
  ringFg: document.getElementById("ring-fg"),
  ringNum: document.getElementById("ring-num"),
  verdictBadge: document.getElementById("verdict-badge"),
  verdictHeadline: document.getElementById("verdict-headline"),
  verdictAction: document.getElementById("verdict-action"),
  tagRow: document.getElementById("tag-row"),
  swapsBox: document.getElementById("swaps-box"),
  swapsList: document.getElementById("swaps-list"),
  verdictDisclaimer: document.getElementById("verdict-disclaimer"),
  shareBtn: document.getElementById("share-btn"),
  ageGroup: document.getElementById("age-group"),
  logName: document.getElementById("log-name"),
  logCaff: document.getElementById("log-caff"),
  logZinc: document.getElementById("log-zinc"),
  addLogBtn: document.getElementById("add-log-btn"),
  logList: document.getElementById("log-list"),
  caffTotal: document.getElementById("caff-total"),
  zincTotal: document.getElementById("zinc-total"),
  caffLimit: document.getElementById("caff-limit"),
  zincLimit: document.getElementById("zinc-limit"),
  caffBox: document.getElementById("caff-box"),
  zincBox: document.getElementById("zinc-box"),
  overWarning: document.getElementById("over-warning"),
};

let certifiedList = [];

function getItemLabel(item) {
  const brand = item.brand || "";
  const productName =
    item.name || item.product || item.product_name || item.title || "";
  return [brand, productName].filter(Boolean).join(" ").trim() || "Certified Product";
}

fetch("/registry")
  .then((r) => (r.ok ? r.json() : []))
  .then((list) => { certifiedList = Array.isArray(list) ? list : []; })
  .catch(() => { certifiedList = []; });

els.tabs.forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    els.tabs.forEach((b) => b.classList.remove("active"));
    els.panels.forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${target}`).classList.add("active");
  });
});

function bindDropzone(inputEl, nameEl, dzEl) {
  inputEl.addEventListener("change", () => {
    const file = inputEl.files[0];
    dzEl.classList.toggle("has-file", Boolean(file));
    nameEl.textContent = file ? file.name : "Tap to upload";
  });
}
bindDropzone(els.frontFile, els.frontName, els.dzFront);
bindDropzone(els.ingFile, els.ingName, els.dzIng);

function showError(msg) {
  els.errorBanner.textContent = msg;
  els.errorBanner.style.display = "block";
}
function clearError() {
  els.errorBanner.style.display = "none";
}

function animateScore(target, color) {
  els.ringFg.style.stroke = color;
  const offset = RING_CIRCUMFERENCE - (target / 100) * RING_CIRCUMFERENCE;
  requestAnimationFrame(() => {
    els.ringFg.style.strokeDashoffset = offset;
  });

  const start = performance.now();
  const duration = 750;
  function tick(now) {
    const progress = Math.min((now - start) / duration, 1);
    els.ringNum.textContent = Math.round(progress * target);
    if (progress < 1) requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}

async function runScan() {
  clearError();
  const front = els.frontFile.files[0];
  const ing = els.ingFile.files[0];
  if (!front || !ing) {
    showError("Upload both photos first.");
    return;
  }

  els.scanBtn.disabled = true;
  els.scanBtn.textContent = "Scanning...";
  els.verdictCard.style.display = "none";
  els.ringFg.style.strokeDashoffset = RING_CIRCUMFERENCE;

  const form = new FormData();
  form.append("front_image", front);
  form.append("ingredients_image", ing);

  try {
    let res = await fetch("/scan", { method: "POST", body: form });
    if (res.status === 503) {
      els.scanBtn.textContent = "Server busy, retrying...";
      await new Promise((r) => setTimeout(r, 2000));
      res = await fetch("/scan", { method: "POST", body: form });
    }
    const raw = await res.text();
    let data;
    try {
      data = JSON.parse(raw);
    } catch {
      throw new Error(`Server returned HTTP ${res.status} (timeout or restart). Try again in 10 seconds.`);
    }
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    renderVerdict(data);
  } catch (err) {
    showError(err.message || "Scan failed.");
  } finally {
    els.scanBtn.disabled = false;
    els.scanBtn.textContent = "Check This Tub";
  }
}

function renderVerdict(data) {
  const status = (data.status || "YELLOW").toUpperCase();
  const colorClass = status === "GREEN" ? "green" : status === "RED" ? "red" : "yellow";
  const ringColor =
    status === "GREEN" ? "var(--green)" : status === "RED" ? "var(--red)" : "var(--yellow)";
  const score = data.screening_score ? Number(data.screening_score.score) || 0 : 0;

  els.verdictCard.className = `verdict-card ${colorClass}`;
  els.verdictCard.style.display = "block";

  if (status === "GREEN") {
    els.verdictBadge.textContent = data.certifier || "CERTIFIED";
    els.verdictHeadline.textContent = "Good to Verify";
    els.verdictAction.textContent =
      data.message || "Next step: Confirm your exact lot number on the certifier site.";
  } else if (status === "RED") {
    els.verdictBadge.textContent = "DO NOT TAKE";
    els.verdictHeadline.textContent = "Skip This Tub";
    els.verdictAction.textContent =
      data.message || "Next step: Flagged ingredient found. Show this to your athletic trainer.";
  } else {
    els.verdictBadge.textContent = "UNVERIFIED";
    els.verdictHeadline.textContent = "Ask Your Trainer";
    els.verdictAction.textContent =
      data.message || "Next step: Hold off until cleared — or pick a certified swap below.";
  }

  animateScore(score, ringColor);

  els.tagRow.innerHTML = "";
  (data.flagged_terms || []).forEach((t) => {
    const span = document.createElement("span");
    span.className = "tag bad";
    span.textContent = `✕ ${t}`;
    els.tagRow.appendChild(span);
  });
  (data.good_ingredients || []).forEach((t) => {
    const span = document.createElement("span");
    span.className = "tag good";
    span.textContent = `✓ ${t}`;
    els.tagRow.appendChild(span);
  });
  if (data.has_proprietary_blend) {
    const span = document.createElement("span");
    span.className = "tag bad";
    span.textContent = "⚠ Hidden Blend";
    els.tagRow.appendChild(span);
  }

  els.swapsList.innerHTML = "";
  const recs = Array.isArray(data.recommendations) ? data.recommendations : [];
  if (status !== "GREEN" && recs.length > 0) {
    els.swapsBox.style.display = "block";
    recs.forEach((item) => {
      const label = getItemLabel(item);
      const certifier = item.certifier || "NSF Certified for Sport";
      const shared =
        Array.isArray(item.shared_ingredients) && item.shared_ingredients.length > 0
          ? ` • Matches: ${item.shared_ingredients.join(", ")}`
          : "";
      const row = document.createElement("div");
      row.className = "swap-item";
      row.innerHTML = `<div><strong>${label}</strong><small>${certifier}${shared}</small></div><span>✓</span>`;
      els.swapsList.appendChild(row);
    });
  } else {
    els.swapsBox.style.display = "none";
  }

  if (data.screening_score && data.screening_score.disclaimer) {
    els.verdictDisclaimer.textContent = data.screening_score.disclaimer;
  }
}

els.scanBtn.addEventListener("click", runScan);

els.shareBtn.addEventListener("click", () => {
  const text = [
    `Avouch Scan: ${els.verdictHeadline.textContent} (${els.ringNum.textContent}/100)`,
    els.verdictAction.textContent,
    "Can you clear this for me?",
  ].join("\n");
  navigator.clipboard.writeText(text).then(() => alert("Copied! Send to your trainer."));
});

const STORAGE_KEY = "avouch_logs";
const getLogs = () => {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]"); }
  catch { return []; }
};
const saveLogs = (logs) => localStorage.setItem(STORAGE_KEY, JSON.stringify(logs));

function renderLogs() {
  const logs = getLogs();
  const age = els.ageGroup.value;
  const cLim = age === "teen" ? 100 : 400;
  const zLim = age === "teen" ? 34 : 40;
  els.caffLimit.textContent = cLim;
  els.zincLimit.textContent = zLim;

  let cTotal = 0;
  let zTotal = 0;
  els.logList.innerHTML = "";

  logs.forEach((entry, idx) => {
    cTotal += entry.caff;
    zTotal += entry.zinc;
    const row = document.createElement("div");
    row.className = "log-item";
    row.innerHTML = `<div><strong>${entry.name}</strong><div style="color:var(--muted);font-size:0.76rem">${entry.caff} mg caff • ${entry.zinc} mg zinc</div></div>`;
    const del = document.createElement("button");
    del.className = "del-btn";
    del.textContent = "✕";
    del.addEventListener("click", () => {
      const next = getLogs();
      next.splice(idx, 1);
      saveLogs(next);
      renderLogs();
    });
    row.appendChild(del);
    els.logList.appendChild(row);
  });

  els.caffTotal.textContent = cTotal;
  els.zincTotal.textContent = zTotal;
  els.caffBox.classList.toggle("over", cTotal > cLim);
  els.zincBox.classList.toggle("over", zTotal > zLim);
  els.overWarning.style.display = cTotal > cLim || zTotal > zLim ? "block" : "none";
  els.overWarning.textContent = "Over daily limit — ease up and check with your trainer.";
}

els.addLogBtn.addEventListener("click", () => {
  const name = els.logName.value.trim();
  if (!name) return;
  const logs = getLogs();
  logs.push({ name, caff: Number(els.logCaff.value) || 0, zinc: Number(els.logZinc.value) || 0 });
  saveLogs(logs);
  els.logName.value = "";
  els.logCaff.value = 0;
  els.logZinc.value = 0;
  renderLogs();
});

els.ageGroup.addEventListener("change", renderLogs);
renderLogs();