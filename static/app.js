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
  resultBox: document.getElementById("result-box"),
  resPill: document.getElementById("res-pill"),
  resTitle: document.getElementById("res-title"),
  resMsg: document.getElementById("res-msg"),
  resScoreBox: document.getElementById("res-score-box"),
  resScoreLabel: document.getElementById("res-score-label"),
  resScoreVal: document.getElementById("res-score-val"),
  resScoreBar: document.getElementById("res-score-bar"),
  resScoreNote: document.getElementById("res-score-note"),
  resMeta: document.getElementById("res-meta"),
  resTags: document.getElementById("res-tags"),
  resBlend: document.getElementById("res-blend"),
  lotNote: document.getElementById("lot-note"),
  shareBtn: document.getElementById("share-btn"),
  ageGroup: document.getElementById("age-group"),
  logName: document.getElementById("log-name"),
  logCaff: document.getElementById("log-caff"),
  logZinc: document.getElementById("log-zinc"),
  logDoc: document.getElementById("log-doc"),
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

// Tab switching
els.tabs.forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.tab;
    els.tabs.forEach((b) => b.classList.remove("active"));
    els.panels.forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${target}`).classList.add("active");
  });
});

// File upload labels
function bindDropzone(inputEl, nameEl, dzEl) {
  inputEl.addEventListener("change", () => {
    const file = inputEl.files[0];
    if (file) {
      dzEl.classList.add("has-file");
      nameEl.textContent = file.name;
    } else {
      dzEl.classList.remove("has-file");
      nameEl.textContent = "Tap to upload";
    }
  });
}

bindDropzone(els.frontFile, els.frontName, els.dzFront);
bindDropzone(els.ingFile, els.ingName, els.dzIng);

function showError(message) {
  els.errorBanner.textContent = message;
  els.errorBanner.style.display = "block";
}

function clearError() {
  els.errorBanner.textContent = "";
  els.errorBanner.style.display = "none";
}

// Run scan against Flask /scan endpoint
async function runScan() {
  clearError();
  const front = els.frontFile.files[0];
  const ing = els.ingFile.files[0];

  if (!front || !ing) {
    showError("Please upload both the front of the tub and the ingredient list photo.");
    return;
  }

  els.scanBtn.disabled = true;
  els.scanBtn.textContent = "Scanning label...";
  els.resultBox.style.display = "none";

  const form = new FormData();
  form.append("front_image", front);
  form.append("ingredients_image", ing);

  try {
    const res = await fetch("/scan", { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || `Server returned HTTP ${res.status}`);
    }
    renderResult(data);
  } catch (err) {
    showError(err.message || "Scan failed. Please try again.");
  } finally {
    els.scanBtn.disabled = false;
    els.scanBtn.textContent = "Scan Supplement";
  }
}

function renderResult(data) {
  const status = (data.status || "YELLOW").toUpperCase();
  const colorClass = status === "GREEN" ? "green" : status === "RED" ? "red" : "yellow";

  els.resultBox.className = `result-box ${colorClass}`;
  els.resultBox.style.display = "block";

  const headlineMap = {
    GREEN: "Certified",
    RED: "Banned ingredient found",
    YELLOW: "Not verified, ask your trainer",
  };

  els.resPill.textContent = status;
  els.resTitle.textContent = headlineMap[status] || data.headline || "Result";
  els.resMsg.textContent = data.message || "";

  // Label Screening Score bar
  if (data.screening_score) {
    const sc = data.screening_score;
    els.resScoreBox.style.display = "block";
    els.resScoreLabel.textContent = `${sc.label} — ${sc.tier}`;
    els.resScoreVal.textContent = `${sc.score} / 100`;
    els.resScoreBar.style.width = `${sc.score}%`;
    els.resScoreBar.style.background =
      sc.score >= 85 ? "var(--accent)" : sc.score >= 45 ? "var(--warn)" : "var(--danger)";
    els.resScoreNote.textContent = sc.disclaimer || "";
  } else {
    els.resScoreBox.style.display = "none";
  }

  const today = new Date().toLocaleDateString();
  const certText = data.certifier ? ` • Certifier: ${data.certifier}` : "";
  els.resMeta.textContent = `Last checked: ${data.last_checked || today}${certText}`;

  // Bad (flagged) and good (standard) ingredient tags
  els.resTags.innerHTML = "";
  (data.flagged_terms || []).forEach((term) => {
    const tag = document.createElement("span");
    tag.className = "tag danger";
    tag.textContent = `Banned / Flag: ${term}`;
    els.resTags.appendChild(tag);
  });
  (data.good_ingredients || []).forEach((term) => {
    const tag = document.createElement("span");
    tag.className = "tag good";
    tag.textContent = `Standard: ${term}`;
    els.resTags.appendChild(tag);
  });

  const hasBlend =
    Boolean(data.has_proprietary_blend) ||
    JSON.stringify(data).toLowerCase().includes("proprietary") ||
    JSON.stringify(data).toLowerCase().includes("matrix");
  els.resBlend.style.display = hasBlend ? "block" : "none";
}

function shareWithTrainer() {
  const lot = els.lotNote.value.trim() || "Not entered";
  const title = els.resTitle.textContent;
  const msg = els.resMsg.textContent;
  const text = [
    "Hey Coach/Trainer — can you check this supplement for me?",
    `Result on Avouch: ${title}`,
    `Details: ${msg}`,
    `Lot / Date: ${lot}`,
    `Checked: ${new Date().toLocaleDateString()}`,
  ].join("\n");

  navigator.clipboard.writeText(text).then(() => {
    alert("Copied! Paste it into a text or email to your athletic trainer.");
  });
}

els.scanBtn.addEventListener("click", runScan);
els.shareBtn.addEventListener("click", shareWithTrainer);

// Intake tracker (localStorage)
const STORAGE_KEY = "avouch_logs";

function getLogs() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
  } catch {
    return [];
  }
}

function saveLogs(logs) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(logs));
}

function addLog() {
  const name = els.logName.value.trim();
  if (!name) {
    alert("Enter a product name.");
    return;
  }

  const logs = getLogs();
  logs.push({
    name,
    caff: Number(els.logCaff.value) || 0,
    zinc: Number(els.logZinc.value) || 0,
    doc: els.logDoc.checked,
  });
  saveLogs(logs);

  els.logName.value = "";
  els.logCaff.value = 0;
  els.logZinc.value = 0;
  els.logDoc.checked = false;
  renderLogs();
}

function removeLog(index) {
  const logs = getLogs();
  logs.splice(index, 1);
  saveLogs(logs);
  renderLogs();
}

function renderLogs() {
  const logs = getLogs();
  const age = els.ageGroup.value;
  const caffLim = age === "teen" ? 100 : 400;
  const zincLim = age === "teen" ? 34 : 40;

  els.caffLimit.textContent = caffLim;
  els.zincLimit.textContent = zincLim;

  let totalC = 0;
  let totalZ = 0;
  els.logList.innerHTML = "";

  logs.forEach((entry, idx) => {
    totalC += entry.caff;
    totalZ += entry.zinc;

    const row = document.createElement("div");
    row.className = "log-item";

    const info = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = entry.name;
    info.appendChild(strong);

    if (entry.doc) {
      const note = document.createElement("span");
      note.style.color = "var(--accent)";
      note.style.fontSize = "0.75rem";
      note.textContent = " (Doctor recommended)";
      info.appendChild(note);
    }

    const sub = document.createElement("div");
    sub.style.color = "var(--muted)";
    sub.style.fontSize = "0.8rem";
    sub.textContent = `${entry.caff} mg caffeine • ${entry.zinc} mg zinc`;
    info.appendChild(sub);

    const delBtn = document.createElement("button");
    delBtn.className = "del-btn";
    delBtn.textContent = "Remove";
    delBtn.addEventListener("click", () => removeLog(idx));

    row.appendChild(info);
    row.appendChild(delBtn);
    els.logList.appendChild(row);
  });

  els.caffTotal.textContent = totalC;
  els.zincTotal.textContent = totalZ;
  els.caffBox.classList.toggle("over", totalC > caffLim);
  els.zincBox.classList.toggle("over", totalZ > zincLim);

  if (totalC > caffLim || totalZ > zincLim) {
    const names = logs.map((l) => l.name).join(", ");
    els.overWarning.style.display = "block";
    els.overWarning.textContent = `Over the general limit from: ${names}. Check with your athletic trainer or doctor.`;
  } else {
    els.overWarning.style.display = "none";
  }
}

els.addLogBtn.addEventListener("click", addLog);
els.ageGroup.addEventListener("change", renderLogs);
renderLogs();