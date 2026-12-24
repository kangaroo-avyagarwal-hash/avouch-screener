import os
import re
import json
from difflib import SequenceMatcher
from concurrent.futures import ThreadPoolExecutor
import requests
from flask import Flask, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")

REGISTRY_PATH = os.path.join(os.path.dirname(__file__), "certified_registry.json")
_REGISTRY_CACHE = None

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

BLEND_KEYWORDS = (
    "proprietary",
    "energy blend",
    "performance blend",
    "matrix",
    "complex blend",
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Fix common OCR misreads of stylized logos (e.g. "04 sport" -> "c4 sport")
    text = re.sub(r"\b[0og]4\s+sport\b", "c4 sport", text)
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


def _call_ocr_space(
    filename: str,
    file_bytes: bytes,
    mimetype: str,
    api_key: str,
    engine: str,
) -> str:
    response = requests.post(
        "https://api.ocr.space/parse/image",
        files={"file": (filename, file_bytes, mimetype)},
        data={
            "language": "eng",
            "isOverlayRequired": "false",
            "OCREngine": engine,
            "scale": "true",
        },
        headers={**HEADERS, "apikey": api_key},
        timeout=20,
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"OCR API returned HTTP {response.status_code}: {response.text[:200]}"
        )

    payload = response.json()
    if payload.get("IsErroredOnProcessing"):
        err_msg = payload.get("ErrorMessage") or "Unknown OCR processing error"
        if isinstance(err_msg, list):
            err_msg = "; ".join(str(m) for m in err_msg)
        raise RuntimeError(err_msg)

    parsed_results = payload.get("ParsedResults") or []
    return "\n".join(r.get("ParsedText", "") for r in parsed_results).strip()


def ocr_bytes(filename: str, file_bytes: bytes, mimetype: str) -> str:
    api_key = os.getenv("OCR_SPACE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OCR_SPACE_API_KEY environment variable is not set.")

    if not file_bytes:
        raise RuntimeError("One of the uploaded images is empty.")

    last_error = None
    for engine in ("2", "1"):
        try:
            text = _call_ocr_space(filename, file_bytes, mimetype, api_key, engine)
            if text:
                return text
        except Exception as exc:
            last_error = exc
            if "403" in str(exc) or "401" in str(exc):
                raise RuntimeError(str(exc)) from exc

    if last_error:
        raise RuntimeError(str(last_error))
    return ""


def find_terms(text: str, term_set: set) -> list:
    normalized = clean_text(text)
    found = []
    for term in term_set:
        if re.search(rf"\b{re.escape(term)}\b", normalized):
            found.append(term.upper())
    return sorted(found)


def fuzzy_in_text(
    target: str,
    text: str,
    text_ns: str,
    text_words: list,
    word_set: set,
    threshold: float = 0.84,
) -> bool:
    if not target or not text:
        return False
    # Fast exact checks first
    if re.search(rf"\b{re.escape(target)}\b", text):
        return True
    target_ns = target.replace(" ", "").replace("-", "")
    if len(target_ns) >= 5 and target_ns in text_ns:
        return True

    target_words = target.split()
    window = len(target_words)
    if window == 0 or len(text_words) < window:
        return False

    # Fast pre-filter: skip slow SequenceMatcher unless at least one word overlaps
    has_word_overlap = any(w in word_set for w in target_words if len(w) >= 3)
    if not has_word_overlap:
        return False

    target_len = len(target)
    for i in range(len(text_words) - window + 1):
        chunk = " ".join(text_words[i : i + window])
        if abs(len(chunk) - target_len) > max(3, int(target_len * 0.25)):
            continue
        if SequenceMatcher(None, target, chunk).ratio() >= threshold:
            return True
    return False


def check_registry(front_text: str, ing_text: str) -> dict | None:
    combined = clean_text(f"{front_text} {ing_text}")
    text_ns = combined.replace(" ", "").replace("-", "")
    text_words = combined.split()
    word_set = set(text_words)

    for item in load_registry():
        brand = clean_text(item.get("brand", ""))
        name = clean_text(_get_item_name(item))
        aliases = [clean_text(a) for a in item.get("aliases", [])]
        candidates = [c for c in ([name] + aliases) if c]

        # If there is no brand, never allow a generic or short match
        brand_found = (
            fuzzy_in_text(brand, combined, text_ns, text_words, word_set, threshold=0.82)
            if brand
            else False
        )

        for cand in candidates:
            is_generic = cand in GENERIC_NAMES or len(cand.split()) <= 1
            if is_generic and not brand_found:
                continue
            if len(cand) < 4:
                continue
            if fuzzy_in_text(cand, combined, text_ns, text_words, word_set, threshold=0.84):
                return item

    return None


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
            "ocr_key_configured": bool(os.getenv("OCR_SPACE_API_KEY", "").strip()),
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
    front_name = front_file.filename or "front.png"
    ing_name = ing_file.filename or "ingredients.png"
    front_mime = front_file.mimetype or "image/png"
    ing_mime = ing_file.mimetype or "image/png"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_front = pool.submit(ocr_bytes, front_name, front_bytes, front_mime)
            f_ing = pool.submit(ocr_bytes, ing_name, ing_bytes, ing_mime)
            front_text = f_front.result()
            ing_text = f_ing.result()
    except Exception as exc:
        return jsonify({"error": f"OCR failed: {exc}"}), 502

    combined_text = f"{front_text}\n{ing_text}"
    normalized_combined = clean_text(combined_text)

    bad_ingredients = find_terms(combined_text, BANNED_TERMS)
    good_ingredients = find_terms(combined_text, GOOD_INGREDIENTS)
    has_proprietary_blend = any(kw in normalized_combined for kw in BLEND_KEYWORDS)
    matched = check_registry(front_text, ing_text)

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
        "flagged_terms": bad_ingredients,
        "good_ingredients": good_ingredients,
        "has_proprietary_blend": has_proprietary_blend,
        "screening_score": screening_score,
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
                    f"Flagged term(s) detected on the label: {', '.join(bad_ingredients)}. "
                    "Do not use this product without clearing it with your athletic trainer."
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
                "No banned terms from our list appeared on the label, but this product "
                "is not a match in our verified registry."
            ),
            "certifier": None,
            "last_checked": None,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)