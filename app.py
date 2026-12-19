import json
import os
import random
import re
import requests
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__, static_folder="static")

REGISTRY_PATH = "certified_registry.json"
OCR_SPACE_API_KEY = os.environ.get("OCR_SPACE_API_KEY", "")

# Add or adjust banned keywords as needed
BANNED_TERMS = [
    "dmaa", "1,3-dimethylamylamine", "dmha", "2-aminoisoheptane",
    "ephedrine", "ephedra", "synephrine", "yohimbine", "yohimbe",
    "sarm", "ostarine", "ligandrol", "mk-2866", "lgd-4033",
    "rad-140", "testolone", "yk-11", "andarine", "cardarine", "gw-501516",
    "stenabolic", "sr9009", "ibutamoren", "mk-677", "higenamine",
    "methylsynephrine", "oxilofrine", "b-phenethylamine", "bmpea",
    "dehydroepiandrosterone", "dhea", "prohormone", "androstenedione",
    "trestolone", "ment", "superdrol", "dmz", "tianeptine", "phenibut",
]


def load_registry():
    if os.path.exists(REGISTRY_PATH):
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


REGISTRY = load_registry()


def clean_text(text):
    """Lowercases text, strips symbols (®, ™, punctuation), and collapses spaces."""
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def ocr_image(file_storage):
    """Sends an uploaded image to OCR.space and returns extracted text."""
    if not OCR_SPACE_API_KEY:
        raise RuntimeError("OCR_SPACE_API_KEY environment variable is not set.")

    response = requests.post(
        "https://api.ocr.space/parse/image",
        files={"file": (file_storage.filename, file_storage.read(), file_storage.mimetype)},
        data={
            "apikey": OCR_SPACE_API_KEY,
            "language": "eng",
            "isOverlayRequired": False,
            "OCREngine": 2,
        },
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()

    if data.get("IsErroredOnProcessing"):
        error_msg = data.get("ErrorMessage") or ["Unknown OCR error"]
        raise RuntimeError("; ".join(error_msg) if isinstance(error_msg, list) else str(error_msg))

    parsed = data.get("ParsedResults") or []
    return "\n".join(item.get("ParsedText", "") for item in parsed).strip()


def find_banned_terms(text):
    cleaned = clean_text(text)
    found = []
    for term in BANNED_TERMS:
        clean_term = clean_text(term)
        if clean_term and re.search(rf"\b{re.escape(clean_term)}\b", cleaned):
            found.append(term)
    return found


def check_registry(front_text, registry):
    """Matches OCR text against registry brand/product_name ignoring symbols and casing."""
    cleaned_ocr = clean_text(front_text)
    if not cleaned_ocr:
        return None

    for item in registry:
        brand = clean_text(item.get("brand", ""))
        product = clean_text(item.get("product_name", ""))
        full_name = f"{brand} {product}".strip()

        if product and (product in cleaned_ocr or (full_name and full_name in cleaned_ocr)):
            return item
    return None


def get_random_alternatives(registry, keyword="pre workout", count=3):
    """Returns up to `count` random matching items instead of the first 3 alphabetically."""
    matches = [
        item for item in registry
        if keyword in clean_text(item.get("product_name", ""))
    ]
    if not matches:
        matches = registry
    if not matches:
        return []
    return random.sample(matches, min(count, len(matches)))


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/scan", methods=["POST"])
def scan():
    front_file = request.files.get("front")
    ingredients_file = request.files.get("ingredients")

    if not front_file or not ingredients_file:
        return jsonify({"error": "Both front label and ingredients photos are required."}), 400

    try:
        front_text = ocr_image(front_file)
        ingredients_text = ocr_image(ingredients_file)
    except Exception as e:
        return jsonify({"error": f"OCR failed: {str(e)}"}), 500

    flagged = find_banned_terms(ingredients_text)
    cert_match = check_registry(front_text, REGISTRY)

    if flagged:
        status = "RED"
        headline = "FLAGGED TERMS DETECTED"
        message = f"Found potential banned term(s): {', '.join(flagged)}. Do not use without verifying."
        alternatives = get_random_alternatives(REGISTRY, keyword="pre workout", count=3)
    elif cert_match:
        status = "GREEN"
        headline = "CERTIFIED PRODUCT FOUND"
        message = (
            f"Matched {cert_match.get('brand', '')} — {cert_match.get('product_name', '')} "
            f"({cert_match.get('cert', 'Certified')}). No banned terms detected."
        )
        alternatives = []
    else:
        status = "YELLOW"
        headline = "NO FLAGGED TERMS — NOT FOUND IN CERTIFIED REGISTRY"
        message = (
            "No banned keywords were detected, but this product could not be confirmed as "
            "third-party certified. Verify manually below before using."
        )
        alternatives = get_random_alternatives(REGISTRY, keyword="pre workout", count=3)

    return jsonify({
        "status": status,
        "headline": headline,
        "message": message,
        "flagged_terms": flagged,
        "certified_match": cert_match,
        "alternatives": alternatives,
        "front_text": front_text,
        "ingredients_text": ingredients_text,
    })


if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", 5000)))