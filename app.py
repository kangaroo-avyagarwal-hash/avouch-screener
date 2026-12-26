import os
import re
import json
import time
import base64
import secrets
import string
from datetime import datetime
from difflib import SequenceMatcher
from functools import wraps
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, request, jsonify, send_from_directory, session
from werkzeug.security import generate_password_hash, check_password_hash
from lot_verifier import extract_lot_code_with_vision, verify_lot_against_nsf

app = Flask(__name__, static_folder="static")
app.secret_key = os.getenv("SECRET_KEY", "dev-secret-change-in-render")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

BASE_DIR = os.path.dirname(__file__)
REGISTRY_PATH = os.path.join(BASE_DIR, "certified_registry.json")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
_REGISTRY_CACHE = None
_BRANDS_CACHE = None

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

RECOMMENDATION_KEYWORDS = {
    "whey", "isolate", "casein", "protein", "plant", "vegan", "mass", "gainer",
    "creatine", "pre-workout", "preworkout", "energy", "caffeine", "bcaa", "eaa",
    "amino", "glutamine", "hydration", "electrolyte", "electrolytes", "collagen",
    "greens", "multivitamin", "vitamin", "omega", "fish oil", "magnesium", "zinc",
    "recovery", "focus", "sleep", "carb", "beta-alanine", "citrulline", "burn",
}

GENERIC_NAMES = {
    "creatine", "creatine monohydrate", "whey", "whey protein", "whey protein isolate",
    "protein", "protein powder", "electrolytes", "magnesium", "bcaa", "bcaas",
    "glutamine", "collagen", "pre-workout", "pre workout", "preworkout",
    "burn", "energy", "hydration", "greens", "recovery", "focus", "daily",
    "multivitamin", "omega 3", "fish oil", "vitamin d", "vitamin c", "zinc",
}

# Common brand abbreviations / aliases seen on front labels
BRAND_ALIASES = {
    "on": "optimum nutrition",
    "o n": "optimum nutrition",
    "bsn": "bio engineered supplements and nutrition",
    "dymatize nutrition": "dymatize",
    "live momentous": "momentous",
    "gnc pro performance": "gnc",
    "muscle pharm": "musclepharm",
    "cellucor c4": "cellucor",
    "klean athlete": "klean athlete",
}

# Filler words stripped before token-overlap product comparison
FILLER_TOKENS = {
    "the", "and", "of", "for", "with", "100", "percent", "powder", "drink", "mix",
    "formula", "series", "edition", "original", "classic", "new", "natural",
    "naturally", "flavored", "flavor", "unflavored", "chocolate", "vanilla",
    "strawberry", "double", "rich", "extreme", "milk", "cream", "cookies",
    "berry", "lemon", "lime", "orange", "fruit", "punch", "mango", "grape",
    "lb", "lbs", "kg", "g", "oz", "servings", "serving", "tub", "jar", "bottle",
    "dietary", "supplement", "supplements", "nutrition", "sports", "performance",
}


def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def _generate_team_code(length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    with get_db() as conn:
        with conn.cursor() as cur:
            for _ in range(20):
                code = "".join(secrets.choice(alphabet) for _ in range(length))
                cur.execute("SELECT 1 FROM users WHERE team_code = %s", (code,))
                if not cur.fetchone():
                    return code
    return "".join(secrets.choice(alphabet) for _ in range(length))


def init_db():
    if not DATABASE_URL:
        app.logger.warning("Skipping init_db: DATABASE_URL is not set.")
        return
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('athlete', 'coach')),
                    team_code TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS logs (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                    team_code TEXT,
                    date_str TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    caffeine_mg DOUBLE PRECISION DEFAULT 0,
                    zinc_mg DOUBLE PRECISION DEFAULT 0,
                    protein_supp_g DOUBLE PRECISION DEFAULT 0,
                    is_non_prescribed INTEGER DEFAULT 1,
                    score INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'YELLOW',
                    created_at TEXT NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS comments (
                    id SERIAL PRIMARY KEY,
                    log_id INTEGER NOT NULL REFERENCES logs(id) ON DELETE CASCADE,
                    coach_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    author TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    PRIMARY KEY (user_id, key)
                )
            """)
        conn.commit()


def current_user() -> dict | None:
    uid = session.get("user_id")
    if not uid:
        return None
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, email, name, role, team_code FROM users WHERE id = %s",
                (uid,),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return jsonify({"error": "Please log in first."}), 401
        return fn(user, *args, **kwargs)
    return wrapper


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def resolve_brand_alias(raw_text: str) -> str | None:
    """Safely detect standalone uppercase 'ON' (e.g. 'ON Gold Standard') without false positives."""
    if not raw_text:
        return None
    if re.search(r"\bON\b", raw_text):
        return "optimum nutrition"
    return None


def normalize_brand(brand: str) -> str:
    if resolve_brand_alias(brand):
        return "optimum nutrition"
    b = clean_text(brand)
    return BRAND_ALIASES.get(b, b)


def tokenize_product(text: str) -> set[str]:
    cleaned = clean_text(text).replace("-", " ")
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in FILLER_TOKENS and not t.isdigit()]
    return set(tokens)


def _get_item_name(item: dict) -> str:
    return item.get("name") or item.get("product") or item.get("product_name") or item.get("title") or ""


def _is_trusted_cert(item: dict) -> bool:
    cert = str(item.get("certifier") or item.get("cert") or "").lower()
    return any(k in cert for k in ("nsf", "informed sport", "informed choice", "informed"))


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


def get_known_brands() -> list[str]:
    global _BRANDS_CACHE
    if _BRANDS_CACHE is not None:
        return _BRANDS_CACHE
    seen = {}
    for item in load_registry():
        b = (item.get("brand") or "").strip()
        if b and b.lower() not in seen:
            seen[b.lower()] = b
    _BRANDS_CACHE = sorted(seen.values())
    return _BRANDS_CACHE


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
    ex_brand = normalize_brand(exclude_brand)
    ex_name = clean_text(exclude_name)

    scanned_set = _extract_ingredient_set(scanned_ingredients_text)
    scanned_norm = clean_text(f"{exclude_name} {scanned_ingredients_text}")
    scanned_good = {term for term in INGREDIENT_INFO if term in scanned_norm}
    target_ings = scanned_set | scanned_good

    # Category keywords pulled from the scanned product name + ingredients
    target_keywords = {
        kw for kw in RECOMMENDATION_KEYWORDS
        if re.search(rf"\b{re.escape(kw)}\b", scanned_norm)
    }

    scored = []
    for item in registry:
        if not _is_trusted_cert(item):
            continue

        name = _get_item_name(item)
        brand = item.get("brand", "")
        r_name = clean_text(name)
        r_brand = normalize_brand(brand)

        # Skip the exact product the user just scanned
        if ex_name and ex_name in r_name and (not ex_brand or ex_brand in r_brand):
            continue

        item_ing_list = item.get("ingredients") or []
        item_ing_text = ", ".join(str(i) for i in item_ing_list) if isinstance(item_ing_list, list) else str(item_ing_list)
        item_ing_clean = clean_text(item_ing_text)
        item_set = _extract_ingredient_set(item_ing_text)

        # 1. Match on actual ingredients (higher weight)
        shared_ings = {ing for ing in target_ings if ing in item_set or (len(ing) >= 4 and ing in item_ing_clean)}

        # 2. Match on product category keywords in product_name (catches Informed Choice/Sport items with empty ingredients)
        shared_kws = {
            kw for kw in target_keywords
            if re.search(rf"\b{re.escape(kw)}\b", r_name)
        }

        if shared_ings or shared_kws:
            score = (len(shared_ings) * 3) + len(shared_kws)
            reasons = sorted(shared_ings)[:5] if shared_ings else [f"similar type ({kw})" for kw in sorted(shared_kws)[:3]]
            scored.append((score, reasons, item))

    scored.sort(key=lambda x: x[0], reverse=True)

    matches, seen_brands = [], set()
    for score, reasons, item in scored:
        brand = item.get("brand", "")
        brand_key = normalize_brand(brand)
        if brand_key in seen_brands:
            continue
        seen_brands.add(brand_key)
        matches.append({
            "brand": brand,
            "product_name": _get_item_name(item),
            "certifier": item.get("certifier") or item.get("cert") or "Unconfirmed",
            "lots": item.get("lots") or [],
            "shared_ingredients": reasons,
            "match_score": score,
        })
        if len(matches) >= limit:
            break

    return matches


def _get_available_flash_model(api_key: str) -> str | None:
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

    known_brands = get_known_brands()
    brand_hint = ", ".join(known_brands[:250])

    prompt = f"""You are reading two photos of a dietary supplement:
Image 1: Front label of the product.
Image 2: Supplement facts / ingredients panel.

Known certified registry brands (if the brand on the label matches one of these — including abbreviations like ON = Optimum Nutrition — output the exact canonical name from this list; otherwise output the exact brand printed on the label):
{brand_hint}

Extract the information accurately into ONLY valid JSON (no markdown fences):
{{
  "brand": "exact brand name from front label, or empty string",
  "product_name": "exact product name without flavor or tub weight",
  "raw_front_text": "brief text visible on the front label",
  "ingredients": ["list", "of", "all", "visible", "ingredient", "names"],
  "has_proprietary_blend": true or false,
  "estimated_caffeine_mg": 0,
  "estimated_zinc_mg": 0,
  "estimated_protein_g": 0
}}"""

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


def _token_overlap(a_tokens: set[str], b_tokens: set[str]) -> float:
    if not a_tokens or not b_tokens:
        return 0.0
    inter = len(a_tokens & b_tokens)
    if inter == 0:
        return 0.0
    union = len(a_tokens | b_tokens)
    return inter / union


def match_registry_structured(brand_in: str, product_in: str) -> dict | None:
    b_clean = normalize_brand(brand_in)
    # If brand is blank or ambiguous, check if standalone uppercase "ON" appears in product name
    if not b_clean:
        alias = resolve_brand_alias(product_in)
        if alias:
            b_clean = alias

    p_clean = clean_text(product_in)
    p_tokens = tokenize_product(product_in)
    if not p_clean and not b_clean:
        return None

    best_item, best_score = None, 0.0
    top_candidates = []

    for item in load_registry():
        raw_r_brand = item.get("brand", "")
        raw_r_name = _get_item_name(item)
        r_brand = normalize_brand(raw_r_brand)
        r_name = clean_text(raw_r_name)
        r_tokens = tokenize_product(raw_r_name)
        if not r_name:
            continue

        # Brand similarity (alias-aware)
        brand_sim = _similar(b_clean, r_brand) if (b_clean and r_brand) else 0.0
        if b_clean and r_brand and (b_clean in r_brand or r_brand in b_clean):
            brand_sim = max(brand_sim, 0.90)

        # Product similarity: best of token Jaccard overlap, substring containment, or char ratio
        jaccard = _token_overlap(p_tokens, r_tokens)
        char_sim = _similar(p_clean, r_name)
        prod_sim = max(jaccard, char_sim)
        if p_tokens and r_tokens and (p_tokens <= r_tokens or r_tokens <= p_tokens):
            prod_sim = max(prod_sim, 0.88)

        combined = (prod_sim * 0.65) + (brand_sim * 0.35)
        top_candidates.append((combined, brand_sim, prod_sim, raw_r_brand, raw_r_name))

        # STRICT BRAND CHECK: Never let a generic product name match a different brand.
        if r_brand and b_clean and brand_sim < 0.78:
            continue

        is_generic = r_name in GENERIC_NAMES or p_clean in GENERIC_NAMES or len(r_tokens) <= 1
        if r_brand and is_generic and brand_sim < 0.82:
            continue

        if prod_sim >= 0.72 and combined > best_score:
            best_score, best_item = combined, item

    if best_item and best_score >= 0.78:
        app.logger.info(
            "REGISTRY HIT: '%s' | '%s' -> '%s' | '%s' (score=%.2f)",
            brand_in, product_in, best_item.get("brand", ""), _get_item_name(best_item), best_score,
        )
        return best_item

    # Miss logger: shows exact top 3 candidates in Render logs so you aren't flying blind
    top_candidates.sort(key=lambda x: x[0], reverse=True)
    app.logger.info(
        "REGISTRY MISS for brand='%s' product='%s' | top3=%s",
        brand_in, product_in,
        [f"{b} - {p} (c={c:.2f}, b={bs:.2f}, p={ps:.2f})" for c, bs, ps, b, p in top_candidates[:3]],
    )
    return None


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


def get_active_thresholds(user_id: int | None = None) -> dict:
    rows = {}
    if user_id:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT key, value FROM user_settings WHERE user_id = %s", (user_id,))
                rows = {r["key"]: r["value"] for r in cur.fetchall()}
    sport_key = rows.get("sport", "general")
    base = SPORT_THRESHOLDS.get(sport_key, SPORT_THRESHOLDS["general"]).copy()
    base["sport"] = sport_key
    for k in ("caffeine_mg", "zinc_mg", "protein_supp_g", "non_rx_count"):
        if k in rows:
            base[k] = _safe_float(rows[k], base[k])
    return base


# ---------------- AUTH ENDPOINTS ----------------

@app.route("/auth/signup", methods=["POST"])
def signup():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    email = (d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    role = (d.get("role") or "athlete").strip().lower()
    team_code_in = (d.get("team_code") or "").strip().upper()

    if not name or not email or len(password) < 6:
        return jsonify({"error": "Name, valid email, and a password (6+ chars) are required."}), 400
    if role not in ("athlete", "coach"):
        return jsonify({"error": "Role must be athlete or coach."}), 400

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM users WHERE email = %s", (email,))
            if cur.fetchone():
                return jsonify({"error": "An account with this email already exists."}), 409

            if role == "coach":
                team_code = _generate_team_code(6)
            else:
                if len(team_code_in) != 6:
                    return jsonify({"error": "Enter your coach's 6-character Team Code."}), 400
                cur.execute(
                    "SELECT id FROM users WHERE role = 'coach' AND team_code = %s",
                    (team_code_in,),
                )
                if not cur.fetchone():
                    return jsonify({"error": "Team Code not found. Ask your coach for their 6-character code."}), 404
                team_code = team_code_in

            cur.execute(
                """INSERT INTO users (email, name, password_hash, role, team_code, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (email, name, generate_password_hash(password), role, team_code, datetime.now().isoformat()),
            )
            user_id = cur.fetchone()["id"]
        conn.commit()

    session["user_id"] = user_id
    return jsonify({
        "user": {"id": user_id, "email": email, "name": name, "role": role, "team_code": team_code}
    }), 201


@app.route("/auth/login", methods=["POST"])
def login():
    d = request.get_json(silent=True) or {}
    email = (d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    if not email or not password:
        return jsonify({"error": "Email and password required."}), 400

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE email = %s", (email,))
            row = cur.fetchone()
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    session["user_id"] = row["id"]
    return jsonify({
        "user": {
            "id": row["id"],
            "email": row["email"],
            "name": row["name"],
            "role": row["role"],
            "team_code": row["team_code"],
        }
    })


@app.route("/auth/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/auth/me", methods=["GET"])
def me():
    return jsonify({"user": current_user()})


# ---------------- CORE ROUTES ----------------

@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "registry_count": len(load_registry()), "db": "postgres"})


@app.route("/recheck", methods=["POST"])
def recheck():
    """Re-runs registry matching when a user manually edits a misread brand/product name."""
    d = request.get_json(silent=True) or {}
    brand = str(d.get("brand") or "").strip()
    product = str(d.get("product") or "").strip()
    bad_terms = d.get("flagged_terms") or []
    good_terms = d.get("good_ingredients") or []
    has_prop = bool(d.get("has_proprietary_blend", False))

    matched = match_registry_structured(brand, product)
    screening_score = calculate_label_score(matched, bad_terms, good_terms, has_prop)

    if bad_terms:
        status, headline, message = "RED", "SKIP THIS TUB", f"Flagged ingredient(s) found on {brand} {product}."
    elif matched:
        cert = str(matched.get("certifier") or matched.get("cert") or "").strip()
        is_nsf = "nsf" in cert.lower()
        headline = "NSF REGISTRY MATCH" if is_nsf else f"REGISTRY MATCH ({cert.upper() or 'UNCONFIRMED'})"
        status, message = (
            "GREEN",
            f"Matched {matched.get('brand', '')} {_get_item_name(matched)} in your registry. Verify the lot code on your exact tub to confirm.",
        )
    else:
        status, headline, message = (
            "YELLOW",
            "UNVERIFIED",
            f"{brand} {product} was not found in your certified registry. Check the spelling or verify directly on NSF.",
        )

    return jsonify({
        "status": status,
        "headline": headline,
        "message": message,
        "detected_brand": brand,
        "detected_product": product,
        "certifier": matched.get("certifier") or matched.get("cert") if matched else None,
        "screening_score": screening_score,
    })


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
    raw_front = str(vision.get("raw_front_text") or "").strip()
    if not brand and resolve_brand_alias(raw_front):
        brand = "Optimum Nutrition"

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

    user = current_user()
    today = datetime.now().strftime("%Y-%m-%d")
    est_caff = _safe_float(vision.get("estimated_caffeine_mg"))
    est_zinc = _safe_float(vision.get("estimated_zinc_mg"))
    est_prot = _safe_float(vision.get("estimated_protein_g"))

    cur_caff = cur_zinc = cur_prot = cur_count = 0
    if user:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT COALESCE(SUM(caffeine_mg), 0) AS caff,
                              COALESCE(SUM(zinc_mg), 0) AS zinc,
                              COALESCE(SUM(protein_supp_g), 0) AS prot,
                              COALESCE(SUM(CASE WHEN is_non_prescribed = 1 THEN 1 ELSE 0 END), 0) AS cnt
                       FROM logs WHERE date_str = %s AND user_id = %s""",
                    (today, user["id"]),
                )
                row = cur.fetchone()
                cur_caff, cur_zinc, cur_prot, cur_count = row["caff"], row["zinc"], row["prot"], row["cnt"]

    thresholds = get_active_thresholds(user["id"] if user else None)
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
        cert = str(matched.get("certifier") or matched.get("cert") or "").strip()
        is_nsf = "nsf" in cert.lower()
        headline = "NSF REGISTRY MATCH" if is_nsf else f"REGISTRY MATCH ({cert.upper() or 'UNCONFIRMED'})"
        status, message = (
            "GREEN",
            f"Matched {matched.get('brand', '')} {_get_item_name(matched)} in your registry. Verify the lot code on your exact tub to confirm.",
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
@login_required
def settings(user):
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        with get_db() as conn:
            with conn.cursor() as cur:
                for k in ("sport", "caffeine_mg", "zinc_mg", "protein_supp_g", "non_rx_count"):
                    if k in data and data[k] not in (None, ""):
                        cur.execute(
                            """INSERT INTO user_settings (user_id, key, value)
                               VALUES (%s, %s, %s)
                               ON CONFLICT (user_id, key) DO UPDATE SET value = EXCLUDED.value""",
                            (user["id"], k, str(data[k])),
                        )
            conn.commit()
    return jsonify({"thresholds": get_active_thresholds(user["id"]), "sports": SPORT_THRESHOLDS})


@app.route("/logs", methods=["GET", "POST"])
@login_required
def logs(user):
    today = datetime.now().strftime("%Y-%m-%d")

    if request.method == "POST":
        if user["role"] != "athlete":
            return jsonify({"error": "Only athletes log daily intake."}), 403
        d = request.get_json(silent=True) or {}
        name = (d.get("product_name") or "").strip()
        if not name:
            return jsonify({"error": "Product name required."}), 400
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO logs
                       (user_id, team_code, date_str, product_name, caffeine_mg, zinc_mg, protein_supp_g, is_non_prescribed, score, status, created_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        user["id"],
                        user["team_code"],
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

    with get_db() as conn:
        with conn.cursor() as cur:
            if user["role"] == "coach":
                cur.execute(
                    """SELECT l.*, u.name AS athlete_name
                       FROM logs l
                       LEFT JOIN users u ON l.user_id = u.id
                       WHERE l.team_code = %s AND l.date_str = %s
                       ORDER BY l.id DESC""",
                    (user["team_code"], today),
                )
            else:
                cur.execute(
                    """SELECT l.*, %s AS athlete_name
                       FROM logs l
                       WHERE l.user_id = %s AND l.date_str = %s
                       ORDER BY l.id DESC""",
                    (user["name"], user["id"], today),
                )
            rows = cur.fetchall()

            items = []
            for r in rows:
                cur.execute(
                    "SELECT id, author, body, created_at FROM comments WHERE log_id = %s ORDER BY id ASC",
                    (r["id"],),
                )
                comments = [dict(c) for c in cur.fetchall()]
                item = dict(r)
                item["comments"] = comments
                items.append(item)

    totals = {
        "caffeine_mg": sum(i["caffeine_mg"] for i in items),
        "zinc_mg": sum(i["zinc_mg"] for i in items),
        "protein_supp_g": sum(i["protein_supp_g"] for i in items),
        "non_rx_count": sum(1 for i in items if i["is_non_prescribed"]),
    }
    thresholds = get_active_thresholds(user["id"])
    over_limit = (
        user["role"] == "athlete"
        and (
            totals["caffeine_mg"] > thresholds["caffeine_mg"]
            or totals["zinc_mg"] > thresholds["zinc_mg"]
            or totals["protein_supp_g"] > thresholds["protein_supp_g"]
            or totals["non_rx_count"] > thresholds["non_rx_count"]
        )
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
        "role": user["role"],
        "team_code": user["team_code"],
        "items": items,
        "totals": totals,
        "thresholds": thresholds,
        "over_limit": over_limit,
        "food_swaps": food_swaps[:6],
    })


@app.route("/logs/<int:log_id>", methods=["DELETE"])
@login_required
def delete_log(user, log_id: int):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id, team_code FROM logs WHERE id = %s", (log_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({"error": "Log not found."}), 404
            if user["role"] == "athlete" and row["user_id"] != user["id"]:
                return jsonify({"error": "Forbidden."}), 403
            if user["role"] == "coach" and row["team_code"] != user["team_code"]:
                return jsonify({"error": "Forbidden."}), 403
            cur.execute("DELETE FROM logs WHERE id = %s", (log_id,))
        conn.commit()
    return jsonify({"ok": True})


@app.route("/logs/<int:log_id>/comments", methods=["POST"])
@login_required
def add_comment(user, log_id: int):
    if user["role"] != "coach":
        return jsonify({"error": "Only coaches can post coach comments."}), 403
    d = request.get_json(silent=True) or {}
    body = (d.get("body") or "").strip()
    if not body:
        return jsonify({"error": "Comment cannot be empty."}), 400
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT team_code FROM logs WHERE id = %s", (log_id,))
            row = cur.fetchone()
            if not row or row["team_code"] != user["team_code"]:
                return jsonify({"error": "Log not found on your team."}), 404
            cur.execute(
                "INSERT INTO comments (log_id, coach_id, author, body, created_at) VALUES (%s, %s, %s, %s, %s)",
                (log_id, user["id"], f"Coach {user['name']}", body, datetime.now().strftime("%I:%M %p")),
            )
        conn.commit()
    return jsonify({"ok": True})


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)