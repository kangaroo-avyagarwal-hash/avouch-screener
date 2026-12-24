let certifiedList = [];

const els = {
  form: document.getElementById("scan-form"),
  productInput: document.getElementById("product-input"),
  ingredientsInput: document.getElementById("ingredients-input"),
  scanBtn: document.getElementById("scan-btn"),
  verdictCard: document.getElementById("verdict-card"),
  statusBadge: document.getElementById("status-badge"),
  verdictHeadline: document.getElementById("verdict-headline"),
  verdictMessage: document.getElementById("verdict-message"),
  tagRow: document.getElementById("tag-row"),
  lotsBox: document.getElementById("lots-box"),
  lotsList: document.getElementById("lots-list"),
  breakdownBox: document.getElementById("breakdown-box"),
  swapsBox: document.getElementById("swaps-box"),
  swapsList: document.getElementById("swaps-list"),
};

function getItemLabel(item) {
  const brand = (item.brand || "").trim();
  const name = (item.product_name || item.name || item.product || "").trim();
  return [brand, name].filter(Boolean).join(" ") || "Certified Product";
}

async function loadRegistry() {
  try {
    const res = await fetch("/registry");
    if (res.ok) {
      const data = await res.json();
      certifiedList = Array.isArray(data) ? data : [];
    }
  } catch (err) {
    console.warn("Could not preload registry:", err);
  }
}

function renderVerdict(data) {
  const status = (data.status || "YELLOW").toUpperCase();

  els.verdictCard.style.display = "block";
  els.statusBadge.className = "status-badge";
  if (status === "GREEN") {
    els.statusBadge.classList.add("badge-green");
    els.statusBadge.textContent = "Certified";
  } else if (status === "RED") {
    els.statusBadge.classList.add("badge-red");
    els.statusBadge.textContent = "High Risk";
  } else {
    els.statusBadge.classList.add("badge-yellow");
    els.statusBadge.textContent = "Unverified";
  }

  els.verdictHeadline.textContent = data.headline || status;
  els.verdictMessage.textContent = data.message || "";

  // Metadata tags
  els.tagRow.innerHTML = "";
  const tags = [];
  if (data.category) tags.push(`Category: ${data.category}`);
  if (data.certifier) tags.push(`Certifier: ${data.certifier}`);
  if (data.last_checked) tags.push(`Checked: ${data.last_checked}`);
  tags.forEach((t) => {
    const span = document.createElement("span");
    span.className = "tag";
    span.textContent = t;
    els.tagRow.appendChild(span);
  });

  // 1. Verified Lots
  const lots = Array.isArray(data.verified_lots) ? data.verified_lots : [];
  els.lotsList.innerHTML = "";
  if (lots.length > 0) {
    els.lotsBox.style.display = "block";
    lots.forEach((lot) => {
      const pill = document.createElement("span");
      pill.className = "lot-pill";
      pill.textContent = lot;
      els.lotsList.appendChild(pill);
    });
  } else {
    els.lotsBox.style.display = "none";
  }

  // 2. Yuka-Style Positives & Negatives Breakdown
  els.breakdownBox.innerHTML = "";

  const negatives = [];
  (data.flagged_terms || []).forEach((t) =>
    negatives.push({ icon: "⚠️", title: t, sub: "Flagged banned substance", dot: "dot-red" })
  );
  if (data.has_proprietary_blend) {
    negatives.push({ icon: "🔒", title: "Proprietary Blend", sub: "Exact ingredient amounts hidden", dot: "dot-yellow" });
  }
  if (status === "YELLOW") {
    negatives.push({ icon: "❓", title: "Not in Registry", sub: "No third-party certification match", dot: "dot-yellow" });
  }

  const positives = (data.good_ingredients || []).map((t) => ({
    icon: "⚡",
    title: t,
    sub: "Commonly recognized ingredient",
    dot: "dot-green",
  }));

  if (negatives.length > 0) {
    els.breakdownBox.innerHTML += `<div class="breakdown-title">Negatives</div>`;
    negatives.forEach((n) => {
      els.breakdownBox.innerHTML += `
        <div class="breakdown-row">
          <div class="breakdown-left">
            <div class="breakdown-icon">${n.icon}</div>
            <div><strong>${n.title}</strong><small>${n.sub}</small></div>
          </div>
          <div class="status-dot ${n.dot}"></div>
        </div>`;
    });
  }

  if (positives.length > 0) {
    els.breakdownBox.innerHTML += `<div class="breakdown-title">Positives</div>`;
    positives.forEach((p) => {
      els.breakdownBox.innerHTML += `
        <div class="breakdown-row">
          <div class="breakdown-left">
            <div class="breakdown-icon">${p.icon}</div>
            <div><strong>${p.title}</strong><small>${p.sub}</small></div>
          </div>
          <div class="status-dot ${p.dot}"></div>
        </div>`;
    });
  }

  // 3. Smart Category-Matched Recommendations
  const recs =
    Array.isArray(data.recommendations) && data.recommendations.length > 0
      ? data.recommendations
      : certifiedList.slice(0, 3);

  els.swapsList.innerHTML = "";
  if (status !== "GREEN" && recs.length > 0) {
    els.swapsBox.style.display = "block";
    recs.forEach((item) => {
      const label = getItemLabel(item);
      const certifier = item.cert || item.certifier || "Third-party certified";
      const row = document.createElement("div");
      row.className = "swap-item";
      row.innerHTML = `<div><strong>${label}</strong><small>${certifier}</small></div><span class="status-dot dot-green"></span>`;
      els.swapsList.appendChild(row);
    });
  } else {
    els.swapsBox.style.display = "none";
  }
}

els.form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const product_name = els.productInput.value.trim();
  const ingredients = els.ingredientsInput.value.trim();
  if (!product_name && !ingredients) return;

  els.scanBtn.disabled = true;
  els.scanBtn.textContent = "Scanning...";

  try {
    const res = await fetch("/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_name, ingredients }),
    });
    const data = await res.json();
    renderVerdict(data);
  } catch (err) {
    console.error(err);
    alert("Error connecting to server.");
  } finally {
    els.scanBtn.disabled = false;
    els.scanBtn.textContent = "Scan Supplement";
  }
});

loadRegistry();