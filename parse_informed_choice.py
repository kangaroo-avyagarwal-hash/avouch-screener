import json
import re
import pdfplumber

PDF_PATH = "informed_sport_2026.pdf"  # rename to your PDF filename
OUTPUT_JSON = "informed_choice_registry.json"

def is_brand_header(line: str) -> bool:
    """
    Heuristic: Informed Choice PDF puts brand names in bold/larger font
    or as standalone title lines. Adjust if needed after inspecting output.
    """
    line = line.strip()
    if not line or len(line) > 50:
        return False
    # Ignore page headers / dates / cover text
    if re.match(r"^(Certified|Products|December-\d{4}|WE TEST|CHOICE|FORME)", line, re.I):
        return False
    return True

def extract_with_fonts(pdf_path: str):
    """
    Uses font size / bold weight from pdfplumber chars to reliably
    separate BRAND headers from product names.
    """
    entries = []
    current_brand = None

    with pdfplumber.open(pdf_path) as pdf:
        for page_num, page in enumerate(pdf.pages):
            # Extract lines with font metadata
            words = page.extract_words(extra_attrs=["fontname", "size"])
            if not words:
                continue

            # Group words into visual lines by approximate top coordinate
            lines = []
            words.sort(key=lambda w: (round(w["top"] / 4), w["x0"]))
            for w in words:
                if lines and abs(w["top"] - lines[-1]["top"]) < 4 and abs(w["x0"] - lines[-1]["x1"]) < 25:
                    lines[-1]["text"] += " " + w["text"]
                    lines[-1]["x1"] = w["x1"]
                    lines[-1]["max_size"] = max(lines[-1]["max_size"], w["size"])
                    lines[-1]["is_bold"] = lines[-1]["is_bold"] or ("bold" in w["fontname"].lower())
                else:
                    lines.append({
                        "text": w["text"],
                        "top": w["top"],
                        "x0": w["x0"],
                        "x1": w["x1"],
                        "max_size": w["size"],
                        "is_bold": "bold" in w["fontname"].lower(),
                    })

            for line in lines:
                text = line["text"].strip()
                if not text:
                    continue
                if re.match(r"^(Certified|Products|December-\d{4}|WE TEST|CHOICE|FORME)", text, re.I):
                    continue

                # Brand names in the Informed Choice PDF are bold/larger
                if line["is_bold"] and len(text) <= 60:
                    current_brand = text
                elif current_brand:
                    entries.append({
                        "brand": current_brand,
                        "product_name": text,
                        "cert": "Informed Choice",
                        "category": "Dietary Supplements",
                        "ingredients": []
                    })

    return entries

if __name__ == "__main__":
    data = extract_with_fonts(PDF_PATH)
    # Deduplicate (brand, product_name)
    seen = set()
    unique_data = []
    for item in data:
        key = (item["brand"].lower(), item["product_name"].lower())
        if key not in seen:
            seen.add(key)
            unique_data.append(item)

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(unique_data, f, indent=2, ensure_ascii=False)

    print(f"Saved {len(unique_data)} Informed Choice products to {OUTPUT_JSON}")

