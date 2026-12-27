import json
import re
import time
from difflib import SequenceMatcher
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup

REGISTRY_PATH = Path(__file__).resolve().parent / "certified_registry.json"
NSF_SEARCH_URL = "https://www.nsfsport.com/certified-products/search-results.php?keyword={query}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; AvouchBot/1.0)"
}


def get_product_name(item: dict) -> str:
    """Safely read product name whether the key is 'product_name' or 'name'."""
    return (item.get("product_name") or item.get("name") or "").strip()


def find_nsf_product_url(brand: str, product_name: str) -> str | None:
    """Search NSF Certified for Sport and return the first matching product detail URL."""
    query = re.sub(r"[®™©]", "", f"{brand} {product_name}").strip()
    search_url = NSF_SEARCH_URL.format(query=quote_plus(query))

    resp = requests.get(search_url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # Select the closest matching visible product title rather than blindly
    # trusting the first product link returned by the search page.
    selectors = "a[href*='product-detail'], a[href*='product_detail'], a[href*='certified-products/']"
    candidates = []
    expected = re.sub(r"[^a-z0-9 ]", " ", f"{brand} {product_name}".lower())
    expected = " ".join(expected.split())
    for a in soup.select(selectors):
        href = a.get("href", "").strip()
        if not href or "search-results" in href:
            continue
        label = " ".join(a.get_text(" ", strip=True).lower().split())
        normalized = re.sub(r"[^a-z0-9 ]", " ", label)
        normalized = " ".join(normalized.split())
        if not normalized:
            continue
        score = SequenceMatcher(None, expected, normalized).ratio()
        expected_tokens = set(expected.split())
        label_tokens = set(normalized.split())
        score = max(score, len(expected_tokens & label_tokens) / max(1, len(expected_tokens)))
        candidates.append((score, urljoin("https://www.nsfsport.com/certified-products/", href)))
    candidates.sort(reverse=True)
    return candidates[0][1] if candidates and candidates[0][0] >= 0.55 else None


def fetch_lots_for_product(product_url: str) -> list[str]:
    """Fetch lot numbers from an NSF product detail page table row labeled 'Lot #'."""
    resp = requests.get(product_url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    lots = []
    for row in soup.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        label = cells[0].get_text(" ", strip=True).lower()
        if "lot" in label:
            raw_text = cells[1].get_text("\n", strip=True)
            for part in re.split(r"[\n,;]+", raw_text):
                lot = part.strip()
                if lot and lot not in lots:
                    lots.append(lot)
    return lots


def save_registry(registry: list[dict], path: str = REGISTRY_PATH) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2)


def update_registry_lots() -> None:
    with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
        registry = json.load(f)

    today = datetime.now().strftime("%Y-%m-%d")
    total = len(registry)

    for idx, item in enumerate(registry, start=1):
        cert = str(item.get("certifier") or item.get("cert") or "").lower()
        if "nsf certified for sport" not in cert:
            continue
        brand = (item.get("brand") or "").strip()
        name = get_product_name(item)
        url = item.get("nsf_url") or item.get("source_url") or item.get("url")

        # Step 1: Discover and cache URL if missing
        if not url and name:
            try:
                url = find_nsf_product_url(brand, name)
                if url:
                    item["nsf_url"] = url
                    print(f"[{idx}/{total}] Found URL: {brand} - {name}")
                else:
                    print(f"[{idx}/{total}] No NSF URL found for: {brand} - {name}")
                time.sleep(1.5)
            except Exception as exc:
                print(f"[{idx}/{total}] Search failed for {brand} - {name}: {exc}")
                continue

        if not url:
            continue

        # Step 2: Fetch lots from the product detail page
        try:
            lots = fetch_lots_for_product(url)
            if lots:
                item["lots"] = lots
                item["last_checked"] = today
                print(f"[{idx}/{total}] Updated lots for {brand} - {name}: {lots}")
            else:
                print(f"[{idx}/{total}] No lots found for {brand} - {name}")
        except Exception as exc:
            print(f"[{idx}/{total}] Failed for {brand} - {name} ({url}): {exc}")

        # Periodically save progress
        if idx % 20 == 0:
            save_registry(registry)

        time.sleep(1.5)

    save_registry(registry)
    print("Finished updating registry lots.")


if __name__ == "__main__":
    update_registry_lots()
