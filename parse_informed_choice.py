"""Extract products from the local Informed Sport PDF into a reviewable JSON list."""

import json
import re
from pathlib import Path

import pdfplumber

BASE_DIR = Path(__file__).resolve().parent
PDF_PATH = BASE_DIR / "informed_sport_2026.pdf"
OUTPUT_JSON = BASE_DIR / "informed_choice_registry.json"
CERTIFIER = "Informed Sport"
BAD_BRAND_ALIASES = {
    "oreha sesshu su": "Optimum Nutrition",
    "oreha sesshu": "Optimum Nutrition",
}
PRODUCT_WORDS = re.compile(
    r"\b(whey|mass|bcaa|eaa|amino|protein|creatine|energy|pre[ -]?workout|"
    r"isolate|casein|electrolyte|collagen|glutamine|gainer|powder)\b", re.I
)
PAGE_NOISE = re.compile(r"^(certified products?|we test|choice|forme|page\s+\d+|dec(?:ember)?[- ]\d{4})", re.I)


def clean_pdf_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("\u00a0", " ")).strip(" \t|•")


def canonical_brand(value: str) -> str:
    brand = clean_pdf_text(value)
    return BAD_BRAND_ALIASES.get(brand.casefold(), brand)


def is_brand_header(text: str, is_bold: bool) -> bool:
    text = clean_pdf_text(text)
    if not is_bold or not text or len(text) > 60 or PAGE_NOISE.search(text):
        return False
    if text.casefold() in BAD_BRAND_ALIASES or text.casefold() == "optimum nutrition":
        return True
    if PRODUCT_WORDS.search(text) or re.search(r"\d", text):
        return False
    return True


def extract_with_fonts(pdf_path: Path | str) -> list[dict]:
    entries = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            current_brand = None
            words = page.extract_words(extra_attrs=["fontname", "size"], use_text_flow=True)
            lines: list[dict] = []
            for word in words:
                top = float(word["top"])
                if lines and abs(top - lines[-1]["top"]) < 3.5:
                    line = lines[-1]
                    line["words"].append(word["text"])
                    line["bold"] = line["bold"] or "bold" in str(word.get("fontname", "")).casefold()
                else:
                    lines.append({
                        "top": top,
                        "words": [word["text"]],
                        "bold": "bold" in str(word.get("fontname", "")).casefold(),
                    })

            for line in lines:
                text = clean_pdf_text(" ".join(line["words"]))
                if not text or PAGE_NOISE.search(text):
                    continue
                if is_brand_header(text, line["bold"]):
                    current_brand = canonical_brand(text)
                    continue
                if text.casefold().startswith("oreha sesshu su "):
                    # Corrupt font-map text observed in the source PDF, not a
                    # reliable product title; keep it out of the matcher.
                    continue
                # Ignore likely page furniture and rows before a recognized brand.
                if current_brand and len(text) <= 120:
                    entries.append({
                        "brand": current_brand,
                        "product_name": text,
                        "cert": CERTIFIER,
                        "category": "Dietary Supplements",
                        "ingredients": [],
                    })
    return entries


def main() -> None:
    if not PDF_PATH.exists():
        raise FileNotFoundError(f"Informed Sport source PDF not found: {PDF_PATH}")
    unique = {}
    for item in extract_with_fonts(PDF_PATH):
        key = (item["brand"].casefold(), item["product_name"].casefold(), item["cert"].casefold())
        unique.setdefault(key, item)
    OUTPUT_JSON.write_text(json.dumps(list(unique.values()), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {len(unique)} unique {CERTIFIER} products to {OUTPUT_JSON.name}.")


if __name__ == "__main__":
    main()
