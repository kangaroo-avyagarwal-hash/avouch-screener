import os
import re
import json
import time
import requests
from difflib import SequenceMatcher

REGISTRY_PATH = os.path.join(os.path.dirname(__file__), "certified_registry.json")

DSLD_SEARCH_URL = "https://api.ods.od.nih.gov/dsld/v9/browse-products/"
DSLD_LABEL_URL = "https://api.ods.od.nih.gov/dsld/v9/label/"
HEADERS = {"User-Agent": "AvouchScreener/1.0"}

REQUEST_DELAY_SEC = 0.2
SAVE_EVERY = 25

def clean_query(brand: str, product_name: str) -> str:
    b = re.sub(r"[®™©]", "", brand or "").strip()
    p = re.sub(r"[®™©]", "", product_name or "").strip()

    # Remove parenthetical tags like (Canada), (US), (Juicy Watermelon)
    p = re.sub(r"\([^)]*\)", "", p)
    # Remove trailing flavor after dash/en-dash
    p = re.split(r"\s[-–—]\s", p)[0]
    # Deduplicate brand if it's already repeated inside product_name
    if b and p.lower().startswith(b.lower()):
        p = p[len(b):].strip()

    query = f"{b} {p}".strip()
    query = re.sub(r"\s+", " ", query)
    return query

def fetch_from_nih_dsld(query: str) -> list[str]:
    try:
        r = requests.get(
            DSLD_SEARCH_URL,
            params={"method": "by_keyword", "q": query, "size": 5},
            headers=HEADERS,
            timeout=15,
        )
        if r.status_code != 200:
            return []
        hits = r.json().get("hits") or []
    except Exception:
        return []

    if not hits:
        return []

    # Search ordering is not a product identity guarantee. Only take a hit
    # whose displayed brand/name has a strong match to the requested query.
    def source_of(hit):
        return hit.get("_source") or hit

    query_tokens = set(re.findall(r"[a-z0-9]+", query.lower()))
    candidates = []
    for hit in hits:
        source = source_of(hit)
        display = " ".join(str(source.get(k) or "") for k in ("brandName", "brand", "productName", "name", "title"))
        tokens = set(re.findall(r"[a-z0-9]+", display.lower()))
        overlap = len(query_tokens & tokens) / max(1, len(query_tokens))
        ratio = SequenceMatcher(None, query.lower(), display.lower()).ratio()
        if overlap >= 0.65 or ratio >= 0.72:
            candidates.append((overlap + ratio, source))
    if not candidates:
        return []
    candidates.sort(key=lambda item: item[0], reverse=True)
    first = candidates[0][1]
    best_id = first.get("id") or first.get("_id")
    if not best_id:
        return []

    try:
        lr = requests.get(f"{DSLD_LABEL_URL}{best_id}", headers=HEADERS, timeout=15)
        if lr.status_code != 200:
            return []
        label_data = lr.json()
    except Exception:
        return []

    ingredients = []
    seen = set()
    for row in label_data.get("ingredientRows") or []:
        name = (row.get("name") or "").strip()
        if name and name.lower() not in seen:
            ingredients.append(name)
            seen.add(name.lower())
    return ingredients

def save_registry(registry: list):
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(registry, f, indent=2)

def main():
    if not os.path.exists(REGISTRY_PATH):
        print(f"[ERROR] {REGISTRY_PATH} not found.")
        return

    with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
        registry = json.load(f)

    cache = {}
    total = len(registry)
    updated_count = 0
    checked_count = 0

    for idx, item in enumerate(registry, start=1):
        if item.get("ingredients"):
            continue

        brand = (item.get("brand") or "").strip()
        name = (item.get("product_name") or item.get("name") or item.get("product") or "").strip()
        if not name:
            continue

        query = clean_query(brand, name)
        key = query.lower()

        if key in cache:
            ings = cache[key]
        else:
            checked_count += 1
            ings = fetch_from_nih_dsld(query)
            cache[key] = ings
            time.sleep(REQUEST_DELAY_SEC)

        if ings:
            item["ingredients"] = ings
            item["ingredients_source"] = "NIH DSLD"
            updated_count += 1
            print(f"[{idx}/{total}] Match ({len(ings)} ings) via '{query}'")
        else:
            print(f"[{idx}/{total}] No match: '{query}'")

        if idx % SAVE_EVERY == 0:
            save_registry(registry)

    save_registry(registry)
    print(f"[DONE] Enriched {updated_count} products using {checked_count} unique API calls.")

if __name__ == "__main__":
    main()
