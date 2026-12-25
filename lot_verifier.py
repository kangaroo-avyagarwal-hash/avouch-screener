import os
import re
import json
import base64
import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AvouchBot/1.0)"}
NSF_SEARCH_URL = "https://www.nsfsport.com/certified-products/search-results.php?keyword={query}"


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
            page_text = normalize_lot(soup.get_text(" "))
            if target in page_text:
                return {
                    "lot_verified": True,
                    "source": "nsf_live",
                    "lot_code": lot_code,
                    "message": f"Lot {lot_code} found on NSF Certified for Sport search results.",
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