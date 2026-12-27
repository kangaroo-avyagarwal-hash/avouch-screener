import os
import re
import json
import base64
import os
from urllib.parse import quote_plus, urljoin, urlparse
import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AvouchBot/1.0)"}
NSF_SEARCH_URL = "https://www.nsfsport.com/certified-products/search-results.php?keyword={query}"
INFORMED_SPORT_SEARCH_URL = "https://sport.wetestyoutrust.com/supplement-search?search={query}"
INFORMED_SPORT_BASE = "https://sport.wetestyoutrust.com"
BSCG_DATABASE_URL = "https://www.bscg.org/certified-drug-free-database"


def extract_lot_code_with_vision(image_bytes: bytes, mime_type: str, models: list[str]) -> str:
    """Use Gemini Vision AI to read a printed/stamped lot code from a photo."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    prompt = (
        "Read the dietary supplement lot number / batch code from this photo. "
        "It is often labeled 'LOT', 'L', 'Batch', or printed near the expiration date. "
        'Return ONLY valid JSON: {"lot_code": "EXACT_CODE_OR_EMPTY_STRING"}'
    )
    payload = {
        "contents": [{
            "parts": [
                {"text": prompt},
                {
                    "inline_data": {
                        "mime_type": mime_type or "image/jpeg",
                        "data": base64.b64encode(image_bytes).decode("utf-8"),
                    }
                },
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}

    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=18)
            if r.status_code != 200:
                continue
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
            data = json.loads(raw)
            return str(data.get("lot_code") or "").strip().upper()
        except Exception:
            continue

    raise RuntimeError("Could not read lot code right now. Try typing it manually.")


def normalize_lot(lot: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (lot or "").upper())


def _lot_listed_in_table(soup: BeautifulSoup, target: str) -> bool:
    """Only accept a lot found in a table row explicitly labeled as a lot field."""
    for row in soup.find_all("tr"):
        cells = row.find_all(["th", "td"])
        if len(cells) < 2:
            continue
        label = " ".join(cells[0].get_text(" ", strip=True).lower().split())
        if "lot" not in label or "pilot" in label:
            continue
        values = [
            normalize_lot(part)
            for cell in cells[1:]
            for part in re.split(r"[,;/\n]+", cell.get_text(" ", strip=True))
            if normalize_lot(part)
        ]
        if target in values:
            return True
    return False


def _exact_lot_in_text(text: str, target: str) -> bool:
    # Normalize discrete lot-like tokens; do not accept a substring of a
    # different, longer batch number.
    return any(normalize_lot(token) == target for token in re.findall(r"[A-Z0-9]+(?:[-/][A-Z0-9]+)*", text.upper()))


def _product_identity_matches(text: str, brand: str, product_name: str) -> bool:
    haystack = re.sub(r"[^a-z0-9]+", " ", text.lower())
    if brand:
        brand_norm = re.sub(r"[^a-z0-9]+", " ", brand.lower()).strip()
        brand_tokens = [token for token in brand_norm.split() if len(token) > 1]
        if brand_norm and brand_norm not in haystack and not any(token in haystack.split() for token in brand_tokens):
            return False
    product_tokens = [token for token in re.sub(r"[^a-z0-9]+", " ", product_name.lower()).split() if len(token) > 1]
    if not product_tokens:
        return True
    shared = sum(1 for token in set(product_tokens) if token in haystack.split())
    return shared >= max(1, (len(set(product_tokens)) + 1) // 2)


def verify_lot_against_informed_sport(brand: str, product_name: str, lot_code: str) -> dict:
    """Search Informed Sport by lot, then confirm it on a returned product page."""
    target = normalize_lot(lot_code)
    search_url = INFORMED_SPORT_SEARCH_URL.format(query=quote_plus(lot_code.strip()))
    if not target:
        return {"lot_verified": False, "source": "none", "message": "Enter a valid lot code."}

    try:
        response = requests.get(search_url, headers=HEADERS, timeout=12)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

        # Some results expose tested batches in a table directly.
        if _lot_listed_in_table(soup, target) and _product_identity_matches(
            soup.get_text(" ", strip=True), brand, product_name
        ):
            return {
                "lot_verified": True,
                "source": "informed_sport",
                "lot_code": lot_code,
                "message": f"Lot {lot_code} matched an Informed Sport tested-batch field.",
                "verify_url": search_url,
            }

        # Otherwise inspect linked product result cards and, when needed,
        # follow only links on the official Informed Sport host.
        cards = soup.select("article, .views-row, .search-result, .product-card, .product")
        candidates = []
        for card in cards:
            card_text = card.get_text(" ", strip=True)
            if not _exact_lot_in_text(card_text, target) or not _product_identity_matches(card_text, brand, product_name):
                continue
            for anchor in card.find_all("a", href=True):
                href = urljoin(INFORMED_SPORT_BASE, anchor["href"])
                if urlparse(href).hostname == urlparse(INFORMED_SPORT_BASE).hostname:
                    candidates.append(href)
        for product_url in list(dict.fromkeys(candidates))[:5]:
            try:
                detail = requests.get(product_url, headers=HEADERS, timeout=10)
                detail.raise_for_status()
                detail_soup = BeautifulSoup(detail.text, "html.parser")
                detail_text = detail_soup.get_text(" ", strip=True)
                if _product_identity_matches(detail_text, brand, product_name) and (
                    _lot_listed_in_table(detail_soup, target) or _exact_lot_in_text(detail_text, target)
                ):
                    return {
                        "lot_verified": True,
                        "source": "informed_sport",
                        "lot_code": lot_code,
                        "message": f"Lot {lot_code} was listed on the Informed Sport product page.",
                        "verify_url": product_url,
                    }
            except requests.RequestException:
                continue
    except requests.RequestException:
        return {
            "lot_verified": False,
            "source": "informed_sport_unavailable",
            "lot_code": lot_code,
            "message": "Informed Sport could not be reached. Open its search page to verify this lot.",
            "verify_url": search_url,
        }

    return {
        "lot_verified": False,
        "source": "informed_sport",
        "lot_code": lot_code,
        "message": f"Lot {lot_code} was not confirmed in Informed Sport results. Check the official listing directly.",
        "verify_url": search_url,
    }


def verify_lot_against_bscg(brand: str, product_name: str, lot_code: str, cached_lots: list[str] | None = None) -> dict:
    """Confirm against imported BSCG lots, then the public BSCG database page."""
    target = normalize_lot(lot_code)
    if cached_lots:
        for raw in cached_lots:
            parts = re.split(r"\s+-\s+|[,;/|]+", str(raw))
            if any(normalize_lot(part) == target for part in parts):
                return {
                    "lot_verified": True,
                    "source": "bscg",
                    "lot_code": lot_code,
                    "message": f"Lot {lot_code} matched a BSCG Certified Drug Free lot record for {brand} {product_name}.",
                    "verify_url": BSCG_DATABASE_URL,
                }
    search_url = f"{BSCG_DATABASE_URL}?search={quote_plus(lot_code.strip())}"
    try:
        response = requests.get(search_url, headers=HEADERS, timeout=10)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for row in soup.find_all("tr"):
            cells = row.find_all(["th", "td"])
            if len(cells) < 5:
                continue
            brand_cell = cells[0].get_text(" ", strip=True)
            product_cell = cells[1].get_text(" ", strip=True)
            lot_cell = cells[2].get_text(" ", strip=True)
            program_cell = cells[4]
            program = " ".join([program_cell.get_text(" ", strip=True), *(img.get("alt", "") for img in program_cell.find_all("img")), *(img.get("title", "") for img in program_cell.find_all("img"))]).lower()
            parts = re.split(r"\s+-\s+|[,;/|]+", lot_cell)
            if (
                ("certified drug free" in program or "drug free seal" in program)
                and _product_identity_matches(brand_cell, brand, brand)
                and _product_identity_matches(product_cell, product_name, product_name)
                and any(normalize_lot(part) == target for part in parts)
            ):
                return {
                    "lot_verified": True,
                    "source": "bscg",
                    "lot_code": lot_code,
                    "message": f"Lot {lot_code} matched a BSCG Certified Drug Free database record.",
                    "verify_url": search_url,
                }
    except requests.RequestException:
        pass
    return {
        "lot_verified": False,
        "source": "bscg",
        "lot_code": lot_code,
        "message": f"Lot {lot_code} was not found in the imported BSCG lot records.",
        "verify_url": BSCG_DATABASE_URL,
    }


def verify_lot_against_nsf(brand: str, product_name: str, lot_code: str, cached_lots: list[str] | None = None) -> dict:
    """Verify lot against cached registry first, then try a fast NSF live check."""
    target = normalize_lot(lot_code)
    if not target:
        return {
            "lot_verified": False,
            "source": "none",
            "message": "No lot code detected. Retake a closer, well-lit photo or type it in.",
        }

    # 1. Check cached lots first (instant, never fails)
    if cached_lots:
        norm_cached = {normalize_lot(l) for l in cached_lots}
        if target in norm_cached:
            return {
                "lot_verified": True,
                "source": "cache",
                "lot_code": lot_code,
                "message": f"Lot {lot_code} matched our verified NSF Certified for Sport lot list.",
            }

    # 2. Fast, fault-tolerant live check
    query = re.sub(r"[®™©]", "", f"{brand} {product_name}").strip()
    search_url = NSF_SEARCH_URL.format(query=requests.utils.quote(query))
    try:
        resp = requests.get(search_url, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            if _lot_listed_in_table(soup, target) and _product_identity_matches(
                soup.get_text(" ", strip=True), brand, product_name
            ):
                return {
                    "lot_verified": True,
                    "source": "nsf_live",
                    "lot_code": lot_code,
                    "message": f"Lot {lot_code} matched an NSF lot field.",
                    "verify_url": search_url,
                }
            return {
                "lot_verified": False,
                "source": "nsf_live",
                "lot_code": lot_code,
                "message": (
                    f"Lot {lot_code} wasn't confirmed automatically. "
                    "Tap the button below to double-check directly on NSF."
                ),
                "verify_url": search_url,
            }
    except Exception:
        pass

    return {
        "lot_verified": False,
        "source": "fallback",
        "lot_code": lot_code,
        "message": (
            f"Read lot {lot_code}, but NSF didn't respond in time. "
            "Verify directly on NSF Certified for Sport."
        ),
        "verify_url": search_url,
    }
