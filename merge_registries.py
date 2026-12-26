import json

with open("certified_registry.json", "r", encoding="utf-8") as f:
    nsf = json.load(f)

with open("informed_choice_registry.json", "r", encoding="utf-8") as f:
    ic = json.load(f)

# Quick spot check for Optimum Nutrition
on_items = [x for x in ic if "optimum" in x.get("brand", "").lower()]
print(f"Found {len(on_items)} Optimum Nutrition entries.")
for item in on_items[:5]:
    print("  -", item["brand"], "|", item["product_name"])

# Merge and save
merged = nsf + ic
with open("certified_registry.json", "w", encoding="utf-8") as f:
    json.dump(merged, f, indent=2, ensure_ascii=False)

print(f"\nMerged total: {len(merged)} ({len(nsf)} NSF + {len(ic)} Informed Choice)")