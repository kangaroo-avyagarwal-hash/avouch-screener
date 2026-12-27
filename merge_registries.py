"""Build the runtime registry from the NSF base plus the bundled Informed Sport list."""

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
NSF_PATH = BASE_DIR / "certified_registry.json"
INFORMED_PATH = BASE_DIR / "informed_choice_registry.json"
BSCG_PATH = BASE_DIR / "bscg_registry.json"

BRAND_ALIASES = {
    "oreha sesshu su": "Optimum Nutrition",
    "oreha sesshu": "Optimum Nutrition",
    "on": "Optimum Nutrition",
}


def read_list(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{path.name} must contain a JSON list of objects")
    return value


def canonicalize(row: dict) -> dict:
    item = dict(row)
    brand = str(item.get("brand") or "").strip()
    item["brand"] = BRAND_ALIASES.get(brand.casefold(), brand)
    cert = str(item.get("certifier") or item.get("cert") or "").strip()
    if cert.casefold() == "informed choice":
        # The bundled source is informed_sport_2026.pdf.
        cert = "Informed Sport"
    if cert:
        item["cert"] = cert
    if not item.get("product_name"):
        item["product_name"] = item.get("name") or item.get("product") or ""
    return item


def merge_rows(rows: list[dict]) -> list[dict]:
    merged: dict[tuple[str, str, str], dict] = {}
    order: list[tuple[str, str, str]] = []
    for raw in rows:
        item = canonicalize(raw)
        name = str(item.get("product_name") or "").strip()
        if not name or name.casefold().startswith("oreha sesshu su "):
            continue
        key = (
            str(item.get("brand") or "").strip().casefold(),
            name.casefold(),
            str(item.get("certifier") or item.get("cert") or "").strip().casefold(),
        )
        if key not in merged:
            merged[key] = item
            order.append(key)
            continue
        target = merged[key]
        for field, value in item.items():
            if field in {"ingredients", "lots"} and isinstance(value, list):
                target[field] = list(dict.fromkeys([*(target.get(field) or []), *value]))
            elif target.get(field) in (None, "", []):
                target[field] = value
    return [merged[key] for key in order]


def main() -> None:
    informed = read_list(INFORMED_PATH)
    bscg = read_list(BSCG_PATH) if BSCG_PATH.exists() else []
    # Remove prior imported Informed rows before adding the source again.
    nsf = [
        row for row in read_list(NSF_PATH)
        if str(row.get("certifier") or row.get("cert") or "").strip().casefold()
        not in {"informed sport", "informed choice", "bscg certified drug free"}
    ]
    result = merge_rows([*nsf, *informed, *bscg])
    temp_path = NSF_PATH.with_suffix(".json.tmp")
    temp_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp_path.replace(NSF_PATH)
    print(f"Wrote {len(result)} unique certified products to {NSF_PATH.name}.")


if __name__ == "__main__":
    main()
