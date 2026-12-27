import os
import re
import json
import time
import base64
from io import BytesIO
import secrets
import string
import unicodedata
import math
from datetime import datetime
from difflib import SequenceMatcher
from functools import wraps
from urllib.parse import quote_plus
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, request, jsonify, send_from_directory, send_file, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import generate_password_hash, check_password_hash
from lot_verifier import (
    extract_lot_code_with_vision,
    verify_lot_against_bscg,
    verify_lot_against_informed_sport,
    verify_lot_against_nsf,
)

app = Flask(__name__, static_folder="static")
secret_key = os.getenv("SECRET_KEY")
if not secret_key and os.getenv("RENDER", "").lower() == "true":
    raise RuntimeError("Set SECRET_KEY in the production environment before starting the app.")
app.secret_key = secret_key or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    MAX_CONTENT_LENGTH=24 * 1024 * 1024,
)

BASE_DIR = os.path.dirname(__file__)
REGISTRY_PATH = os.path.join(BASE_DIR, "certified_registry.json")
BSCG_REGISTRY_PATH = os.path.join(BASE_DIR, "bscg_registry.json")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
_REGISTRY_CACHE = None
_REGISTRY_MTIME = None
_BRANDS_CACHE = None

GEMINI_MODELS = [m.strip() for m in os.getenv("GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]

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
    "sarm", "sarms", "ostarine", "mk-2866", "ligandrol", "lgd-4033", "rad-140", "testolone",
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

RISK_INGREDIENT_INFO = {
    "guarana": ("Caution", "A botanical caffeine source; the caffeine amount may be hard to total."),
    "yerba mate": ("Caution", "A botanical caffeine source; check the label for total caffeine."),
    "green tea extract": ("Caution", "May contribute caffeine; the label may not show the full amount."),
    "bitter orange": ("Caution", "May contain synephrine, a stimulant that needs trainer review."),
    "synephrine": ("Caution", "Stimulant ingredient; verify eligibility with your trainer."),
    "yohimbe": ("Caution", "Stimulant botanical with medication and eligibility concerns."),
    "yohimbine": ("Caution", "Stimulant ingredient; verify eligibility with your trainer."),
}
RISK_TERMS = set(RISK_INGREDIENT_INFO)

ALLERGEN_ALIASES = {
    "peanuts": ["peanut", "peanuts", "groundnut", "arachis"],
    "tree nuts": ["tree nut", "almond", "cashew", "walnut", "pecan", "pistachio", "hazelnut", "macadamia", "brazil nut", "pine nut"],
    "milk": ["milk", "dairy", "whey", "casein", "lactose", "milk powder"],
    "egg": ["egg", "eggs", "albumen", "albumin"],
    "soy": ["soy", "soya", "soybean", "soybeans"],
    "wheat": ["wheat", "wheat flour", "wheat protein"],
    "gluten": ["gluten", "barley", "rye", "malt"],
    "sesame": ["sesame", "tahini"],
    "fish": ["fish", "anchovy", "salmon", "cod", "tuna"],
    "shellfish": ["shellfish", "shrimp", "prawn", "crab", "lobster", "crayfish"],
}


def parse_allergies(value: str | list | None) -> list[str]:
    raw_parts = value if isinstance(value, list) else re.split(r"[,;\n]+", str(value or ""))
    allergies = []
    for part in raw_parts:
        cleaned = clean_text(str(part))
        if not cleaned:
            continue
        canonical = next((name for name, aliases in ALLERGEN_ALIASES.items() if cleaned == name or cleaned in aliases), str(part).strip())
        if canonical.lower() not in {item.lower() for item in allergies}:
            allergies.append(canonical)
    return allergies[:30]


def detect_profile_allergens(allergies: list[str] | None, label_text: str) -> list[str]:
    normalized = f" {clean_text(label_text)} "
    found = []
    for allergy in allergies or []:
        canonical = parse_allergies([allergy])[0]
        aliases = ALLERGEN_ALIASES.get(canonical, [canonical])
        if any(re.search(rf"(?<![a-z0-9]){re.escape(clean_text(alias))}(?![a-z0-9])", normalized) for alias in aliases):
            found.append(canonical)
    return found

BANNED_NOTES = {
    "DMAA": "Prohibited stimulant associated with serious health risks and positive drug tests.",
    "DMHA": "Stimulant with eligibility and safety concerns; do not use without qualified review.",
    "OCTODRINE": "Stimulant sometimes marketed in workout products; it can create eligibility and health risks.",
    "EPHEDRA": "Stimulant herb associated with serious heart and blood pressure risks.",
    "EPHEDRINE": "Stimulant drug that is prohibited in sport and can cause serious heart risks.",
    "SARM": "Selective androgen receptor modulator marketed for muscle or performance; prohibited in sport.",
    "SARMS": "Selective androgen receptor modulators marketed for muscle or performance; prohibited in sport.",
    "SARMs": "Prohibited performance-enhancing drug class; do not use.",
    "OSTARINE": "Prohibited SARM; do not use.",
    "MK-2866": "Ostarine, a prohibited SARM; do not use.",
    "LIGANDROL": "LGD-4033, a prohibited SARM; do not use.",
    "LGD-4033": "Ligandrol, a prohibited SARM; do not use.",
    "RAD-140": "Prohibited SARM; do not use.",
    "TESTOLONE": "RAD-140, a prohibited SARM; do not use.",
    "CARDARINE": "GW-501516, a prohibited performance-enhancing drug; do not use.",
    "GW-501516": "Cardarine, a prohibited performance-enhancing drug; do not use.",
    "ANDARINE": "S-4, a prohibited SARM; do not use.",
    "YK-11": "A muscle-building compound treated as a prohibited SARM; do not use.",
    "CLENBUTEROL": "Powerful stimulant and bronchodilator prohibited in sport; do not use.",
    "HIGENAMINE": "Stimulant found in some botanicals and prohibited in sport.",
    "OXILOFRINE": "Stimulant with prohibited and health-risk concerns; do not use.",
    "BMPEA": "Stimulant sometimes hidden in supplements; it can create health and eligibility risks.",
    "B-METHYLPHENETHYLAMINE": "Stimulant sometimes hidden in supplements; it can create health and eligibility risks.",
    "SYNEPHRINE": "Stimulant found in bitter orange; check eligibility and ask your trainer.",
    "YOHIMBINE": "Stimulant flagged for trainer review; verify the exact ingredient and rules.",
}

FOOD_ALTERNATIVES = {
    "low_risk": [
        {"food": "Banana", "why": "Portable carbohydrate for practice.", "allergy_notes": "No major allergen; check personal allergy plan."},
        {"food": "Oatmeal with fruit", "why": "Filling carbohydrate and fiber.", "allergy_notes": "Oats may have cross-contact with wheat; choose certified gluten-free if needed."},
        {"food": "Greek yogurt with berries", "why": "Protein and carbohydrate from familiar foods.", "allergy_notes": "Contains milk."},
        {"food": "Rice with eggs", "why": "Simple carbohydrate and protein.", "allergy_notes": "Contains egg; avoid cross-contact for allergies."},
        {"food": "Apple", "why": "Portable carbohydrate and fiber.", "allergy_notes": "Check personal allergy plan."},
    ],
    "watch": [
        {"food": "Energy drinks", "why": "Caffeine can be high and may be unsuitable for young athletes.", "allergy_notes": "Check caffeine, sweeteners, and all label allergens."},
        {"food": "Pre-workout blends", "why": "May hide stimulant amounts in proprietary blends.", "allergy_notes": "Check every ingredient and allergen statement."},
        {"food": "Herbal stimulant products", "why": "Botanical sources may contain stimulants or undeclared caffeine.", "allergy_notes": "Check ingredients and cross-contact warnings."},
    ],
}

HOMEMADE_ALTERNATIVES = [
    {
        "name": "Banana Oat Recovery Shake",
        "ingredients": "Milk or fortified soy drink, banana, oats, and plain yogurt",
        "why": "A simple mix of carbohydrates and protein using familiar foods.",
        "allergy_notes": "Contains dairy if made with milk or yogurt; oats may have wheat cross-contact.",
    },
    {
        "name": "Peanut Butter Overnight Oats",
        "ingredients": "Rolled oats, milk or soy drink, peanut butter, and berries",
        "why": "Easy to prep ahead for a filling practice-day snack.",
        "allergy_notes": "Contains peanuts; check oats for gluten cross-contact.",
    },
    {
        "name": "Yogurt Fruit Power Bowl",
        "ingredients": "Greek yogurt, berries, banana, and pumpkin seeds",
        "why": "A no-blender option with protein, fruit, and crunch.",
        "allergy_notes": "Contains dairy; pumpkin seeds may not fit every allergy plan.",
    },
    {
        "name": "Rice & Black Bean Bowl",
        "ingredients": "Rice, black beans, salsa, and avocado",
        "why": "A filling mix of carbohydrates and plant protein for recovery.",
        "allergy_notes": "Check packaged salsa and beans for cross-contact statements.",
    },
    {
        "name": "Banana Rice Cake Stack",
        "ingredients": "Plain rice cakes, banana, and cinnamon",
        "why": "A quick, portable carbohydrate snack before practice.",
        "allergy_notes": "Check rice cake packaging for cross-contact warnings.",
    },
    {
        "name": "Potato & Bean Practice Bowl",
        "ingredients": "Baked potato, black beans, and salsa",
        "why": "Simple, filling carbohydrates with plant protein and fiber.",
        "allergy_notes": "Check packaged salsa and beans for cross-contact statements.",
    },
]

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
    "on", "us", "can", "europe", "aspac", "india",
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
    raise RuntimeError("Could not allocate a unique team code. Please retry.")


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
            cur.execute("ALTER TABLE logs ADD COLUMN IF NOT EXISTS servings DOUBLE PRECISION NOT NULL DEFAULT 1")
            cur.execute("ALTER TABLE logs ADD COLUMN IF NOT EXISTS doctor_recommended BOOLEAN NOT NULL DEFAULT FALSE")
            cur.execute("ALTER TABLE logs ADD COLUMN IF NOT EXISTS product_image BYTEA")
            cur.execute("ALTER TABLE logs ADD COLUMN IF NOT EXISTS product_image_mime TEXT")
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
            cur.execute("""
                CREATE TABLE IF NOT EXISTS trainer_reviews (
                    id SERIAL PRIMARY KEY,
                    share_token TEXT UNIQUE NOT NULL,
                    team_code TEXT NOT NULL,
                    athlete_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    athlete_name TEXT NOT NULL,
                    product_name TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    certifier TEXT,
                    question TEXT NOT NULL DEFAULT '',
                    answer TEXT NOT NULL DEFAULT '',
                    lot_code TEXT,
                    lot_photo BYTEA,
                    lot_photo_mime TEXT,
                    lot_photo_at TEXT,
                    created_at TEXT NOT NULL,
                    answered_at TEXT
                )
            """)
            cur.execute("ALTER TABLE trainer_reviews ADD COLUMN IF NOT EXISTS lot_photo_at TEXT")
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
    text = unicodedata.normalize("NFKD", str(text)).lower()
    text = re.sub(r"[\u0080-\u00ff]", " ", text)
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def resolve_brand_alias(raw_text: str) -> str | None:
    """Safely detect standalone uppercase 'ON' (e.g. 'ON Gold Standard') without false positives."""
    if not raw_text:
        return None
    if re.search(r"\bON\b", raw_text, re.IGNORECASE):
        return "optimum nutrition"
    return None


def normalize_brand(brand: str) -> str:
    b = clean_text(brand)
    if b in {"on", "o n", "optimum nutrition", "optimum nutrition inc", "optimum nutrition inc."}:
        return "optimum nutrition"
    if b in {"oreha sesshu su", "oreha sesshu", "oreha seshu su"}:
        return "optimum nutrition"
    return BRAND_ALIASES.get(b, b)


def tokenize_product(text: str) -> set[str]:
    cleaned = clean_text(text).replace("-", " ")
    tokens = [t for t in cleaned.split() if len(t) >= 2 and t not in FILLER_TOKENS and not t.isdigit()]
    return set(tokens)


def _get_item_name(item: dict) -> str:
    return item.get("name") or item.get("product") or item.get("product_name") or item.get("title") or ""


def _is_trusted_cert(item: dict) -> bool:
    cert = str(item.get("certifier") or item.get("cert") or "").lower()
    return any(k in cert for k in ("nsf certified for sport", "informed sport", "bscg certified drug free"))


def _certification_details(item: dict | None, brand: str, product: str) -> dict | None:
    if not item:
        return None
    certifier = str(item.get("certifier") or item.get("cert") or "Certified registry")
    query = quote_plus(f"{brand} {product}".strip())
    cert_lower = certifier.lower()
    if "nsf" in cert_lower:
        url = f"https://www.nsfsport.com/certified-products/search-results.php?keyword={query}"
    elif "informed sport" in cert_lower:
        url = f"https://sport.wetestyoutrust.com/supplement-search?search={query}"
    elif "bscg" in cert_lower:
        url = "https://www.bscg.org/certified-drug-free-database"
    else:
        url = None
    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "brand": item.get("brand", ""),
        "product_name": _get_item_name(item),
        "certifier": certifier,
        "last_checked": checked_at,
        "official_url": url,
    }


def load_registry() -> list:
    global _REGISTRY_CACHE, _REGISTRY_MTIME, _BRANDS_CACHE
    try:
        mtime = (os.path.getmtime(REGISTRY_PATH), os.path.getmtime(BSCG_REGISTRY_PATH) if os.path.exists(BSCG_REGISTRY_PATH) else 0)
    except OSError:
        _REGISTRY_CACHE = []
        _REGISTRY_MTIME = None
        _BRANDS_CACHE = None
        return _REGISTRY_CACHE
    if _REGISTRY_CACHE is not None and mtime == _REGISTRY_MTIME:
        return _REGISTRY_CACHE
    try:
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            data = []
        bscg = []
        if os.path.exists(BSCG_REGISTRY_PATH):
            try:
                with open(BSCG_REGISTRY_PATH, "r", encoding="utf-8") as f:
                    bscg_data = json.load(f)
                if isinstance(bscg_data, list):
                    bscg = bscg_data
            except (json.JSONDecodeError, OSError) as exc:
                app.logger.error("Could not load BSCG registry: %s", exc)
        unique = {}
        for item in [*data, *bscg]:
            key = (str(item.get("brand") or "").strip().lower(), clean_text(_get_item_name(item)), str(item.get("certifier") or item.get("cert") or "").strip().lower())
            unique.setdefault(key, item)
        _REGISTRY_CACHE = list(unique.values())
    except (json.JSONDecodeError, OSError):
        _REGISTRY_CACHE = []
    _REGISTRY_MTIME = mtime
    _BRANDS_CACHE = None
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


def get_recommendations(scanned_ingredients_text: str, exclude_brand: str = "", exclude_name: str = "", limit: int = 3, flagged_terms: list[str] | None = None, user_allergies: list[str] | None = None) -> list:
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
    if flagged_terms:
        # Recommend safer products in the same broad supplement category.
        if any(term.lower() in {"dmaa", "dmha", "octodrine", "ephedrine", "synephrine", "yohimbine"} for term in flagged_terms):
            target_keywords.update({"pre-workout", "preworkout", "energy", "caffeine"})
        if any(term.lower() in {"sarm", "ostarine", "mk-2866", "ligandrol", "lgd-4033", "rad-140", "cardarine"} for term in flagged_terms):
            target_keywords.update({"recovery", "protein", "creatine"})
        if not target_keywords:
            target_keywords.update({"protein", "recovery", "creatine"})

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
        matched_allergens = detect_profile_allergens(user_allergies, item_ing_text)
        if matched_allergens:
            continue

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
            "allergens_checked": bool(user_allergies and item_ing_text),
            "allergen_data_available": bool(item_ing_text),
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
        raise RuntimeError("The label scanner is not configured yet. Add GEMINI_API_KEY to the Render service environment.")

    known_brands = get_known_brands()
    preferred_brands = ["Optimum Nutrition", "ON", *known_brands]
    brand_hint = ", ".join(list(dict.fromkeys(preferred_brands))[:250])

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
  "declared_allergens": ["allergens explicitly named in a Contains or May Contain statement"],
  "allergen_statement": "exact visible Contains / May Contain statement, or empty string",
  "has_proprietary_blend": true or false,
  "estimated_caffeine_mg": 0,
  "estimated_zinc_mg": 0,
  "estimated_protein_g": 0,
  "unreadable": false,
  "unreadable_fields": []
}}"""

    prompt += " Read the full ingredient panel visually. Copy allergens only when explicitly visible in a Contains or May Contain statement; do not infer or guess allergens. Do not guess missing text or amounts; use an empty ingredient list when it cannot be read. Set unreadable true if either image is too blurry, obscured, or incomplete to identify the product or ingredients. For estimated amounts, use only quantities clearly printed for one serving; use 0 when an amount is absent or hidden."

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
    last_provider_error = ""
    last_network_error = False
    for model_name in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        for attempt in range(2):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=22)
            except requests.RequestException as exc:
                app.logger.error("Network error calling %s: %s", model_name, exc)
                last_network_error = True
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
            last_provider_error = resp.text[:1200]
            app.logger.error(
                "Gemini request failed: model=%s status=%s response=%s",
                model_name, resp.status_code, last_provider_error,
            )
            if resp.status_code in (429, 503):
                time.sleep(1.0)
                continue
            break

    app.logger.error("All Gemini models failed. Last HTTP status: %s | Tried: %s", last_status, candidates)
    public_errors = {
        400: "The AI service rejected the scan request. Check the configured Gemini model and try again.",
        401: "The AI service rejected GEMINI_API_KEY. Check the key in the Render environment.",
        403: "GEMINI_API_KEY is not allowed to use the Gemini API. Check the key and API access in Google AI Studio.",
        404: "The configured Gemini model is unavailable. Set GEMINI_MODELS to a supported vision model.",
        429: "The Gemini API quota or rate limit was reached. Check the Google AI Studio usage limits and try again.",
    }
    if last_status in public_errors:
        raise RuntimeError(public_errors[last_status])
    if last_network_error and last_status is None:
        raise RuntimeError("The app could not reach the Gemini API. Check the Render service network and try again.")
    raise RuntimeError("The AI label scanner is temporarily unavailable. Please try again shortly.")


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


def match_registry_structured(brand_in: str, product_in: str, certifier_filter: str = "") -> dict | None:
    b_clean = normalize_brand(brand_in)
    # If brand is blank or ambiguous, check if standalone uppercase "ON" appears in product name
    if not b_clean:
        alias = resolve_brand_alias(product_in)
        if alias:
            b_clean = alias

    p_clean = clean_text(product_in)
    p_tokens = tokenize_product(product_in)
    if not p_clean:
        return None

    best_item, best_score = None, 0.0
    top_candidates = []

    for item in load_registry():
        if certifier_filter and certifier_filter.lower() not in str(item.get("certifier") or item.get("cert") or "").lower():
            continue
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

        # A product-only scan is not enough to verify a brand-specific product.
        if r_brand and not b_clean and prod_sim < 0.96:
            continue

        is_generic = r_name in GENERIC_NAMES or p_clean in GENERIC_NAMES or len(r_tokens) <= 1
        if r_brand and is_generic and brand_sim < 0.82:
            continue

        # Certification verdicts require the same normalized product and brand.
        exact_product = bool(p_tokens and r_tokens and p_tokens == r_tokens)
        exact_brand = bool(b_clean and r_brand and b_clean == r_brand)
        if exact_product and exact_brand and combined > best_score:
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
    found = []
    for term in term_set:
        normalized_term = clean_text(term)
        if normalized_term and re.search(rf"(?<!\w){re.escape(normalized_term)}(?!\w)", normalized):
            found.append(str(term).upper())
    return sorted(found)


def build_ingredient_details(all_ingredients: list[str], bad_terms: list[str], risk_terms: list[str], good_terms: list[str], has_proprietary_blend: bool) -> list[dict]:
    details = []
    for term in bad_terms:
        details.append({"name": term, "status": "bad", "note": BANNED_NOTES.get(term, "Flagged substance; ask your trainer before using this product.")})
    for term in risk_terms:
        _, note = RISK_INGREDIENT_INFO.get(term.lower(), ("Caution", "Ask your trainer to review this ingredient."))
        details.append({"name": term, "status": "caution", "note": note})
    for term in good_terms:
        details.append({"name": term, "status": "good", "note": INGREDIENT_INFO.get(term.lower(), "Common sports nutrition ingredient.")})
    classified = {term.lower() for term in [*bad_terms, *risk_terms, *good_terms]}
    for ingredient in all_ingredients:
        name = str(ingredient).strip()
        if name and name.lower() not in classified:
            details.append({"name": name, "status": "other", "note": "Ingredient read from the label; no automatic risk category was assigned."})
    if has_proprietary_blend:
        details.append({
            "name": "Proprietary blend",
            "status": "caution",
            "note": "This label hides the exact amounts, so we can't total your caffeine or zinc. Ask your trainer.",
        })
    return details


def calculate_label_score(
    matched,
    bad_ingredients,
    good_ingredients,
    has_proprietary_blend,
    risk_ingredients=None,
    readable=True,
    allergen_alerts=None,
) -> dict:
    score = 60
    factors = [{"label": "Starting label score", "points": 60, "reason": "Every scan starts at 60 points."}]
    if matched:
        score += 25
        factors.append({"label": "Exact certification match", "points": 25, "reason": "The brand and product matched a connected registry."})
    elif readable:
        score -= 15
        factors.append({"label": "No exact certification match", "points": -15, "reason": "No exact brand and product match was found."})
    else:
        score -= 20
        factors.append({"label": "Label could not be fully read", "points": -20, "reason": "A full readable label is needed to check the product and ingredients."})

    good_count = min(len(set(good_ingredients or [])), 5)
    if good_count:
        points = good_count * 3
        score += points
        factors.append({"label": "Recognized ingredients", "points": points, "reason": f"{good_count} recognized ingredient(s) added 3 points each."})

    bad_count = len(set(bad_ingredients or []))
    if bad_count:
        points = -min(bad_count * 60, 100)
        score += points
        factors.append({"label": "Flagged ingredients", "points": points, "reason": f"{bad_count} flagged ingredient(s) were detected on the visible label."})

    risk_count = min(len(set(risk_ingredients or [])), 3)
    if risk_count:
        points = -risk_count * 10
        score += points
        factors.append({"label": "Ingredients needing review", "points": points, "reason": f"{risk_count} stimulant or botanical ingredient(s) need trainer review."})

    if has_proprietary_blend:
        score -= 10
        factors.append({"label": "Proprietary blend", "points": -10, "reason": "Exact ingredient amounts are hidden."})

    allergy_count = len(set(allergen_alerts or []))
    if allergy_count:
        points = -min(allergy_count * 25, 75)
        score += points
        factors.append({"label": "Personal allergen match", "points": points, "reason": "A saved allergy matched a visible ingredient or allergen statement."})

    score = max(0, min(score, 100))
    tier = "STRONG LABEL SIGNAL" if score >= 80 else ("MIXED LABEL SIGNAL" if score >= 50 else "LOW LABEL SIGNAL")
    return {
        "score": score,
        "tier": tier,
        "factors": factors,
        "disclaimer": "This is a label and registry screening score, not a guarantee that a product is safe or free from contamination.",
    }

def _safe_float(val, default=0.0) -> float:
    try:
        number = float(val) if val not in (None, "") else default
        return number if math.isfinite(number) else default
    except (ValueError, TypeError, OverflowError):
        return default


def _safe_int(val, default=0) -> int:
    try:
        return int(float(val)) if val not in (None, "") else default
    except (ValueError, TypeError, OverflowError):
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
    age = _safe_int(rows.get("age_years"), 0)
    base["age_years"] = age or None
    base["age_required"] = age <= 0
    base["allergies"] = parse_allergies(rows.get("allergies", ""))
    if not age or age < 12:
        base["caffeine_mg"] = 0
    elif age and age <= 18:
        base["caffeine_mg"] = 100
    else:
        base["caffeine_mg"] = 400
    if not age or age <= 3:
        base["zinc_mg"] = 7
    elif age <= 8:
        base["zinc_mg"] = 12
    elif age <= 13 and age > 0:
        base["zinc_mg"] = 23
    elif age <= 18 and age > 0:
        base["zinc_mg"] = 34
    else:
        base["zinc_mg"] = 40
    # Caffeine and zinc are age-based general limits.
    for k in ("protein_supp_g", "non_rx_count"):
        if k in rows:
            base[k] = _safe_float(rows[k], base[k])
    return base


# ---------------- AUTH ENDPOINTS ----------------

@app.route("/auth/signup", methods=["POST"])
def signup():
    d = request.get_json(silent=True) or {}
    if not isinstance(d, dict):
        return jsonify({"error": "Invalid signup request."}), 400
    name = str(d.get("name") or "").strip()
    email = str(d.get("email") or "").strip().lower()
    password = d.get("password") or ""
    role = str(d.get("role") or "athlete").strip().lower()
    team_code_in = str(d.get("team_code") or "").strip().upper()
    age_years = _safe_int(d.get("age_years"), 0)
    allergies = str(d.get("allergies") or "").strip()

    if not name or len(name) > 100 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not isinstance(password, str) or not 6 <= len(password) <= 256:
        return jsonify({"error": "Name, valid email, and a password (6+ chars) are required."}), 400
    if role not in ("athlete", "coach"):
        return jsonify({"error": "Role must be athlete or coach."}), 400
    if role == "athlete" and not 1 <= age_years <= 100:
        return jsonify({"error": "Enter your age from 1 to 100 to set your daily intake guidance."}), 400
    if len(allergies) > 400:
        return jsonify({"error": "Allergy notes must be 400 characters or fewer."}), 400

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
            if role == "athlete":
                cur.execute(
                    "INSERT INTO user_settings (user_id, key, value) VALUES (%s, %s, %s), (%s, %s, %s)",
                    (user_id, "age_years", str(age_years), user_id, "allergies", allergies),
                )
        conn.commit()

    session["user_id"] = user_id
    return jsonify({
        "user": {"id": user_id, "email": email, "name": name, "role": role, "team_code": team_code}
    }), 201


@app.route("/auth/login", methods=["POST"])
def login():
    d = request.get_json(silent=True) or {}
    if not isinstance(d, dict):
        return jsonify({"error": "Invalid login request."}), 400
    email = str(d.get("email") or "").strip().lower()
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
    return jsonify({"status": "ok", "registry_count": len(load_registry()), "database_configured": bool(DATABASE_URL)})


@app.errorhandler(413)
def request_too_large(_error):
    return jsonify({"error": "Image uploads must be 24 MB or smaller."}), 413


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    if isinstance(error, HTTPException):
        return error.get_response()
    error_id = secrets.token_hex(4)
    app.logger.exception("Unhandled request error id=%s path=%s", error_id, request.path)
    message = (
        f"Scan failed on the server (reference {error_id}). Check the Render logs for the matching traceback."
        if request.path == "/scan"
        else f"Server error (reference {error_id}). Check the Render logs for the matching traceback."
    )
    return jsonify({
        "error": message,
        "error_id": error_id,
    }), 500


@app.route("/recheck", methods=["POST"])
def recheck():
    """Re-runs registry matching when a user manually edits a misread brand/product name."""
    d = request.get_json(silent=True) or {}
    if not isinstance(d, dict):
        return jsonify({"error": "Invalid re-check request."}), 400
    brand = str(d.get("brand") or "").strip()
    product = str(d.get("product") or "").strip()
    bad_terms = d.get("flagged_terms") or []
    good_terms = d.get("good_ingredients") or []
    risk_terms = d.get("risk_terms") or []
    has_prop = bool(d.get("has_proprietary_blend", False))

    matched = match_registry_structured(brand, product)
    readable = bool(brand and product) and bool(d.get("label_readable", True))
    allergy_alerts = d.get("allergy_alerts") if isinstance(d.get("allergy_alerts"), list) else []
    screening_score = calculate_label_score(matched, bad_terms, good_terms, has_prop, risk_terms, readable, allergy_alerts)
    verified = bool(matched and not bad_terms and readable)

    if bad_terms:
        status, headline, message = "RED", "BANNED INGREDIENT FOUND", "A flagged or prohibited ingredient was detected. Do not use this product; ask your trainer."
    elif matched:
        details = _certification_details(matched, brand, product)
        status, headline, message = "GREEN", "CERTIFIED", f"Exact product match found: {details['brand']} {details['product_name']} ({details['certifier']})."
    else:
        status, headline, message = (
            "YELLOW",
            "NOT VERIFIED — ASK YOUR TRAINER",
            f"{brand} {product} was not found as an exact product match in the connected registries.",
        )

    return jsonify({
        "status": status,
        "verified": verified,
        "headline": headline,
        "message": message,
        "detected_brand": brand,
        "detected_product": product,
        "certifier": matched.get("certifier") or matched.get("cert") if matched else None,
        "registry_match": _certification_details(matched, brand, product),
        "screening_score": screening_score,
        "allergy_alerts": allergy_alerts,
    })


@app.route("/scan", methods=["POST"])
def scan():
    front_file = request.files.get("front_image")
    ing_file = request.files.get("ingredients_image")
    if not front_file or not ing_file:
        return jsonify({"error": "Upload both the front label and ingredients photo."}), 400
    allowed_mimes = {"image/jpeg", "image/png", "image/webp"}
    for file in (front_file, ing_file):
        if file.mimetype not in allowed_mimes:
            return jsonify({"error": "Use JPEG, PNG, or WebP label photos."}), 400

    try:
        front_bytes = front_file.read()
        ing_bytes = ing_file.read()
        vision = analyze_labels_with_vision(
            front_bytes, front_file.mimetype or "image/png",
            ing_bytes, ing_file.mimetype or "image/png",
        )
        if not isinstance(vision, dict):
            raise RuntimeError("The Gemini API returned an invalid label-analysis response. Please retry the scan.")
    except Exception as exc:
        app.logger.error("Vision AI failed: %s", exc)
        return jsonify({
            "error": str(exc) if isinstance(exc, RuntimeError) else "Our label scanner is briefly unavailable. Please retry in a moment or check the photo lighting.",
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
    risk_terms = find_terms(ing_text, RISK_TERMS)
    good_terms = find_terms(ing_text, set(INGREDIENT_INFO.keys()))
    ingredient_details = build_ingredient_details([str(i) for i in ing_list], bad_terms, risk_terms, good_terms, has_prop)

    readable = bool(brand and product and ing_text) and not bool(vision.get("unreadable", False))
    matched = match_registry_structured(brand, product) if readable else None
    user = current_user()
    today = datetime.now().strftime("%Y-%m-%d")
    servings = max(0.25, min(20.0, _safe_float(request.form.get("servings"), 1.0)))
    est_caff = 0.0 if has_prop else max(0.0, _safe_float(vision.get("estimated_caffeine_mg")))
    est_zinc = 0.0 if has_prop else max(0.0, _safe_float(vision.get("estimated_zinc_mg")))
    est_prot = max(0.0, _safe_float(vision.get("estimated_protein_g")))

    existing_logs = []
    if user:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT product_name, caffeine_mg, zinc_mg, protein_supp_g FROM logs WHERE date_str = %s AND user_id = %s ORDER BY id ASC",
                    (today, user["id"]),
                )
                existing_logs = [dict(row) for row in cur.fetchall()]

    thresholds = get_active_thresholds(user["id"] if user else None)
    allergen_source = " ".join([
        ing_text,
        str(vision.get("allergen_statement") or ""),
        " ".join(str(item) for item in vision.get("declared_allergens", []) if item),
    ])
    allergen_alerts = detect_profile_allergens(thresholds.get("allergies", []), allergen_source)
    screening_score = calculate_label_score(matched, bad_terms, good_terms, has_prop, risk_terms, readable, allergen_alerts)
    recommendations = get_recommendations(ing_text, brand, product, limit=3, flagged_terms=bad_terms, user_allergies=thresholds.get("allergies", []))
    totals_before = {
        "caffeine_mg": sum(_safe_float(row["caffeine_mg"]) for row in existing_logs),
        "zinc_mg": sum(_safe_float(row["zinc_mg"]) for row in existing_logs),
        "protein_supp_g": sum(_safe_float(row["protein_supp_g"]) for row in existing_logs),
    }
    intake = {"caffeine_mg": est_caff * servings, "zinc_mg": est_zinc * servings, "protein_supp_g": est_prot * servings}
    exceeded = [key for key in intake if totals_before[key] + intake[key] > thresholds[key]]
    over_limit_products = []
    for key in exceeded:
        running = 0.0
        for row in existing_logs:
            prior = running
            running += _safe_float(row[key])
            if prior <= thresholds[key] < running:
                over_limit_products.append(row["product_name"])
                break
        if totals_before[key] <= thresholds[key] < totals_before[key] + intake[key]:
            over_limit_products.append(f"{brand} {product}".strip())
    over_limit_products = list(dict.fromkeys(name for name in over_limit_products if name))

    if bad_terms:
        status, headline = "RED", "BANNED INGREDIENT FOUND"
        message = "A flagged or prohibited ingredient was detected. Do not use this product; ask your trainer."
    elif matched:
        status, headline = "GREEN", "CERTIFIED"
        certifier = str(matched.get("certifier") or matched.get("cert") or "certified")
        message = f"Exact product match found: {matched.get('brand', '')} {_get_item_name(matched)} ({certifier})."
    else:
        status, headline = "YELLOW", "NOT VERIFIED - ASK YOUR TRAINER"
        message = "The label was unreadable or no exact product match was found in the connected certification registries."

    certification = _certification_details(matched, brand, product)
    intake_warning = None
    if exceeded:
        limit_names = {"caffeine_mg": "caffeine", "zinc_mg": "zinc", "protein_supp_g": "supplement protein"}
        intake_warning = "Over the general limit for " + ", ".join(limit_names.get(key, key) for key in exceeded)
    food_alternatives = FOOD_ALTERNATIVES if bad_terms or exceeded else {"low_risk": [], "watch": []}
    food_swaps = []
    if bad_terms or exceeded:
        food_swaps = BUDGET_FOOD_SWAPS["energy"] + BUDGET_FOOD_SWAPS["protein"] + BUDGET_FOOD_SWAPS["vitamins"]

    review_share_url = None
    if user and user["role"] == "athlete" and status != "GREEN":
        share_token = secrets.token_urlsafe(24)
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO trainer_reviews
                       (share_token, team_code, athlete_id, athlete_name, product_name, verdict, certifier, created_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                    (share_token, user["team_code"], user["id"], user["name"], f"{brand} {product}".strip(), headline, certification["certifier"] if certification else None, datetime.now().astimezone().isoformat(timespec="seconds")),
                )
            conn.commit()
        review_share_url = f"{request.host_url.rstrip('/')}/trainer/{share_token}"

    verified = bool(matched and not bad_terms and readable)
    return jsonify({
        "status": status,
        "verified": verified,
        "headline": headline,
        "message": message,
        "detected_brand": brand,
        "detected_product": product,
        "label_readable": readable,
        "certifier": certification["certifier"] if certification else None,
        "registry_match": certification,
        "flagged_terms": bad_terms,
        "risk_terms": risk_terms,
        "good_ingredients": good_terms,
        "allergy_alerts": allergen_alerts,
        "profile_allergies": thresholds.get("allergies", []),
        "ingredient_details": ingredient_details,
        "has_proprietary_blend": has_prop,
        "proprietary_blend_warning": "This label hides the exact amounts, so we can't total your caffeine or zinc. Ask your trainer." if has_prop else None,
        "screening_score": screening_score,
        "recommendations": recommendations[:3],
        "homemade_alternatives": [
            item for item in HOMEMADE_ALTERNATIVES
            if not detect_profile_allergens(thresholds.get("allergies", []), item["ingredients"])
        ][:3],
        "food_alternatives": food_alternatives,
        "food_swaps": food_swaps,
        "intake_warning": intake_warning,
        "exceeded_limits": exceeded,
        "over_limit_products": over_limit_products,
        "servings": servings,
        "nutrition_estimate": {"caffeine_mg": est_caff, "zinc_mg": est_zinc, "protein_g": est_prot},
        "daily_totals": {
            "caffeine_mg": totals_before["caffeine_mg"] + intake["caffeine_mg"],
            "zinc_mg": totals_before["zinc_mg"] + intake["zinc_mg"],
        },
        "thresholds": thresholds,
        "trainer_share_url": review_share_url,
        "review_requested": bool(review_share_url),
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
        cert = str((matched or {}).get("certifier") or (matched or {}).get("cert") or "").lower()
        cached_lots = matched.get("lots") if matched and "nsf certified for sport" in cert else None
        nsf_result = verify_lot_against_nsf(brand, product, lot_code, cached_lots)
        if nsf_result.get("lot_verified"):
            result = nsf_result
        else:
            sport_result = verify_lot_against_informed_sport(brand, product, lot_code)
            if sport_result.get("lot_verified"):
                result = sport_result
            else:
                bscg_match = match_registry_structured(brand, product, "bscg certified drug free")
                bscg_result = verify_lot_against_bscg(brand, product, lot_code, bscg_match.get("lots") if bscg_match else None)
                result = bscg_result if bscg_result.get("lot_verified") else {
                "lot_verified": False,
                "source": "nsf_informed_sport_bscg",
                "lot_code": lot_code,
                "message": (
                    "This lot was not confirmed automatically by NSF, Informed Sport, or BSCG. "
                    f"The registry match is {cert.title() if cert else 'unconfirmed'}; check the exact product and batch at the official listings."
                ),
                "nsf_verify_url": nsf_result.get("verify_url"),
                "informed_sport_verify_url": sport_result.get("verify_url"),
                "bscg_verify_url": bscg_result.get("verify_url"),
            }
        return jsonify(result)
    except Exception as exc:
        app.logger.error("Lot verification failed: %s", exc)
        return jsonify({
            "lot_verified": False,
            "message": f"Could not verify lot {lot_code} automatically. Please check NSF directly.",
            "verify_url": "https://www.nsfsport.com/certified-products/",
        })


@app.route("/trainer/<share_token>")
def trainer_share_page(share_token: str):
    return send_from_directory(app.static_folder, "trainer.html")


@app.route("/trainer-reviews", methods=["POST"])
@login_required
def create_trainer_review(user):
    if user["role"] != "athlete":
        return jsonify({"error": "Only athletes can send trainer review requests."}), 403
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid review request."}), 400
    product_name = str(data.get("product_name") or "").strip()[:200]
    verdict = str(data.get("verdict") or "NOT VERIFIED").strip()[:100]
    certifier = str(data.get("certifier") or "").strip()[:100] or None
    if not product_name:
        return jsonify({"error": "Product name is required."}), 400
    token = secrets.token_urlsafe(24)
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO trainer_reviews
                   (share_token, team_code, athlete_id, athlete_name, product_name, verdict, certifier, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (token, user["team_code"], user["id"], user["name"], product_name, verdict, certifier, datetime.now().astimezone().isoformat(timespec="seconds")),
            )
        conn.commit()
    return jsonify({"share_url": f"{request.host_url.rstrip('/')}/trainer/{token}"}), 201


@app.route("/api/trainer/<share_token>", methods=["GET"])
def trainer_share_get(share_token: str):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT product_name, verdict, certifier, question, answer, lot_code, lot_photo_at, created_at, answered_at FROM trainer_reviews WHERE share_token = %s",
                (share_token,),
            )
            row = cur.fetchone()
    if not row:
        return jsonify({"error": "Trainer link not found."}), 404
    return jsonify(dict(row))


@app.route("/api/trainer/<share_token>/lot-photo", methods=["GET"])
def trainer_share_lot_photo(share_token: str):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT lot_photo, lot_photo_mime FROM trainer_reviews WHERE share_token = %s", (share_token,))
            row = cur.fetchone()
    if not row or not row["lot_photo"]:
        return jsonify({"error": "No lot photo was attached."}), 404
    return send_file(BytesIO(row["lot_photo"]), mimetype=row["lot_photo_mime"] or "image/jpeg", download_name="lot-photo")


@app.route("/api/trainer/<share_token>/question", methods=["POST"])
def trainer_share_question(share_token: str):
    question = (request.form.get("question") or "").strip()
    lot_code = (request.form.get("lot_code") or "").strip()[:100]
    lot_file = request.files.get("lot_photo")
    if not question or len(question) > 2000:
        return jsonify({"error": "Write a question (up to 2,000 characters)."}), 400
    if lot_file and lot_file.mimetype not in {"image/jpeg", "image/png", "image/webp"}:
        return jsonify({"error": "Use a JPEG, PNG, or WebP lot photo."}), 400
    photo_bytes = lot_file.read() if lot_file else None
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE trainer_reviews SET question = %s, lot_code = %s, lot_photo = %s,
                   lot_photo_mime = %s, lot_photo_at = %s WHERE share_token = %s RETURNING id""",
                (question, lot_code or None, photo_bytes, lot_file.mimetype if lot_file else None,
                 datetime.now().astimezone().isoformat(timespec="seconds") if lot_file else None, share_token),
            )
            row = cur.fetchone()
        conn.commit()
    if not row:
        return jsonify({"error": "Trainer link not found."}), 404
    return jsonify({"ok": True, "message": "Your question was sent to the trainer."})


@app.route("/trainer-reviews", methods=["GET"])
@login_required
def trainer_reviews(user):
    if user["role"] != "coach":
        return jsonify({"error": "Only trainers can view team review requests."}), 403
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, athlete_name, product_name, verdict, certifier, question, answer,
                          lot_code, lot_photo_at, (lot_photo IS NOT NULL) AS has_lot_photo, created_at, answered_at
                   FROM trainer_reviews WHERE team_code = %s ORDER BY id DESC LIMIT 100""",
                (user["team_code"],),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return jsonify({"items": rows, "pending": sum(1 for row in rows if not row["answered_at"])})


@app.route("/trainer-reviews/<int:review_id>/lot-photo", methods=["GET"])
@login_required
def trainer_review_lot_photo(user, review_id: int):
    if user["role"] != "coach":
        return jsonify({"error": "Only trainers can view team lot photos."}), 403
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT lot_photo, lot_photo_mime FROM trainer_reviews WHERE id = %s AND team_code = %s", (review_id, user["team_code"]))
            row = cur.fetchone()
    if not row or not row["lot_photo"]:
        return jsonify({"error": "No lot photo was attached."}), 404
    return send_file(BytesIO(row["lot_photo"]), mimetype=row["lot_photo_mime"] or "image/jpeg", download_name="lot-photo")


@app.route("/trainer-reviews/<int:review_id>/answer", methods=["POST"])
@login_required
def answer_trainer_review(user, review_id: int):
    if user["role"] != "coach":
        return jsonify({"error": "Only trainers can answer review requests."}), 403
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid trainer response."}), 400
    answer = str(data.get("answer") or "").strip()
    if not answer or len(answer) > 2000:
        return jsonify({"error": "Write an answer (up to 2,000 characters)."}), 400
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE trainer_reviews SET answer = %s, answered_at = %s
                   WHERE id = %s AND team_code = %s RETURNING id""",
                (answer, datetime.now().astimezone().isoformat(timespec="seconds"), review_id, user["team_code"]),
            )
            row = cur.fetchone()
        conn.commit()
    if not row:
        return jsonify({"error": "Review request not found on your team."}), 404
    return jsonify({"ok": True})


@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings(user):
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        if not isinstance(data, dict):
            return jsonify({"error": "Invalid settings request."}), 400
        with get_db() as conn:
            with conn.cursor() as cur:
                for k in ("sport", "age_years", "caffeine_mg", "zinc_mg", "protein_supp_g", "non_rx_count", "allergies"):
                    if k in data and (k == "allergies" or data[k] not in (None, "")):
                        if k == "age_years":
                            age = _safe_int(data[k], 0)
                            if not 1 <= age <= 100:
                                return jsonify({"error": "Enter an age from 1 to 100 for age-based limits."}), 400
                            data[k] = age
                        elif k == "allergies":
                            if not isinstance(data[k], str) or len(data[k]) > 400:
                                return jsonify({"error": "Allergy notes must be 400 characters or fewer."}), 400
                        cur.execute(
                            """INSERT INTO user_settings (user_id, key, value)
                               VALUES (%s, %s, %s)
                               ON CONFLICT (user_id, key) DO UPDATE SET value = EXCLUDED.value""",
                            (user["id"], k, str(data[k])),
                        )
            conn.commit()
    thresholds = get_active_thresholds(user["id"])
    return jsonify({"thresholds": thresholds, "sports": SPORT_THRESHOLDS, "food_alternatives": FOOD_ALTERNATIVES, "profile": {"allergies_text": ", ".join(thresholds.get("allergies", []))}})


@app.route("/logs", methods=["GET", "POST"])
@login_required
def logs(user):
    today = datetime.now().strftime("%Y-%m-%d")

    if request.method == "POST":
        if user["role"] != "athlete":
            return jsonify({"error": "Only athletes log daily intake."}), 403
        d = request.get_json(silent=True) if request.is_json else request.form
        d = d or {}
        if not hasattr(d, "get"):
            return jsonify({"error": "Invalid log request."}), 400
        name = str(d.get("product_name") or "").strip()
        if not name:
            return jsonify({"error": "Product name required."}), 400
        servings = max(0.25, min(20.0, _safe_float(d.get("servings"), 1.0)))
        photo = request.files.get("product_image")
        if photo and photo.mimetype not in {"image/jpeg", "image/png", "image/webp"}:
            return jsonify({"error": "Use a JPEG, PNG, or WebP product photo."}), 400
        is_non_prescribed = str(d.get("is_non_prescribed", "true")).lower() in {"1", "true", "yes", "on"}
        doctor_recommended = str(d.get("doctor_recommended", "false")).lower() in {"1", "true", "yes", "on"}
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO logs
                       (user_id, team_code, date_str, product_name, caffeine_mg, zinc_mg, protein_supp_g, is_non_prescribed, score, status, created_at, servings, doctor_recommended, product_image, product_image_mime)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (
                        user["id"],
                        user["team_code"],
                        today,
                        name,
                        _safe_float(d.get("caffeine_mg")) * servings,
                        _safe_float(d.get("zinc_mg")) * servings,
                        _safe_float(d.get("protein_supp_g")) * servings,
                        1 if is_non_prescribed else 0,
                        _safe_int(d.get("score")),
                        str(d.get("status") or "YELLOW"),
                        datetime.now().strftime("%I:%M %p"),
                        servings,
                        doctor_recommended,
                        photo.read() if photo else None,
                        photo.mimetype if photo else None,
                    ),
                )
            conn.commit()

    with get_db() as conn:
        with conn.cursor() as cur:
            if user["role"] == "coach":
                cur.execute(
                    """SELECT l.id, l.user_id, l.team_code, l.date_str, l.product_name, l.caffeine_mg,
                              l.zinc_mg, l.protein_supp_g, l.is_non_prescribed, l.score, l.status,
                              l.created_at, l.servings, l.doctor_recommended, (l.product_image IS NOT NULL) AS has_photo, u.name AS athlete_name
                       FROM logs l
                       LEFT JOIN users u ON l.user_id = u.id
                       WHERE l.team_code = %s AND l.date_str = %s
                       ORDER BY l.id DESC""",
                    (user["team_code"], today),
                )
            else:
                cur.execute(
                    """SELECT l.id, l.user_id, l.team_code, l.date_str, l.product_name, l.caffeine_mg,
                              l.zinc_mg, l.protein_supp_g, l.is_non_prescribed, l.score, l.status,
                              l.created_at, l.servings, l.doctor_recommended, (l.product_image IS NOT NULL) AS has_photo, %s AS athlete_name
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
    over_limit_products = []
    if over_limit:
        for metric in ("caffeine_mg", "zinc_mg", "protein_supp_g"):
            if totals[metric] <= thresholds[metric]:
                continue
            running = 0.0
            for item in reversed(items):
                previous = running
                running += _safe_float(item.get(metric))
                if previous <= thresholds[metric] < running:
                    over_limit_products.append(item["product_name"])
                    break
        over_limit_products = list(dict.fromkeys(over_limit_products))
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
        "over_limit_products": over_limit_products,
        "food_swaps": food_swaps[:6],
        "food_alternatives": FOOD_ALTERNATIVES,
    })


@app.route("/logs/<int:log_id>/photo", methods=["GET"])
@login_required
def log_photo(user, log_id: int):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id, team_code, product_image, product_image_mime FROM logs WHERE id = %s", (log_id,))
            row = cur.fetchone()
    if not row or not row["product_image"]:
        return jsonify({"error": "Product photo not found."}), 404
    if user["role"] == "athlete" and row["user_id"] != user["id"]:
        return jsonify({"error": "Forbidden."}), 403
    if user["role"] == "coach" and row["team_code"] != user["team_code"]:
        return jsonify({"error": "Forbidden."}), 403
    return send_file(BytesIO(row["product_image"]), mimetype=row["product_image_mime"] or "image/jpeg", download_name=f"supplement-{log_id}.jpg")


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
    if not isinstance(d, dict):
        return jsonify({"error": "Invalid comment request."}), 400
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
