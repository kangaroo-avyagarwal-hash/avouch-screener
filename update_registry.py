import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REGISTRY_PATH = BASE_DIR / "certified_registry.json"
INCOMING_PATH = BASE_DIR / "incoming_registry.json"


def make_key(item: dict) -> tuple[str, str]:
    """Create a case-insensitive lookup key from brand and product_name/name."""
    brand = (item.get("brand") or "").strip().lower()
    name = (item.get("product_name") or item.get("name") or "").strip().lower()
    return (brand, name)


def merge_entry(existing: dict, incoming: dict) -> dict:
    """Merge incoming data into an existing entry without wiping extra fields."""
    merged = existing.copy()

    # Normalize product_name if incoming only used 'name'
    if "product_name" not in merged and incoming.get("name"):
        merged["product_name"] = incoming["name"].strip()

    for key, value in incoming.items():
        if key == "lots":
            existing_lots = merged.get("lots") or []
            incoming_lots = value or []
            merged["lots"] = list(dict.fromkeys([*existing_lots, *incoming_lots]))
        elif value not in (None, "", []):
            merged[key] = value

    return merged


def load_json_list(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def update_registry(
    registry_path: Path = REGISTRY_PATH,
    incoming_path: Path = INCOMING_PATH,
) -> None:
    existing_items = load_json_list(registry_path)
    incoming_items = load_json_list(incoming_path)

    if not incoming_items:
        print(f"No incoming items found at {incoming_path}.")
        return

    index: dict[tuple[str, str], dict] = {}
    ordered_keys: list[tuple[str, str]] = []

    for item in existing_items:
        key = make_key(item)
        if not key[1]:
            continue
        if key in index:
            index[key] = merge_entry(index[key], item)
        else:
            index[key] = item
            ordered_keys.append(key)

    added = 0
    updated = 0

    for new_item in incoming_items:
        key = make_key(new_item)
        if not key[1]:
            continue

        if key in index:
            index[key] = merge_entry(index[key], new_item)
            updated += 1
        else:
            entry = new_item.copy()
            if "product_name" not in entry and entry.get("name"):
                entry["product_name"] = entry.pop("name")
            index[key] = entry
            ordered_keys.append(key)
            added += 1

    merged_registry = [index[k] for k in ordered_keys]

    temp_path = registry_path.with_suffix(".json.tmp")
    with temp_path.open("w", encoding="utf-8") as f:
        json.dump(merged_registry, f, indent=2, ensure_ascii=False)
        f.write("\n")
    temp_path.replace(registry_path)

    print(f"Registry updated: {updated} merged, {added} added, {len(merged_registry)} total.")


if __name__ == "__main__":
    update_registry()
