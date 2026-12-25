import os
import re
import json
import time
import base64
from difflib import SequenceMatcher
import requests
from flask import Flask, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")

REGISTRY_PATH = os.path.join(os.path.dirname(__file__), "certified_registry.json")
_REGISTRY_CACHE = None

GEMINI_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]

BANNED_TERMS = {
    "dmaa",
    "1,3-dimethylamylamine",
    "dmha",
    "octodrine",
    "ephedra",
    "ephedrine",
    "sarm",
    "ostarine",
    "mk-2866",
    "ligandrol",
    "lgd-4033",
    "rad-140",
    "testolone",
    "cardarine",
    "gw-501516",
    "andarine",
    "yk-11",
    "clenbuterol",
    "yohimbine",
    "synephrine",
    "higenamine",
    "oxilofrine",
    "b-methylphenethylamine",
    "bmpea",
}

GOOD_INGREDIENTS = {
    "creatine",
    "creatine monohydrate",
    "caffeine",
    "beta-alanine",
    "carnosyn",
    "taurine",
    "arginine",
    "l-citrulline",
    "citrulline",
    "niacin",
    "vitamin b6",
    "vitamin b12",
    "methylcobalamin",
    "magnesium",
    "sodium",
    "potassium",
    "calcium",
    "citric acid",
    "whey",
    "electrolytes",
}

GENERIC_NAMES = {
    "creatine",
    "whey",
    "protein",
    "electrolytes",
    "magnesium",
    "bcaa",
    "glutamine",
    "collagen",
    "pre-workout",
    "pre workout",
    "preworkout",
    "burn",
    "energy",
    "hydration",
    "greens",
    "recovery",
    "focus",
    "daily",
    "essential",
    "original",
}


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _get_item_name(item: dict) -> str:
    return (
        item.get("name")
        or item.get("product")
        or item.get("product_name")
        or item.get("title")
        or ""
    )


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
    """Normalize and extract searchable ingredient tokens/phrases from label text."""
    cleaned = text.lower() if text else ""
    if not cleaned:
        return set()
    parts = re.split(r"[,;\n/]+", cleaned)
    tokens = set()
    for part in parts:
        part = re.sub(r"\([^)]*\)", " ", part)
        part = re.sub(r"\b\d+(\.\d+)?\s*(mg|g|mcg|iu|ml|%)\b", " ", part)
        part = re.sub(r"[^a-z\s-]", " ", part)
        part = re.sub(r"\s+", " ", part).strip()
        if len(part) >= 3:
            tokens.add(part)
    return tokens


def get_recommendations(
    scanned_ingredients_text: str,
    exclude_brand: str = "",
    exclude_name: str = "",
    limit: int = 3,
) -> list:
    """Recommend certified products ranked by shared ingredients with the scanned label."""
    registry = load_registry()
    ex_brand = clean_text(exclude_brand)
    ex_name = clean_text(exclude_name)

    scanned_set = _extract_ingredient_set(scanned_ingredients_text)
    scanned_norm = clean_text(f"{exclude_name} {scanned_ingredients_text}")
    scanned_good = {term for term in GOOD_INGREDIENTS if term in scanned_norm}
    target_ings = scanned_set | scanned_good

    if not target_ings:
        return []

    scored = []
    for item in registry:
        name = _get_item_name(item)
        brand = item.get("brand", "")
        r_name = clean_text(name)
        r_brand = clean_text(brand)

        # Skip the exact product the user just scanned
        if ex_name and ex_name in r_name and (not ex_brand or ex_brand in r_brand):
            continue

        item_ing_list = item.get("ingredients") or []
        item_ing_text = (
            ", ".join(str(i) for i in item_ing_list)
            if isinstance(item_ing_list, list)
            else str(item_ing_list)
        )
        item_ing_clean = clean_text(item_ing_text)
        item_set = _extract_ingredient_set(item_ing_text)

        shared = set()
        for ing in target_ings:
            if ing in item_set or (len(ing) >= 4 and ing in item_ing_clean):
                shared.add(ing)

        if shared:
            scored.append((len(shared), sorted(shared), item))

    scored.sort(key=lambda x: x[0], reverse=True)

    matches = []
    seen_brands = set()
    for score, shared_ings, item in scored:
        brand = item.get("brand", "")
        if brand.lower() in seen_brands:
            continue
        seen_brands.add(brand.lower())
        matches.append(
            {
                "brand": brand,
                "product_name": _get_item_name(item),
                "certifier": item.get("certifier")
                or item.get("cert")
                or "NSF Certified for Sport",
                "lots": item.get("lots") or [],
                "shared_ingredients": shared_ings[:5],
                "match_score": score,
            }
        )
        if len(matches) >= limit:
            break

    return matches


def analyze_labels_with_vision(
    front_bytes: bytes,
    front_mime: str,
    ing_bytes: bytes,
    ing_mime: str,
) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    prompt = """You are reading two photos of a dietary supplement:
Image 1: Front label of the product.
Image 2: Supplement facts / ingredients panel.

Extract the information accurately into ONLY valid JSON (no markdown fences) with this exact schema:
{
  "brand": "exact brand name from the front label, or empty string if unreadable",
  "product_name": "exact product name from the front label (e.g. 'C4 Sport', 'Pre-Workout'), without flavor names",
  "raw_front_text": "brief text visible on the front label",
  "ingredients": ["list", "of", "all", "visible", "ingredient", "names", "from", "image", "2"],
  "has_proprietary_blend": true or false
}"""

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": front_mime or "image/png",
                            "data": base64.b64encode(front_bytes).decode("utf-8"),
                        }
                    },
                    {
                        "inline_data": {
                            "mime_type": ing_mime or "image/png",
                            "data": base64.b64encode(ing_bytes).decode("utf-8"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
        },
    }

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }

    last_error = None
    resp = None

    for model_name in GEMINI_MODELS:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent"
        )
        for attempt in range(2):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=22)
            except requests.Timeout:
                last_error = f"{model_name} timed out after 22 seconds."
                break
            except requests.RequestException as exc:
                last_error = f"{model_name} network error: {exc}"
                break

            if resp.status_code == 200:
                break
            if resp.status_code in (429, 503):
                last_error = f"{model_name} HTTP {resp.status_code}: {resp.text[:200]}"
                if attempt == 0:
                    time.sleep(1.5)
                    continue
                break
            raise RuntimeError(f"Vision API HTTP {resp.status_code}: {resp.text[:250]}")

        if resp is not None and resp.status_code == 200:
            break

    if resp is None or resp.status_code != 200:
        raise RuntimeError(last_error or "Vision API temporarily unavailable.")

    data = resp.json()
    try:
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"Unexpected Vision API response: {str(data)[:250]}") from exc

    raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
    return json.loads(raw_text)


def _similar(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def match_registry_structured(brand_in: str, product_in: str) -> dict | None:
    b_clean = clean_text(brand_in)
    p_clean = clean_text(product_in)
    if not p_clean and not b_clean:
        return None

    best_item = None
    best_score = 0.0

    for item in load_registry():
        r_brand = clean_text(item.get("brand", ""))
        r_name = clean_text(_get_item_name(item))
        if not r_name:
            continue

        prod_sim = _similar(p_clean, r_name)
        if p_clean and (p_clean in r_name or r_name in p_clean):
            prod_sim = max(prod_sim, 0.88)

        brand_sim = _similar(b_clean, r_brand) if (b_clean and r_brand) else 0.0
        if b_clean and r_brand and (b_clean in r_brand or r_brand in b_clean):
            brand_sim = max(brand_sim, 0.90)

        is_generic = r_name in GENERIC_NAMES or len(r_name.split()) <= 1
        if r_brand and brand_sim < 0.78:
            if is_generic or prod_sim < 0.92:
                continue

        combined_score = (prod_sim * 0.65) + (brand_sim * 0.35)
        if prod_sim >= 0.80 and combined_score > best_score:
            best_score = combined_score
            best_item = item

    return best_item if best_score >= 0.78 else None


def find_terms(text: str, term_set: set) -> list:
    normalized = clean_text(text)
    found = []
    for term in term_set:
        if re.search(rf"\b{re.escape(term)}\b", normalized):
            found.append(term.upper())
    return sorted(found)


def calculate_label_score(
    matched: dict | None,
    bad_ingredients: list,
    good_ingredients: list,
    has_proprietary_blend: bool,
) -> dict:
    if bad_ingredients:
        return {
            "score": 0,
            "tier": "HIGH RISK",
            "label": "Label Screening Score",
            "disclaimer": (
                "Banned term(s) detected on the visible label. "
                "Do not use without trainer approval."
            ),
        }

    score = 50
    if matched:
        score += 40
    score += min(len(good_ingredients) * 2, 10)
    if has_proprietary_blend:
        score -= 20

    score = max(5, min(score, 95))

    if score >= 85:
        tier = "LOW LABEL RISK"
    elif score >= 45:
        tier = "CAUTION — UNVERIFIED"
    else:
        tier = "ELEVATED CAUTION"

    return {
        "score": score,
        "tier": tier,
        "label": "Label Screening Score",
        "disclaimer": (
            "Reflects visible label text and registry status only—not a true "
            "probability that the product is free of undeclared ingredients."
        ),
    }


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/health")
def health():
    return jsonify(
        {
            "status": "ok",
            "gemini_key_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
            "registry_count": len(load_registry()),
        }
    )


@app.route("/registry")
def registry():
    return jsonify(load_registry())


@app.route("/scan", methods=["POST"])
def scan():
    front_file = request.files.get("front_image")
    ing_file = request.files.get("ingredients_image")

    if not front_file or not ing_file:
        return (
            jsonify(
                {"error": "Please upload both the front label and ingredients photo."}
            ),
            400,
        )

    front_bytes = front_file.read()
    ing_bytes = ing_file.read()
    front_mime = front_file.mimetype or "image/png"
    ing_mime = ing_file.mimetype or "image/png"

    try:
        vision = analyze_labels_with_vision(
            front_bytes, front_mime, ing_bytes, ing_mime
        )
    except Exception as exc:
        app.logger.error("Vision AI failed: %s", exc)
        err_text = str(exc)
        if (
            "503" in err_text
            or "429" in err_text
            or "UNAVAILABLE" in err_text
            or "timed out" in err_text
        ):
            return (
                jsonify(
                    {
                        "error": "The scanner is busy right now. Please wait a few seconds and tap Check This Tub again.",
                        "retryable": True,
                    }
                ),
                503,
            )
        return (
            jsonify(
                {
                    "error": "Could not read those photos. Try clearer, well-lit shots and scan again."
                }
            ),
            502,
        )

    brand_detected = str(vision.get("brand") or "").strip()
    product_detected = str(vision.get("product_name") or "").strip()
    ingredients_list = vision.get("ingredients") or []
    ing_text = ", ".join(str(i) for i in ingredients_list)
    front_text = str(
        vision.get("raw_front_text") or f"{brand_detected} {product_detected}"
    ).strip()
    has_proprietary_blend = bool(vision.get("has_proprietary_blend", False))

    bad_ingredients = find_terms(ing_text, BANNED_TERMS)
    good_ingredients = find_terms(ing_text, GOOD_INGREDIENTS)
    matched = match_registry_structured(brand_detected, product_detected)
    recommendations = get_recommendations(
        scanned_ingredients_text=ing_text,
        exclude_brand=brand_detected,
        exclude_name=product_detected,
    )

    if bad_ingredients:
        label_risk = "HIGH RISK"
    elif not matched or has_proprietary_blend:
        label_risk = "CAUTION"
    else:
        label_risk = "LOW LABEL RISK"

    screening_score = calculate_label_score(
        matched, bad_ingredients, good_ingredients, has_proprietary_blend
    )

    base_payload = {
        "detected_brand": brand_detected,
        "detected_product": product_detected,
        "flagged_terms": bad_ingredients,
        "good_ingredients": good_ingredients,
        "has_proprietary_blend": has_proprietary_blend,
        "screening_score": screening_score,
        "recommendations": recommendations,
        "label_screening": {
            "risk_level": label_risk,
            "banned_count": len(bad_ingredients),
            "good_count": len(good_ingredients),
            "note": (
                "Based only on text visible on the label. "
                "Unverified supplements cannot be given a safety percentage because "
                "undeclared ingredients may not appear on the label."
            ),
        },
        "front_text": front_text,
        "ingredients_text": ing_text,
    }

    if bad_ingredients:
        return jsonify(
            {
                **base_payload,
                "status": "RED",
                "headline": "Banned ingredient found",
                "message": (
                    f"Flagged term(s) detected on {brand_detected} {product_detected}: "
                    f"{', '.join(bad_ingredients)}. Do not use without trainer approval."
                ),
                "certifier": None,
                "last_checked": None,
            }
        )

    if matched:
        return jsonify(
            {
                **base_payload,
                "status": "GREEN",
                "headline": "Certified",
                "message": (
                    f"Match found: {matched.get('brand', '')} {_get_item_name(matched)}. "
                    "Always double-check your exact lot number on the certifier's official site."
                ),
                "certifier": matched.get("certifier", "Third-party certifier"),
                "last_checked": matched.get("last_checked", "Not recorded"),
            }
        )

    return jsonify(
        {
            **base_payload,
            "status": "YELLOW",
            "headline": "Not verified, ask your trainer",
            "message": (
                f"Detected {brand_detected} {product_detected}. No banned terms from our list "
                "appeared on the label, but this product is not a match in our verified registry."
            ),
            "certifier": None,
            "last_checked": None,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)