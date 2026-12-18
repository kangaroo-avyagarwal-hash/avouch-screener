import json
import re
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

OUTPUT_FILE = "certified_registry.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AvouchScreenerSync/1.0)"
}

def scrape_nsf():
    """Fetch NSF Certified for Sport listings including lot numbers (Product ID)."""
    url = "https://info.nsf.org/Certified/bannedsub/listings.asp"
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    entries = []
    for row in soup.find_all("tr"):
        cols = [c.get_text(" ", strip=True) for c in row.find_all("td")]
        # NSF table rows typically have: Trade Designation | Product ID (Lots) | Form | Serving Size
        if len(cols) >= 2 and cols[0] and cols[1]:
            name = re.sub(r"\s+", " ", cols[0]).strip()
            lots_raw = re.sub(r"\s+", " ", cols[1]).strip()

            # Skip header rows or category separator rows
            if name.lower() in ("trade designation", "product") or "/" in name and len(cols[1]) == 0:
                continue

            if lots_raw.lower() == "all":
                lots = ["ALL"]
            else:
                lots = [lt.strip().upper() for lt in re.split(r"[\s,;]+", lots_raw) if len(lt.strip()) >= 3]

            entries.append({
                "source": "NSF",
                "product": name,
                "brand": "",
                "lots": lots
            })
    return entries

def scrape_bscg():
    """Fetch BSCG Certified Drug Free database entries."""
    url = "https://www.bscg.org/get-certified"
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    entries = []
    for row in soup.find_all("tr"):
        cols = [c.get_text(" ", strip=True) for c in row.find_all("td")]
        # Typical BSCG columns: Company | Product | Lot Number | Type | Date ...
        if len(cols) >= 3 and cols[1]:
            brand = re.sub(r"\s+", " ", cols[0]).strip()
            product = re.sub(r"\s+", " ", cols[1]).strip()
            lot = re.sub(r"\s+", " ", cols[2]).strip().upper()

            if product.lower() in ("product name", "product"):
                continue

            entries.append({
                "source": "BSCG",
                "product": product,
                "brand": brand,
                "lots": [lot] if lot else []
            })
    return entries

def main():
    nsf_items = []
    bscg_items = []

    try:
        nsf_items = scrape_nsf()
        print(f"NSF scraped: {len(nsf_items)} entries")
    except Exception as e:
        print(f"NSF scrape failed (skipping): {e}")

    try:
        bscg_items = scrape_bscg()
        print(f"BSCG scraped: {len(bscg_items)} entries")
    except Exception as e:
        print(f"BSCG scrape failed (skipping): {e}")

    # Safety guard: don't overwrite a good registry with an empty scrape
    if not nsf_items and not bscg_items:
        raise RuntimeError("Both scrapers returned 0 entries; keeping previous registry.")

    registry = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "counts": {
            "nsf": len(nsf_items),
            "bscg": len(bscg_items),
        },
        "items": nsf_items + bscg_items
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2)

    print(f"Saved {len(registry['items'])} total items to {OUTPUT_FILE}")

if __name__ == "__main__":
    main()