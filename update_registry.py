import os
import json
import requests
from bs4 import BeautifulSoup

REGISTRY_PATH = os.path.join(os.path.dirname(__file__), "certified_registry.json")
BSCG_URL = "https://www.bscg.org/certified-drug-free-products/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; SupplementScreener/1.0)"}

def scrape_bscg():
    entries = []
    try:
        resp = requests.get(BSCG_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for row in soup.select("table tr"):
            cols = [c.get_text(" ", strip=True) for c in row.find_all("td")]
            if len(cols) >= 3:
                brand, product_name, lot = cols[0], cols[1], cols[2]
                if brand and product_name:
                    entries.append({
                        "brand": brand,
                        "product_name": product_name,
                        "cert": "BSCG",
                        "lots": [lot] if lot else [],
                    })
    except Exception as e:
        print(f"[WARN] BSCG scrape failed: {e}")
    return entries

def load_existing():
    if not os.path.exists(REGISTRY_PATH):
        return []
    try:
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []

def main():
    existing = load_existing()
    scraped = scrape_bscg()

    if not scraped:
        print("[INFO] Scraper returned 0 entries (site may load dynamically via JS). Keeping existing registry untouched.")
        return

    # Merge & deduplicate by (brand, product_name)
    merged = {}
    for item in existing + scraped:
        brand = (item.get("brand") or "").strip()
        product_name = (item.get("product_name") or item.get("product") or "").strip()
        cert = (item.get("cert") or item.get("source") or "Certified").strip()
        if not brand or not product_name:
            continue
        key = (brand.lower(), product_name.lower())
        if key not in merged:
            merged[key] = {
                "brand": brand,
                "product_name": product_name,
                "cert": cert,
                "lots": list(item.get("lots") or []),
            }
        else:
            existing_lots = set(merged[key]["lots"])
            for lot in item.get("lots") or []:
                if lot and lot not in existing_lots:
                    merged[key]["lots"].append(lot)
                    existing_lots.add(lot)

    output = sorted(merged.values(), key=lambda x: (x["brand"].lower(), x["product_name"].lower()))
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
    print(f"[OK] Saved {len(output)} certified products to {REGISTRY_PATH}.")

if __name__ == "__main__":
    main()