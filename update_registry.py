import json
from datetime import datetime, timezone
from pathlib import Path
import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
REGISTRY_PATH = BASE_DIR / "certified_registry.json"

BSCG_URL = "https://www.bscg.org/certified-drug-free-products/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; SupplementScannerBot/1.0)"
}


def normalize_key(brand: str, product_name: str) -> str:
    return f"{brand.strip().lower()}::{product_name.strip().lower()}"


def load_existing() -> dict:
    if not REGISTRY_PATH.exists():
        return {}
    try:
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        items = data if isinstance(data, list) else data.get("products", [])
        merged = {}
        for item in items:
            brand = item.get("brand", "")
            name = item.get("product_name") or item.get("name") or ""
            if name:
                merged[normalize_key(brand, name)] = item
        return merged
    except Exception:
        return {}


def scrape_bscg() -> list:
    records = []
    try:
        resp = requests.get(BSCG_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except Exception as e:
        print(f"[WARN] Could not fetch BSCG page: {e}")
        return records

    soup = BeautifulSoup(resp.text, "html.parser")
    rows = soup.select("table tr")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for tr in rows[1:]:
        cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cols) < 2:
            continue
        brand = cols[0]
        product_name = cols[1]
        lot_text = cols[2] if len(cols) > 2 else ""
        lots = [l.strip() for l in lot_text.replace(";", ",").split(",") if l.strip()]

        records.append({
            "brand": brand,
            "product_name": product_name,
            "cert": "BSCG Certified Drug Free",
            "certifier": "BSCG Certified Drug Free",
            "lots": lots,
            "last_checked": today,
        })
    return records


def main():
    merged = load_existing()
    scraped = scrape_bscg()
    print(f"[INFO] Scraped {len(scraped)} records from BSCG.")

    for item in scraped:
        key = normalize_key(item["brand"], item["product_name"])
        if key in merged:
            existing = merged[key]
            existing_lots = set(existing.get("lots") or [])
            existing_lots.update(item.get("lots") or [])
            merged[key] = {
                **existing,
                "cert": existing.get("cert") or item["cert"],
                "certifier": existing.get("certifier") or item["certifier"],
                "lots": sorted(existing_lots),
                "last_checked": item["last_checked"],
                # Preserve existing ingredients and category
                "ingredients": existing.get("ingredients", []),
                "category": existing.get("category", ""),
            }
        else:
            merged[key] = item

    output_list = list(merged.values())
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(output_list, f, indent=2)
    print(f"[INFO] Saved {len(output_list)} total products to {REGISTRY_PATH.name}.")


if __name__ == "__main__":
    main()