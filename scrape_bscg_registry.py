"""Refresh visible BSCG Certified Drug Free products/lots from its public database."""

import json
import re
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = BASE_DIR / "bscg_registry.json"
SOURCE_URL = "https://www.bscg.org/certified-drug-free-database"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AvouchSupplementChecker/1.0)"}


def parse_rows(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for table_row in soup.find_all("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in table_row.find_all(["th", "td"])]
        if len(cells) < 5:
            continue
        brand, product, lot = cells[0].strip(), cells[1].strip(), cells[2].strip()
        program_cell = table_row.find_all(["th", "td"])[4]
        program = " ".join([cells[4], *(img.get("alt", "") for img in program_cell.find_all("img")), *(img.get("title", "") for img in program_cell.find_all("img"))]).strip()
        if not brand or not product or not any(marker in program.casefold() for marker in ("certified drug free", "drug free seal")):
            continue
        report_date = cells[6].strip() if len(cells) > 6 else ""
        rows.append({
            "brand": brand,
            "product_name": product,
            "cert": "BSCG Certified Drug Free",
            "category": cells[3].strip(),
            "lots": [part.strip() for part in re.split(r"[,;]+", lot) if part.strip()],
            "report_date": report_date,
            "last_checked": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source_url": SOURCE_URL,
            "ingredients": [],
        })
    return rows


def main() -> None:
    response = requests.get(SOURCE_URL, headers=HEADERS, timeout=30)
    response.raise_for_status()
    rows = parse_rows(response.text)
    if not rows:
        raise RuntimeError(
            "BSCG returned no server-rendered rows. The public database is AJAX-loaded; "
            "keep the existing registry file and import the official database export instead."
        )
    OUTPUT_PATH.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Saved {len(rows)} visible BSCG Certified Drug Free lot rows.")


if __name__ == "__main__":
    main()
