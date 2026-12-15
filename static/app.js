async function scanFrontLabel() {
  const fileInput = document.getElementById("frontPhoto");
  const statusEl = document.getElementById("frontStatus");
  if (!fileInput.files.length) return;

  statusEl.textContent = "// SCANNING FRONT FACE OF TUB...";
  const formData = new FormData();
  formData.append("file", fileInput.files[0]);

  const res = await fetch("/api/identify-front", { method: "POST", body: formData });
  const data = await res.json();

  if (data.found) {
    document.getElementById("brandInput").value = data.brand;
    document.getElementById("productInput").value = data.product_name;
    statusEl.textContent = `// IDENTIFIED: ${data.brand} — ${data.product_name} (${data.cert})`;
  } else {
    statusEl.textContent = `// NOT IN CERTIFIED REGISTRY (OCR: "${data.raw_text}") — SCAN BACK PANEL`;
  }
}

async function runBrowserOCR() {
  const file = document.getElementById("labelPhoto").files[0];
  if (!file) return;
  const status = document.getElementById("ocrStatus");
  status.innerText = "// EXTRACTING LABEL TEXT...";
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch("/api/ocr", { method: "POST", body: formData });
  const data = await res.json();
  document.getElementById("ingredientsBox").value = data.text;
  status.innerText = "// PANEL EXTRACTED. QUICK-CHECK TEXT & RUN AUDIT.";
}

function makeEl(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

async function screenTub() {
  const brand = document.getElementById("brandInput").value;
  const product_name = document.getElementById("productInput").value;
  const raw_ingredients_text = document.getElementById("ingredientsBox").value;
  if (!raw_ingredients_text.trim() && !product_name.trim()) return;

  const res = await fetch("/api/screen", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ brand, product_name, raw_ingredients_text })
  });
  const data = await res.json();
  const item = data.result;

  const box = document.getElementById("resultBox");
  box.innerHTML = "";

  const report = makeEl("div", "report");

  const stamp = makeEl("div", "stamp-bar " + item.compliance_status);
  stamp.appendChild(makeEl("span", "", item.compliance_status.replaceAll("_", " ")));
  const subTag = makeEl("span", "", "AUDIT COMPLETE");
  subTag.style.fontFamily = "ui-monospace, monospace";
  subTag.style.fontSize = "0.8rem";
  stamp.appendChild(subTag);
  report.appendChild(stamp);

  const body = makeEl("div", "report-body");
  body.appendChild(makeEl("div", "prod-head", item.brand + " — " + item.product_name));

  const metrics = makeEl("div", "metrics");
  const metricPairs = [
    ["3rd-Party Batch Cert", item.third_party_cert],
    ["Caffeine Load", item.caffeine_display || (item.caffeine_mg + " mg / serving")],
    ["Proprietary Blend", item.has_proprietary_blend === "True" ? "YES (UNDISCLOSED)" : "NO (TRANSPARENT)"]
  ];
  for (const [k, v] of metricPairs) {
    const m = makeEl("div", "metric");
    m.appendChild(makeEl("div", "metric-k", k));
    m.appendChild(makeEl("div", "metric-v", v));
    metrics.appendChild(m);
  }
  body.appendChild(metrics);

  if (item.flagged_substances !== "None" || item.caution_notes !== "None") {
    const flagBox = makeEl("div", "flag-box");
    flagBox.appendChild(makeEl("strong", "", "FLAGGED COMPOUNDS: "));
    flagBox.appendChild(document.createTextNode(item.flagged_substances));
    flagBox.appendChild(document.createElement("br"));
    flagBox.appendChild(makeEl("strong", "", "AUDIT NOTES: "));
    flagBox.appendChild(document.createTextNode(item.caution_notes));
    body.appendChild(flagBox);
  }

  if (item.compliance_status !== "GOLD_CERTIFIED" && item.clean_swaps && item.clean_swaps.length > 0) {
    const swapsWrap = makeEl("div", "swaps-wrap");
    swapsWrap.appendChild(makeEl("div", "swaps-title", "Verified Clean Swaps (Matched Active Profile)"));
    for (const s of item.clean_swaps) {
      const row = makeEl("div", "swap-item");
      const left = makeEl("div");
      left.appendChild(makeEl("strong", "", s.brand + " — " + s.product_name));
      left.appendChild(document.createElement("br"));
      const sub = makeEl("span", "", "Shared actives: " + s.shared_ingredients);
      sub.style.fontSize = "0.8rem";
      sub.style.color = "#5C5B57";
      left.appendChild(sub);
      row.appendChild(left);
      row.appendChild(makeEl("div", "swap-pill", s.cert + " // " + s.match_percent + "%"));
      swapsWrap.appendChild(row);
    }
    body.appendChild(swapsWrap);
  }

  report.appendChild(body);
  box.appendChild(report);
}