import re

# ==============================================================================
# NCAA BANNED SUBSTANCES MAP
# ==============================================================================

NCAA_BANNED_MAP = {
    "dmaa": ("DMAA (1,3-Dimethylamylamine)", "Stimulant"),
    "1,3-dimethylamylamine": ("DMAA (1,3-Dimethylamylamine)", "Stimulant"),
    "methylhexanamine": ("DMAA (1,3-Dimethylamylamine)", "Stimulant"),
    "geranium extract": ("DMAA / Geranium Extract", "Stimulant"),

    "dmha": ("DMHA (Octodrine)", "Stimulant"),
    "2-aminoisoheptane": ("DMHA (Octodrine)", "Stimulant"),

    "synephrine": ("Synephrine (Bitter Orange)", "Stimulant"),
    "citrus aurantium": ("Synephrine (Bitter Orange)", "Stimulant"),
    "vethyaberine": ("Synephrine (Bitter Orange - OCR Match)", "Stimulant"),
    "methylsynephrine": ("Oxilofrine (Methylsynephrine)", "Stimulant"),

    "higenamine": ("Higenamine", "Beta-2 Agonist / Stimulant"),
    "ephedrine": ("Ephedrine", "Stimulant"),

    "ostarine": ("Ostarine (MK-2866)", "SARM / Anabolic Agent"),
    "ligandrol": ("Ligandrol (LGD-4033)", "SARM / Anabolic Agent"),

    "oxilofrine": ("Oxilofrine (Methylsynephrine)", "Stimulant"),
    "rad-140": ("Testolone (RAD-140)", "SARM / Anabolic Agent"),
    "dhea": ("DHEA (Dehydroepiandrosterone)", "Anabolic Agent"),
}


BLEND_KEYWORDS = [
    "proprietary blend",
    "energy matrix",
    "pump matrix",
    "performance complex",
    "thermogenic blend",
    "focus blend",
]


SAMPLE_CERTIFIED_DB = {
    "thorne creatine": "NSF Certified for Sport",
    "thorne whey protein isolate": "NSF Certified for Sport",
    "momentous creatine": "NSF Certified for Sport",
    "momentous essential grass-fed whey": "NSF Certified for Sport",
    "cellucor c4 sport": "NSF Certified for Sport",
    "klean athlete klean isolate": "NSF Certified for Sport",
    "kaged pre-kaged sport": "Informed-Sport",
    "kaged pre-kaged elite": "Informed-Sport",
    "optimum nutrition gold standard 100% whey": "Informed-Choice",
}

INGREDIENT_WEIGHTS = {
    "creatine": 3.0,
    "creatine monohydrate": 3.0,
    "whey protein": 3.0,
    "protein": 3.0,
    "caffeine": 3.0,
    "citrulline": 3.0,
    "beta alanine": 3.0,
    "electrolytes": 3.0,
    "betaine": 1.5,
    "taurine": 1.0,
    "tyrosine": 1.0,
    "arginine": 1.0,
    "leucine": 1.0,
    "sodium": 1.0,
    "potassium": 1.0,
    "magnesium": 1.0,
}

CERTIFIED_SWAPS_CATALOG = [
    {
        "brand": "Cellucor",
        "product_name": "C4 Sport Pre-Workout",
        "cert": "NSF Certified for Sport",
        "ingredients": {"caffeine", "beta alanine", "creatine", "arginine", "taurine", "tyrosine"},
    },
    {
        "brand": "Kaged",
        "product_name": "Pre-Kaged Sport",
        "cert": "Informed-Sport",
        "ingredients": {"caffeine", "citrulline", "beta alanine", "betaine", "taurine", "tyrosine"},
    },
    {
        "brand": "Thorne",
        "product_name": "Beta Alanine-SR",
        "cert": "NSF Certified for Sport",
        "ingredients": {"beta alanine"},
    },
    {
        "brand": "Thorne",
        "product_name": "Creatine",
        "cert": "NSF Certified for Sport",
        "ingredients": {"creatine", "creatine monohydrate"},
    },
    {
        "brand": "Momentous",
        "product_name": "Essential Grass-Fed Whey",
        "cert": "NSF Certified for Sport",
        "ingredients": {"whey protein", "protein", "leucine"},
    },
    {
        "brand": "Thorne",
        "product_name": "Catalyte Electrolytes",
        "cert": "NSF Certified for Sport",
        "ingredients": {"electrolytes", "sodium", "potassium", "magnesium", "taurine"},
    },
]


class NCAAComplianceEngine:

    def __init__(self, certified_registry: dict):
        self.certified_registry = {
            k.lower().strip(): v
            for k, v in certified_registry.items()
        }

    def normalize(self, text: str) -> str:
        text = text.lower()
        text = re.sub(r"[\(\)\[\]\|]", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def check_certified_registry(self, brand: str, product_name, filename_cert: str = "NONE") -> str:
        key = f"{brand} {product_name}".lower().strip()
        if key in self.certified_registry:
            return self.certified_registry[key]
        code = filename_cert.upper().strip()
        if code == "NSF":
            return "NSF Certified for Sport"
        if code == "BSCG":
            return "BSCG Certified Drug Free"
        if code == "INFORMED":
            return "Informed Sport"
        return "None"

    def check_caffeine_mg(self, clean_text: str) -> tuple[int | None, bool, str]:
        stim_pattern = r"(?:caffeine|cafteine|culehne|cena|dicaffeine|dicafteine|coffea)"
        match = re.search(stim_pattern + r".{0,45}?(\d{2,3})\s*(?:mg|mmg|mq)?\b", clean_text)
        if match:
            mg = int(match.group(1))
            if 10 <= mg <= 1000:
                return (mg, mg >= 300, f"{mg} mg / serving")

        if re.search(stim_pattern, clean_text) or "anhydrous" in clean_text:
            return (None, True, "DETECTED (DOSE UNREADABLE — VERIFY TUB)")

        return (0, False, "0 mg / serving")

    def detect_proprietary_blend(self, clean_text: str) -> list[str]:
        return [kw for kw in BLEND_KEYWORDS if kw in clean_text]

    def find_illegal_substances(self, clean_text: str) -> list[str]:
        hits = []
        for alias, (canonical_name, category) in NCAA_BANNED_MAP.items():
            if re.search(rf"\b{re.escape(alias)}\b", clean_text):
                hits.append(f"{canonical_name} [{category}]")
        return sorted(set(hits))

    def recommend_clean_swaps(self, clean_text: str, top_k: int = 2) -> list[dict]:
        scored = []
        for item in CERTIFIED_SWAPS_CATALOG:
            total_weight = sum(INGREDIENT_WEIGHTS.get(ing, 1.0) for ing in item["ingredients"])
            matched = [ing for ing in item["ingredients"] if re.search(rf"\b{re.escape(ing)}\b", clean_text)]
            if matched:
                matched_weight = sum(INGREDIENT_WEIGHTS.get(ing, 1.0) for ing in matched)
                score = round((matched_weight / total_weight) * 100)
                scored.append({
                    "brand": item["brand"],
                    "product_name": item["product_name"],
                    "cert": item["cert"],
                    "match_percent": score,
                    "shared_ingredients": ", ".join(sorted(matched)),
                })
        scored.sort(key=lambda x: x["match_percent"], reverse=True)
        return scored[:top_k]

    def evaluate_product(self, brand: str, product_name: str, category: str, filename_cert: str, raw_text: str) -> dict:
        clean_text = self.normalize(raw_text)

        cert_status = self.check_certified_registry(
            brand,
            product_name,
            filename_cert
        )

        caffeine_mg, high_caffeine, caffeine_display = self.check_caffeine_mg(
            clean_text
        )

        blends = self.detect_proprietary_blend(clean_text)
        banned = self.find_illegal_substances(clean_text)

        if banned:
            status = "HIGH_RISK_BANNED"
        elif cert_status != "None":
            status = "GOLD_CERTIFIED"
        elif blends or high_caffeine:
            status = "CAUTION_REVIEW"
        else:
            status = "LABEL_SCREENED_UNVERIFIED_BATCH"

        notes = []

        if blends:
            notes.append(
                f"Proprietary Blend ({', '.join(blends)})"
            )

        if high_caffeine:
            notes.append(
                f"High/Unverified Caffeine ({caffeine_display})"
            )

        swaps = self.recommend_clean_swaps(clean_text) if status != "GOLD_CERTIFIED" else []

        return {
            "brand": brand,
            "product_name": product_name,
            "category": category,
            "compliance_status": status,
            "third_party_cert": cert_status,
            "caffeine_mg": caffeine_mg,
            "caffeine_display": caffeine_display,
            "has_proprietary_blend": str(len(blends) > 0),
            "flagged_substances": "; ".join(banned) if banned else "None",
            "caution_notes": "; ".join(notes) if notes else "None",
            "clean_swaps": swaps,
            "raw_ingredients_text": raw_text,
        }


def identify_product_from_front_label(ocr_text: str, registry_records: list[dict]) -> dict | None:
    if not ocr_text or not registry_records:
        return None
    clean_ocr = re.sub(r"[^a-z0-9\s]", " ", ocr_text.lower())
    ocr_words = set(clean_ocr.split())
    best_match, best_score = None, 0.0

    for item in registry_records:
        brand = item.get("brand", "").strip()
        product = item.get("product_name", "").strip()
        brand_tokens = set(re.sub(r"[^a-z0-9\s]", " ", brand.lower()).split())
        prod_tokens = set(re.sub(r"[^a-z0-9\s]", " ", product.lower()).split())
        if not brand_tokens or not prod_tokens:
            continue
        brand_hits = len(brand_tokens & ocr_words) / len(brand_tokens)
        prod_hits = len(prod_tokens & ocr_words) / len(prod_tokens)
        if brand_hits >= 0.5 and prod_hits >= 0.5:
            score = (brand_hits * 0.4) + (prod_hits * 0.6)
            if score > best_score:
                best_score, best_match = score, item

    return best_match if best_score >= 0.65 else None


# ==============================================================================
# SELF-TEST
# ==============================================================================

if __name__ == "__main__":
    engine = NCAAComplianceEngine(SAMPLE_CERTIFIED_DB)

    sample = engine.evaluate_product(
        brand="TestLabz",
        product_name="ExtremePump",
        category="PreWorkout",
        filename_cert="NONE",
        raw_text=(
            "Caffeine Anhydrous 350 mg, "
            "Explosive Proprietary Blend 4500 mg, "
            "Citrus Aurantium Extract"
        )
    )

    print(
        "SELF-TEST (Should print HIGH_RISK_BANNED 350 True):",
        sample["compliance_status"],
        sample["caffeine_mg"],
        sample["has_proprietary_blend"]
    )