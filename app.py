import os
import re
import json
import requests
from flask import Flask, request, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")

REGISTRY_PATH = os.path.join(os.path.dirname(__file__), "certified_registry.json")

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


def clean_text(text: str) -> str:
    """Lowercase and normalize text for matching."""
    if not text:
        return ""
    text = text.lower()
    text = re.sub(r"[®™©]", "", text)
    text = re.sub(r"[^a-z0-9\s\-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def load_registry() -> list:
    if not os.path.exists(REGISTRY_PATH):
        return []
    with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def ocr_image(file_storage) -> str:
    api_key = os.getenv("OCR_SPACE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OCR_SPACE_API_KEY environment variable is not set.")

    file_bytes = file_storage.read()
    if not file_bytes:
        raise RuntimeError("One of the uploaded images is empty.")

    response = requests.post(
        "https://api.ocr.space/parse/image",
        files={
            "file": (
                file_storage.filename or "label.png",
                file_bytes,
                file_storage.mimetype or "image/png",
            )
        },
        data={
            "language": "eng",
            "isOverlayRequired": "false",
            "OCREngine": "2",
        },
        headers={
            "apikey": api_key,
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        },
        timeout=30,
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"OCR API returned HTTP {response.status_code}: {response.text[:200]}"
        )

    payload = response.json()
    if payload.get("IsErroredOnProcessing"):
        err_msg = payload.get("ErrorMessage") or "Unknown OCR processing error"
        if isinstance(err_msg, list):
            err_msg = "; ".join(err_msg)
        raise RuntimeError(err_msg)

    parsed_results = payload.get("ParsedResults") or []
    return "\n".join(r.get("ParsedText", "") for r in parsed_results).strip()


def find_banned_terms(text: str) -> list:
    normalized = clean_text(text)
    found = []
    for term in BANNED_TERMS:
        if re.search(rf"\b{re.escape(term)}\b", normalized):
            found.append(term.upper())
    return sorted(found)


def check_registry(front_text: str) -> dict | None:
    normalized_front = clean_text(front_text)
    for item in load_registry():
        name = clean_text(item.get("name", ""))
        brand = clean_text(item.get("brand", ""))
        if name and name in normalized_front:
            if not brand or brand in normalized_front:
                return item
    return None


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "ocr_key_configured": bool(os.getenv("OCR_SPACE_API_KEY", "").strip())})


@app.route("/scan", methods=["POST"])
def scan():
    front_file = request.files.get("front_image")
    ing_file = request.files.get("ingredients_image")

    if not front_file or not ing_file:
        return jsonify({"error": "Please upload both the front label and ingredients photo."}), 400

    try:
        front_text = ocr_image(front_file)
        ing_text = ocr_image(ing_file)
    except Exception as exc:
        return jsonify({"error": f"OCR failed: {exc}"}), 502

    combined_text = f"{front_text}\n{ing_text}"
    flagged = find_banned_terms(combined_text)
    matched = check_registry(front_text)

    if flagged:
        return jsonify({
            "status": "RED",
            "headline": "Banned ingredient found",
            "message": f"Flagged term(s) detected on the label: {', '.join(flagged)}. Do not use this product without clearing it with your athletic trainer.",
            "flagged_terms": flagged,
            "certifier": None,
            "last_checked": None,
            "front_text": front_text,
            "ingredients_text": ing_text,
        })

    if matched:
        return jsonify({
            "status": "GREEN",
            "headline": "Certified",
            "message": f"Exact match found: {matched.get('brand', '')} {matched.get('name', '')}. Always double-check your exact lot number on the certifier's official site.",
            "flagged_terms": [],
            "certifier": matched.get("certifier", "Third-party certifier"),
            "last_checked": matched.get("last_checked", "Not recorded"),
            "front_text": front_text,
            "ingredients_text": ing_text,
        })

    return jsonify({
        "status": "YELLOW",
        "headline": "Not verified, ask your trainer",
        "message": "No banned terms from our list appeared on the label, but this product is not an exact match in our verified registry.",
        "flagged_terms": [],
        "certifier": None,
        "last_checked": None,
        "front_text": front_text,
        "ingredients_text": ing_text,
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)