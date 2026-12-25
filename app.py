import os
import re
import json
import time
import base64
import sqlite3
from datetime import datetime
from difflib import SequenceMatcher
import requests
from flask import Flask, request, jsonify, send_from_directory
from lot_verifier import extract_lot_code_with_vision, verify_lot_against_nsf

app = Flask(__name__, static_folder="static")

BASE_DIR = os.path.dirname(__file__)
REGISTRY_PATH = os.path.join(BASE_DIR, "certified_registry.json")
DB_PATH = os.path.join(BASE_DIR, "avouch.db")
_REGISTRY_CACHE = None

# Active late-2026 models (deprecated 1.5, 2.0, and 2.5 aliases removed)
GEMINI_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
    "gemini-helium",
]

SPORT_THRESHOLDS = {
    "general": {"label": "General Athlete", "caffeine_mg": 200, "zinc_mg": 34, "protein_supp_g": 40, "non_rx_count": 2},
    "track": {"label": "Track / Cross Country", "caffeine_mg": 150, "zinc_mg": 34, "protein_supp_g": 30, "non_rx_count": 2},
    "football": {"label": "Football / Rugby", "caffeine_mg": 300, "zinc_mg": 40, "protein_supp_g": 60, "non_rx_count": 3},
    "basketball": {"label": "Basketball / Soccer", "caffeine_mg": 200, "zinc_mg": 34, "protein_supp_g": 45, "non_rx_count": 2},
    "swimming": {"label": "Swimming / Rowing", "caffeine_mg": 200, "zinc_mg": 34, "protein_supp_g": 50, "non_rx_count": 2},
    "wrestling": {"label": "Wrestling / Combat", "caffeine_mg": 150, "zinc_mg": 34, "protein_supp_g": 40, "non_rx_count": 1},
}

BUDGET_FOOD_SWAPS = {
    "energy": [
        {"food": "Apple + Peanut Butter", "cost": "~$0.75", "why": "Steady carbs + healthy fats, zero stimulant crash."},
        {"food": "Banana + Glass of Water", "cost": "~$0.30", "why": "Fast pre-practice glucose + potassium."},
        {"food": "Oatmeal Packet + Honey", "cost": "~$0.45", "why": "Long-lasting energy for heavy practices."},
    ],
    "protein": [
        {"food": "Chicken Breast + Rice", "cost": "~$2.00", "why": "30g+ complete protein, zero contamination risk."},
        {"food": "3 Hard-Boiled Eggs + Toast", "cost": "~$1.00", "why": "18g protein + B vitamins for recovery."},
        {"food": "Greek Yogurt Cup or Cottage Cheese", "cost": "~$1.25", "why": "15–20g protein, dorm-fridge friendly."},
    ],
    "vitamins": [
        {"food": "Orange or Apple", "cost": "~$0.50", "why": "Real Vitamin C, fiber, and hydration."},
        {"food": "Frozen Spinach + Eggs", "cost": "~$1.10", "why": "Iron, folate, zinc, and protein on a budget."},
        {"food": "Canned Tuna or Beans on Crackers", "cost": "~$1.20", "why": "Zinc, iron, and protein with no mystery blends."},
    ],
}

BANNED_TERMS = {
    "dmaa", "1,3-dimethylamylamine", "dmha", "octodrine", "ephedra", "ephedrine",
    "sarm", "ostarine", "mk-2866", "ligandrol", "lgd-4033", "rad-140", "testolone",
    "cardarine", "gw-501516", "andarine", "yk-11", "clenbuterol", "yohimbine",
    "synephrine", "higenamine", "oxilofrine", "b-methylphenethylamine", "bmpea",
}

INGREDIENT_INFO = {
    "creatine": "Supports short, high-intensity bursts & strength recovery.",
    "creatine monohydrate": "Gold-standard form for power and muscle energy.",
    "caffeine": "Boosts alertness; watch daily limits to avoid jitters/sleep loss.",
    "beta-alanine": "Buffers acid in muscles (causes harmless tingles).",
    "taurine": "Amino acid supporting hydration and cell volume.",
    "l-citrulline": "Supports blood flow and pump during training.",
    "citrulline": "Supports blood flow and pump during training.",
    "niacin": "Vitamin B3 for energy metabolism; high doses cause skin flush.",
    "vitamin b6": "Helps convert food to energy and supports nerves.",
    "vitamin b12": "Key for red blood cells and energy production.",
    "magnesium": "Aids muscle relaxation, sleep, and cramp prevention.",
    "sodium": "Primary electrolyte lost in sweat.",
    "potassium": "Works with sodium for hydration and nerve signals.",
    "calcium": "Bone strength and muscle contraction.",
    "whey": "Fast-digesting complete dairy protein.",
    "electrolytes": "Minerals that keep you hydrated during sweat sessions.",
}

GENERIC_NAMES = {
    "creatine", "whey", "protein", "electrolytes", "magnesium", "bcaa",
    "glutamine", "collagen", "pre-workout", "pre workout", "preworkout",
    "burn", "energy", "hydration", "greens", "recovery", "focus", "daily",
}


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date_str TEXT NOT NULL,
                product_name TEXT NOT NULL,
                caffeine_mg REAL DEFAULT 0,
                zinc_mg REAL DEFAULT 0,
                protein_supp_g REAL DEFAULT 0,
                is_non_prescribed INTEGER DEFAULT 1,
                score INTEGER DEFAULT 0,
                status TEXT DEFAULT 'YELLOW',
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_id INTEGER NOT NULL,
                author TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (log_id) REFERENCES logs(id) ON DELETE CASCADE
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        conn.commit()


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _get_item_name(item: dict) -> str:
    return item.get("name") or item.get("product") or item.get("product_name") or item.get("title") or ""


def load_registry() -> list:
    global _REGISTRY_CACHE
    if _REGISTRY_CACHE is not None:
        return _REGISTRY_CACHE
    if not os.path.exists(REGISTRY_PATH):
        _REGISTRY_CACHE = []
        return _REGISTRY_CACHE
    try:
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            _REGISTRY_CACHE = data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        _REGISTRY_CACHE = []
    return _REGISTRY_CACHE


def _extract_ingredient_set(text: str) -> set[str]:
    cleaned = (text or "").lower()
    if not cleaned:
        return set()
    tokens = set()
    for part in re.split(r"[,;\n/]+", cleaned):
        part = re.sub(r"\([^)]*\)", " ", part)
        part = re.sub(r"\b\d+(\.\d+)?\s*(mg|g|mcg|iu|ml|%)\b", " ", part)
        part = re.sub(r"[^a-z\s-]", " ", part)
        part = re.sub(r"\s+", " ", part).strip()
        if len(part) >= 3:
            tokens.add(part)
    return tokens


def get_recommendations(scanned_ingredients_text: str, exclude_brand: str = "", exclude_name: str = "", limit: int = 3) -> list:
    registry = load_registry()
    ex_brand = clean_text(exclude_brand)
    ex_name = clean_text(exclude_name)

    scanned_set = _extract_ingredient_set(scanned_ingredients_text)
    scanned_norm = clean_text(f"{exclude_name} {scanned_ingredients_text}")
    scanned_good = {term for term in INGREDIENT_INFO if term in scanned_norm}
    target_ings = scanned_set | scanned_good

    if not target_ings:
        return []

    scored = []
    for item in registry:
        name = _get_item_name(item)
        brand = item.get("brand", "")
        r_name = clean_text(name)
        r_brand = clean_text(brand)

        if ex_name and ex_name in r_name and (not ex_brand or ex_brand in r_brand):
            continue

        item_ing_list = item.get("ingredients") or []
        item_ing_text = ", ".join(str(i) for i in item_ing_list) if isinstance(item_ing_list, list) else str(item_ing_list)
        item_ing_clean = clean_text(item_ing_text)
        item_set = _extract_ingredient_set(item_ing_text)

        shared = {ing for ing in target_ings if ing in item_set or (len(ing) >= 4 and ing in item_ing_clean)}
        if shared:
            scored.append((len(shared), sorted(shared), item))

    scored.sort(key=lambda x: x[0], reverse=True)
    matches, seen_brands = [], set()
    for score, shared_ings, item in scored:
        brand = item.get("brand", "")
        if brand.lower() in seen_brands:
            continue
        seen_brands.add(brand.lower())
        matches.append({
            "brand": brand,
            "product_name": _get_item_name(item),
            "certifier": item.get("certifier") or item.get("cert") or "NSF Certified for Sport",
            "lots": item.get("lots") or [],
            "shared_ingredients": shared_ings[:5],
            "match_score": score,
        })
        if len(matches) >= limit:
            break
    return matches


def _get_available_flash_model(api_key: str) -> str | None:
    """Ask the API which generateContent flash model actually exists for this key."""
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": api_key},
            timeout=10,
        )
        if r.status_code != 200:
            return None
        models = r.json().get("models", [])
        for m in models:
            name = (m.get("name") or "").replace("models/", "")
            methods = m.get("supportedGenerationMethods") or []
            if (
                "generateContent" in methods
                and "flash" in name
                and "latest" not in name
                and "tts" not in name
                and "image" not in name
                and "live" not in name
            ):
                return name
    except Exception:
        pass
    return None


def analyze_labels_with_vision(front_bytes: bytes, front_mime: str, ing_bytes: bytes, ing_mime: str) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        app.logger.error("GEMINI_API_KEY environment variable is missing.")
        raise RuntimeError("Our label scanner is briefly unavailable. Please retry in a moment or check the photo lighting.")

    prompt = """You are reading two photos of a dietary supplement:
Image 1: Front label of the product.
Image 2: Supplement facts / ingredients panel.

Extract the information accurately into ONLY valid JSON (no markdown fences):
{
  "brand": "exact brand name from front label, or empty string",
  "product_name": "exact product name without flavor",
  "raw_front_text": "brief text visible on the front label",
  "ingredients": ["list", "of", "all", "visible", "ingredient", "names"],
  "has_proprietary_blend": true or false,
  "estimated_caffeine_mg": 0,
  "estimated_zinc_mg": 0,
  "estimated_protein_g": 0
}"""

    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": front_mime or "image/png", "data": base64.b64encode(front_bytes).decode("utf-8")}},
                {"inline_data": {"mime_type": ing_mime or "image/png", "data": base64.b64encode(ing_bytes).decode("utf-8")}},
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

    candidates = list(GEMINI_MODELS)
    discovered = _get_available_flash_model(api_key)
    if discovered and discovered not in candidates:
        candidates.insert(0, discovered)

    last_status = None
    for model_name in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        for attempt in range(2):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=22)
            except requests.RequestException as exc:
                app.logger.error("Network error calling %s: %s", model_name, exc)
                break
            if resp.status_code == 200:
                try:
                    raw_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
                    return json.loads(raw_text)
                except (KeyError, IndexError, ValueError, TypeError) as exc:
                    app.logger.error("Invalid JSON response from %s: %s", model_name, exc)
                    break
            last_status = resp.status_code
            if resp.status_code in (429, 503):
                time.sleep(1.0)
                continue
            break

    app.logger.error("All Gemini models failed. Last HTTP status: %s | Tried: %s", last_status, candidates)
    raise RuntimeError("Our label scanner is briefly unavailable. Please retry in a moment or check the photo lighting.")


def _similar(a: str, b: str) -> float:
    return 1.0 if a == b else (0.0 if not a or not b else SequenceMatcher(None, a, b).ratio())


def match_registry_structured(brand_in: str, product_in: str) -> dict | None:
    b_clean, p_clean = clean_text(brand_in), clean_text(product_in)
    if not p_clean and not b_clean:
        return None
    best_item, best_score = None, 0.0
    for item in load_registry():
        r_brand, r_name = clean_text(item.get("brand", "")), clean_text(_get_item_name(item))
        if not r_name:
            continue
        prod_sim = _similar(p_clean, r_name)
        if p_clean and (p_clean in r_name or r_name in p_clean):
            prod_sim = max(prod_sim, 0.88)
        brand_sim = _similar(b_clean, r_brand) if (b_clean and r_brand) else 0.0
        if b_clean and r_brand and (b_clean in r_brand or r_brand in b_clean):
            brand_sim = max(brand_sim, 0.90)
        is_generic = r_name in GENERIC_NAMES or len(r_name.split()) <= 1
        if r_brand and brand_sim < 0.78 and (is_generic or prod_sim < 0.92):
            continue
        combined = (prod_sim * 0.65) + (brand_sim * 0.35)
        if prod_sim >= 0.80 and combined > best_score:
            best_score, best_item = combined, item
    return best_item if best_score >= 0.78 else None


def find_terms(text: str, term_set) -> list:
    normalized = clean_text(text)
    return sorted([t.upper() for t in term_set if re.search(rf"\b{re.escape(t)}\b", normalized)])


def calculate_label_score(matched, bad_ingredients, good_ingredients, has_proprietary_blend) -> dict:
    if bad_ingredients:
        return {
            "score": 0,
            "tier": "HIGH RISK",
            "disclaimer": "Banned term(s) detected on visible label. Contamination risk is always higher in unverified products.",
        }
    score = 50 + (40 if matched else 0) + min(len(good_ingredients) * 2, 10) - (20 if has_proprietary_blend else 0)
    score = max(5, min(score, 95))
    tier = "LOW LABEL RISK" if score >= 85 else ("CAUTION — UNVERIFIED" if score >= 45 else "ELEVATED CAUTION")
    return {
        "score": score,
        "tier": tier,
        "disclaimer": (
            "Label screening score reflects visible text & registry status only. "
            "Contamination with undeclared substances is always a risk—especially with proprietary blends or uncertified tubs."
        ),
    }


def _safe_float(val, default=0.0) -> float:
    try:
        return float(val) if val not in (None, "") else default
    except (ValueError, TypeError):
        return default


def _safe_int(val, default=0) -> int:
    try:
        return int(float(val)) if val not in (None, "") else default
    except (ValueError, TypeError):
        return default


def get_active_thresholds() -> dict:
    with sqlite3.connect(DB_PATH) as conn:
        rows = dict(conn.execute("SELECT key, value FROM settings").fetchall())
    sport_key = rows.get("sport", "general")
    base = SPORT_THRESHOLDS.get(sport_key, SPORT_THRESHOLDS["general"]).copy()
    base["sport"] = sport_key
    for k in ("caffeine_mg", "zinc_mg", "protein_supp_g", "non_rx_count"):
        if k in rows:
            base[k] = _safe_float(rows[k], base[k])
    return base


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "registry_count": len(load_registry())})


@app.route("/scan", methods=["POST"])
def scan():
    front_file = request.files.get("front_image")
    ing_file = request.files.get("ingredients_image")
    if not front_file or not ing_file:
        return jsonify({"error": "Upload both the front label and ingredients photo."}), 400

    try:
        vision = analyze_labels_with_vision(
            front_file.read(), front_file.mimetype or "image/png",
            ing_file.read(), ing_file.mimetype or "image/png",
        )
    except Exception as exc:
        app.logger.error("Vision AI failed: %s", exc)
        return jsonify({
            "error": "Our label scanner is briefly unavailable. Please retry in a moment or check the photo lighting.",
            "retryable": True,
        }), 503

    brand = str(vision.get("brand") or "").strip()
    product = str(vision.get("product_name") or "").strip()
    ing_list = vision.get("ingredients") if isinstance(vision.get("ingredients"), list) else []
    ing_text = ", ".join(str(i) for i in ing_list)
    has_prop = bool(vision.get("has_proprietary_blend", False))

    bad_terms = find_terms(ing_text, BANNED_TERMS)
    good_terms = find_terms(ing_text, set(INGREDIENT_INFO.keys()))
    ingredient_details = [
        {"name": t, "status": "bad", "note": "Flagged / banned term — do not take."} for t in bad_terms
    ] + [
        {"name": t, "status": "good", "note": INGREDIENT_INFO.get(t.lower(), "Common sports ingredient.")} for t in good_terms
    ]

    matched = match_registry_structured(brand, product)
    screening_score = calculate_label_score(matched, bad_terms, good_terms, has_prop)
    recommendations = get_recommendations(ing_text, brand, product)

    today = datetime.now().strftime("%Y-%m-%d")
    est_caff = _safe_float(vision.get("estimated_caffeine_mg"))
    est_zinc = _safe_float(vision.get("estimated_zinc_mg"))
    est_prot = _safe_float(vision.get("estimated_protein_g"))

    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            """SELECT COALESCE(SUM(caffeine_mg), 0),
                      COALESCE(SUM(zinc_mg), 0),
                      COALESCE(SUM(protein_supp_g), 0),
                      COALESCE(SUM(CASE WHEN is_non_prescribed = 1 THEN 1 ELSE 0 END), 0)
               FROM logs WHERE date_str = ?""",
            (today,),
        ).fetchone()

    cur_caff, cur_zinc, cur_prot, cur_count = row
    thresholds = get_active_thresholds()
    exceeded = []
    if cur_caff + est_caff > thresholds["caffeine_mg"]:
        exceeded.append("caffeine")
    if cur_zinc + est_zinc > thresholds["zinc_mg"]:
        exceeded.append("zinc")
    if cur_prot + est_prot > thresholds["protein_supp_g"]:
        exceeded.append("protein")
    if cur_count + 1 > thresholds["non_rx_count"]:
        exceeded.append("non_rx_count")

    food_swap_triggered = len(exceeded) > 0
    food_swaps = []
    if food_swap_triggered:
        if "caffeine" in exceeded or est_caff > 0:
            food_swaps.extend(BUDGET_FOOD_SWAPS["energy"])
        if "protein" in exceeded or est_prot > 0:
            food_swaps.extend(BUDGET_FOOD_SWAPS["protein"])
        if "zinc" in exceeded or est_zinc > 0 or not food_swaps:
            food_swaps.extend(BUDGET_FOOD_SWAPS["vitamins"])
        recommendations = []
        food_swaps = food_swaps[:4]

    if bad_terms:
        status, headline, message = "RED", "SKIP THIS TUB", f"Flagged ingredient(s) found on {brand} {product}."
    elif food_swap_triggered:
        status, headline, message = (
            "YELLOW",
            "LIMIT REACHED — EAT REAL FOOD",
            f"Adding {brand} {product} pushes you past your daily limit ({', '.join(exceeded)}). Grab budget whole food instead.",
        )
    elif matched:
        status, headline, message = (
            "GREEN",
            "NSF VERIFIED MATCH",
            f"Matched {matched.get('brand', '')} {_get_item_name(matched)}. Snap the lot code to verify your exact tub.",
        )
    else:
        status, headline, message = (
            "YELLOW",
            "UNVERIFIED",
            f"No banned terms seen on {brand} {product}, but it's NOT in our certified registry. Contamination risk remains.",
        )

    return jsonify({
        "status": status,
        "headline": headline,
        "message": message,
        "detected_brand": brand,
        "detected_product": product,
        "certifier": matched.get("certifier") or matched.get("cert") if matched else None,
        "flagged_terms": bad_terms,
        "good_ingredients": good_terms,
        "ingredient_details": ingredient_details,
        "has_proprietary_blend": has_prop,
        "screening_score": screening_score,
        "recommendations": recommendations,
        "food_swap_triggered": food_swap_triggered,
        "exceeded_limits": exceeded,
        "food_swaps": food_swaps,
        "nutrition_estimate": {
            "caffeine_mg": est_caff,
            "zinc_mg": est_zinc,
            "protein_g": est_prot,
        },
    })


@app.route("/verify-lot", methods=["POST"])
def verify_lot():
    brand = (request.form.get("brand") or "").strip()
    product = (request.form.get("product") or "").strip()
    manual_lot = (request.form.get("lot_code") or "").strip()
    lot_file = request.files.get("lot_image")

    lot_code = manual_lot.upper()
    if not lot_code and lot_file:
        try:
            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            discovered = _get_available_flash_model(api_key) if api_key else None
            candidates = list(GEMINI_MODELS)
            if discovered and discovered not in candidates:
                candidates.insert(0, discovered)
            lot_code = extract_lot_code_with_vision(lot_file.read(), lot_file.mimetype or "image/jpeg", candidates)
        except Exception as exc:
            app.logger.error("Lot OCR failed: %s", exc)
            return jsonify({"error": "Could not read lot photo. Please type the lot code manually."}), 502

    if not lot_code:
        return jsonify({"error": "Provide a lot photo or type the lot code manually."}), 400

    try:
        matched = match_registry_structured(brand, product)
        cached_lots = matched.get("lots") if matched else None
        result = verify_lot_against_nsf(brand, product, lot_code, cached_lots)
        return jsonify(result)
    except Exception as exc:
        app.logger.error("Lot verification failed: %s", exc)
        return jsonify({
            "lot_verified": False,
            "message": f"Could not verify lot {lot_code} automatically. Please check NSF directly.",
            "verify_url": "https://www.nsfsport.com/certified-products/",
        })


@app.route("/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        with sqlite3.connect(DB_PATH) as conn:
            for k in ("sport", "caffeine_mg", "zinc_mg", "protein_supp_g", "non_rx_count"):
                if k in data and data[k] not in (None, ""):
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (k, str(data[k])),
                    )
            conn.commit()
    return jsonify({"thresholds": get_active_thresholds(), "sports": SPORT_THRESHOLDS})


@app.route("/logs", methods=["GET", "POST"])
def logs():
    today = datetime.now().strftime("%Y-%m-%d")
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        name = (d.get("product_name") or "").strip()
        if not name:
            return jsonify({"error": "Product name required."}), 400
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute(
                """INSERT INTO logs (date_str, product_name, caffeine_mg, zinc_mg, protein_supp_g, is_non_prescribed, score, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    today,
                    name,
                    _safe_float(d.get("caffeine_mg")),
                    _safe_float(d.get("zinc_mg")),
                    _safe_float(d.get("protein_supp_g")),
                    1 if d.get("is_non_prescribed", True) else 0,
                    _safe_int(d.get("score")),
                    str(d.get("status") or "YELLOW"),
                    datetime.now().strftime("%I:%M %p"),
                ),
            )
            conn.commit()

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM logs WHERE date_str = ? ORDER BY id DESC", (today,)).fetchall()
        items = []
        for r in rows:
            comments = [
                dict(c) for c in conn.execute(
                    "SELECT id, author, body, created_at FROM comments WHERE log_id = ? ORDER BY id ASC", (r["id"],)
                ).fetchall()
            ]
            item = dict(r)
            item["comments"] = comments
            items.append(item)

    totals = {
        "caffeine_mg": sum(i["caffeine_mg"] for i in items),
        "zinc_mg": sum(i["zinc_mg"] for i in items),
        "protein_supp_g": sum(i["protein_supp_g"] for i in items),
        "non_rx_count": sum(1 for i in items if i["is_non_prescribed"]),
    }
    thresholds = get_active_thresholds()
    over_limit = (
        totals["caffeine_mg"] > thresholds["caffeine_mg"]
        or totals["zinc_mg"] > thresholds["zinc_mg"]
        or totals["protein_supp_g"] > thresholds["protein_supp_g"]
        or totals["non_rx_count"] > thresholds["non_rx_count"]
    )
    food_swaps = []
    if over_limit:
        if totals["caffeine_mg"] > thresholds["caffeine_mg"]:
            food_swaps.extend(BUDGET_FOOD_SWAPS["energy"])
        if totals["protein_supp_g"] > thresholds["protein_supp_g"]:
            food_swaps.extend(BUDGET_FOOD_SWAPS["protein"])
        if totals["zinc_mg"] > thresholds["zinc_mg"] or not food_swaps:
            food_swaps.extend(BUDGET_FOOD_SWAPS["vitamins"])

    return jsonify({
        "date": today,
        "items": items,
        "totals": totals,
        "thresholds": thresholds,
        "over_limit": over_limit,
        "food_swaps": food_swaps[:6],
    })


@app.route("/logs/<int:log_id>", methods=["DELETE"])
def delete_log(log_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM comments WHERE log_id = ?", (log_id,))
        conn.execute("DELETE FROM logs WHERE id = ?", (log_id,))
        conn.commit()
    return jsonify({"ok": True})


@app.route("/logs/<int:log_id>/comments", methods=["POST"])
def add_comment(log_id: int):
    d = request.get_json(silent=True) or {}
    author = (d.get("author") or "Coach").strip()
    body = (d.get("body") or "").strip()
    if not body:
        return jsonify({"error": "Comment cannot be empty."}), 400
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO comments (log_id, author, body, created_at) VALUES (?, ?, ?, ?)",
            (log_id, author, body, datetime.now().strftime("%I:%M %p")),
        )
        conn.commit()
    return jsonify({"ok": True})


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)