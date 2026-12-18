import os
import re
import requests
from urllib.parse import quote_plus
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder="static", static_url_path="")
CORS(app)

# Uses OCR.space free demo key if you don't set an OCR_SPACE_API_KEY env var on Render
OCR_API_KEY = os.environ.get("OCR_SPACE_API_KEY", "helloworld")
OCR_URL = "https://api.ocr.space/parse/image"

# Common NCAA / UIL banned substances, stimulants, SARMs, and chemical aliases
BANNED_TERMS = [
    "dmaa", "1,3-dimethylamylamine", "methylhexanamine", "geranamine",
    "dmha", "2-aminoisoheptane", "octodrine", "juglans regia",
    "dmba", "amp citrate", "1,3-dimethylbutylamine",
    "ephedra", "ephedrine", "ma huang",
    "synephrine", "bitter orange", "citrus aurantium",
    "higenamine", "norcoclaurine", "nelumbo nucifera",
    "hordenine", "yohimbine", "yohimbe", "rauwolscine",
    "ostarine", "mk-2866", "enobosarm",
    "ligandrol", "lgd-4033", "rad-140", "testolone",
    "andarine", "s-4", "yk-11", "mk-677", "ibutamoren",
    "cardarine", "gw-501516", "bpc-157", "tb-500",
    "dehydroepiandrosterone", "dhea", "androstenedione",
    "dinitrophenol", "dnp", "sibutramine"
]

def extract_text_from_file(file_storage):
    """Send image to OCR.space and return extracted text."""
    try:
        file_bytes = file_storage.read()
        if not file_bytes:
            return ""
        payload = {
            "apikey": OCR_API_KEY,
            "language": "eng",
            "isOverlayRequired": False,
            "OCREngine": 2,  # Engine 2 handles stylized fonts & labels much better
        }
        files = {
            "file": (file_storage.filename or "label.jpg", file_bytes, file_storage.mimetype or "image/jpeg")
        }
        resp = requests.post(OCR_URL, data=payload, files=files, timeout=20)
        data = resp.json()
        parsed = data.get("ParsedResults")
        if parsed and len(parsed) > 0:
            return parsed[0].get("ParsedText", "").strip()
        return ""
    except Exception:
        return ""

def guess_product_name(front_text):
    """Pick a clean product name guess from the first non-empty lines of the front photo."""
    if not front_text:
        return "Unknown Supplement"
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in front_text.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 3]
    if not lines:
        return "Unknown Supplement"
    return " ".join(lines[:2])[:80]

@app.route("/")
def serve_index():
    return send_from_directory(app.static_folder, "index.html")

@app.route("/health")
def health():
    return jsonify({"status": "ok"})

@app.route("/scan", methods=["POST"])
def scan_supplement():
    front_img = request.files.get("front")
    ing_img = request.files.get("ingredients")

    if not ing_img and not front_img:
        return jsonify({"error": "Please upload both photos (front of tub and ingredient list)."}), 400

    front_text = extract_text_from_file(front_img) if front_img else ""
    ing_text = extract_text_from_file(ing_img) if ing_img else ""

    combined_lower = (ing_text + "\n" + front_text).lower()

    # Check banned terms using word-boundary-safe matching for short acronyms
    flagged = []
    for term in BANNED_TERMS:
        if len(term) <= 4:
            if re.search(rf"\b{re.escape(term)}\b", combined_lower):
                flagged.append(term.upper())
        else:
            if term in combined_lower:
                flagged.append(term.title())

    has_proprietary_blend = "proprietary blend" in combined_lower

    product_name = guess_product_name(front_text)
    query = quote_plus(f'"{product_name}"')

    certifier_links = {
        "nsf": f"https://www.google.com/search?q=site:nsfsport.com+{query}",
        "bscg": f"https://www.google.com/search?q=site:bscg.org+{query}",
        "informed_sport": f"https://www.google.com/search?q=site:informed-sport.com+{query}",
    }

    if flagged:
        status = "RED"
        verdict = "Banned ingredient found"
        summary = "Flagged potential banned or risky substance(s) on this label. Do not take this product before checking with your athletic trainer."
    else:
        status = "YELLOW"
        verdict = "Not verified, ask your trainer"
        summary = "No banned terms from our list were detected, but uncertified supplements still carry contamination risk. Verify certification below."

    return jsonify({
        "status": status,
        "verdict": verdict,
        "summary": summary,
        "product_name": product_name,
        "flagged_ingredients": sorted(list(set(flagged))),
        "proprietary_blend": has_proprietary_blend,
        "extracted_ingredients": ing_text[:1000],
        "certifier_links": certifier_links
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)