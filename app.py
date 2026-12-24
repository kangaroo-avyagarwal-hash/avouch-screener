import json
import os
import re
from pathlib import Path
from flask import Flask, jsonify, render_template, request

app = Flask(__name__, template_folder="static")

BASE_DIR = Path(__file__).resolve().parent
REGISTRY_PATH = BASE_DIR / "certified_registry.json"

BANNED_TERMS = [
    "dmha", "dmaa", "1,3-dimethylamylamine", "2-aminoisoheptane", "octodrine",
    "sarm", "ostarine", "mk-2866", "ligandrol", "lgd-4033", "rad-140",
    "testolone", "cardarine", "gw-501516", "andarine", "s-4", "yk-11",
    "ibuta-moren", "mk-677", "ibutamoren", "ephedrine", "ephedra",
    "synephrine", "higenamine", "hordenine", "oxilofrine", "methylsynephrine",
    "phenethylamine", "bmpea", "dehydroepiandrosterone", "dhea", "androstenedione",
    "prohormone", "clenbuterol", "tadalafil", "sildenafil", "sibutramine",
]

GOOD_INGREDIENTS = [
    "creatine monohydrate", "creatine", "beta-alanine", "citrulline",
    "l-citrulline", "caffeine", "l-theanine", "taurine", "tyrosine",
    "whey protein", "whey isolate", "casein", "bcaa", "eaa", "glutamine",
    "electrolytes", "sodium", "potassium", "magnesium", "zinc", "vitamin d",
    "vitamin b12", "omega-3", "epa", "dha", "fish oil", "collagen",
]

CATEGORY_KEYWORDS = {
    "creatine": ["creatine", "monohydrate", "hcl", "creapure"],
    "preworkout": ["pre-workout", "pre workout", "preworkout", "energy", "caffeine", "pump", "c4"],
    "protein": ["protein", "whey", "isolate", "casein", "collagen", "plant based"],
    "hydration": ["hydration", "electrolyte", "hydrate", "sodium", "potassium"],
    "recovery": ["bcaa", "amino", "eaa", "glutamine", "recovery", "sleep", "tart cherry"],
    "omega": ["omega", "fish oil", "epa", "dha"],
    "vitamins": ["vitamin", "multi", "magnesium", "zinc", "greens", "iron"],
}


def clean_text(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.lower()).strip()


def _get_item_name(item: dict) -> str:
    return item.get("product_name") or item.get("name") or item.get("product") or ""


def load_registry() -> list:
    if not REGISTRY_PATH.exists():
        return []
    try:
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("products") or data.get("items") or []
    except Exception:
        return []
    return []


def infer_category(product_name: str, ingredients_text: str) -> str:
    combined = clean_text(f"{product_name} {ingredients_text}")
    for cat, keywords in CATEGORY_KEYWORDS.items():
        if any(kw in combined for kw in keywords):
            return cat
    return "general"


def get_recommendations(category: str, exclude_name: str = "", limit: int = 3) -> list:
    registry = load_registry()
    matches = []
    seen_brands = set()
    ex_clean = clean_text(exclude_name)

    for item in registry:
        name = _get_item_name(item)
        brand = item.get("brand", "")
        if ex_clean and ex_clean in clean_text(name):
            continue
        item_ings = " ".join(item.get("ingredients") or [])
        item_cat = item.get("category") or infer_category(name, item_ings)
        if item_cat == category:
            if brand.lower() in seen_brands:
                continue
            seen_brands.add(brand.lower())
            matches.append({
                "brand": brand,
                "product_name": name,
                "cert": item.get("cert") or item.get("certifier") or "Third-party certified",
                "lots": item.get("lots") or [],
            })
            if len(matches) >= limit:
                break

    # Fallback if no category match exists
    if not matches:
        for item in registry[:limit]:
            matches.append({
                "brand": item.get("brand", ""),
                "product_name": _get_item_name(item),
                "cert": item.get("cert") or item.get("certifier") or "Third-party certified",
                "lots": item.get("lots") or [],
            })
    return matches


def find_registry_match(query_text: str) -> dict | None:
    cleaned = clean_text(query_text)
    if not cleaned:
        return None
    for item in load_registry():
        name = clean_text(_get_item_name(item))
        brand = clean_text(item.get("brand", ""))
        if name and (name in cleaned or (brand and brand in cleaned and any(tok in cleaned for tok in name.split() if len(tok) > 3))):
            return item
    return None


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/registry")
def registry_endpoint():
    return jsonify(load_registry())


@app.route("/scan", methods=["POST"])
def scan():
    payload = request.get_json(silent=True) or {}
    product_detected = (payload.get("product_name") or payload.get("query") or "").strip()
    ing_text = (payload.get("ingredients") or payload.get("ocr_text") or "").strip()
    combined = clean_text(f"{product_detected} {ing_text}")

    flagged_terms = [term for term in BANNED_TERMS if re.search(rf"\b{re.escape(term)}\b", combined)]
    good_found = [term for term in GOOD_INGREDIENTS if term in combined]
    has_prop_blend = bool(re.search(r"proprietary\s+blend|matrix|complex", combined))

    category = infer_category(product_detected, ing_text)
    recommendations = get_recommendations(category, product_detected)

    base_payload = {
        "product_name": product_detected or "Scanned Supplement",
        "category": category,
        "flagged_terms": flagged_terms,
        "good_ingredients": good_found,
        "has_proprietary_blend": has_prop_blend,
        "recommendations": recommendations,
        "verified_lots": [],
    }

    if flagged_terms:
        return jsonify({
            **base_payload,
            "status": "RED",
            "headline": "High Risk",
            "message": f"Flagged banned or restricted substance(s) detected: {', '.join(flagged_terms)}.",
            "certifier": "None",
            "last_checked": "Not applicable",
        })

    matched = find_registry_match(f"{product_detected} {ing_text}")
    if matched:
        return jsonify({
            **base_payload,
            "status": "GREEN",
            "headline": "Certified",
            "message": (
                f"Match found: {matched.get('brand', '')} {_get_item_name(matched)}. "
                "Always double-check your exact lot number on the certifier's official site."
            ),
            "certifier": matched.get("certifier") or matched.get("cert") or "Third-party certifier",
            "last_checked": matched.get("last_checked", "Not recorded"),
            "verified_lots": matched.get("lots") or [],
        })

    return jsonify({
        **base_payload,
        "status": "YELLOW",
        "headline": "Unverified",
        "message": (
            "No banned terms detected in the provided text, but this product was not found "
            "in the certified registry. Check the tub for a third-party seal and verify the lot number."
        ),
        "certifier": "Not found",
        "last_checked": "Not recorded",
    })


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))