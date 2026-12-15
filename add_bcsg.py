import json
import os
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

def scrape_bscg_directory() -> list[dict]:
    records = []
    url = "https://www.bscg.org/certified-drug-free-directory/"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)

        # If there is a "Search" / "View All" / "Submit" button on the directory form, click it
        search_btn = page.locator("button:has-text('Search'), input[type='submit'], button:has-text('All')").first
        if search_btn.count() > 0 and search_btn.is_visible():
            try:
                search_btn.click()
                page.wait_for_timeout(2500)
            except Exception:
                pass

        page_num = 1
        while True:
            print(f"Scraping BSCG page {page_num}...")
            soup = BeautifulSoup(page.content(), "html.parser")

            # 1. Check standard table rows first
            rows = soup.select("table tbody tr")
            for row in rows:
                cols = [td.get_text(" ", strip=True) for td in row.select("td")]
                if len(cols) >= 2 and cols[0] and cols[1]:
                    records.append({
                        "brand": cols[0],
                        "product_name": cols[1],
                        "cert": "BSCG Certified Drug Free",
                        "category": "Dietary Supplements"
                    })

            # 2. If not a table, check directory cards / list items
            if not rows:
                cards = soup.select(".directory-item, .product-card, .bscg-product, .listing-item, article")
                for card in cards:
                    title_el = card.select_one("h2, h3, h4, .product-title, .title")
                    brand_el = card.select_one(".brand, .company, .subtitle, p")
                    if title_el and brand_el:
                        p_name = title_el.get_text(" ", strip=True)
                        b_name = brand_el.get_text(" ", strip=True)
                        if p_name and b_name and p_name.lower() != b_name.lower():
                            records.append({
                                "brand": b_name,
                                "product_name": p_name,
                                "cert": "BSCG Certified Drug Free",
                                "category": "Dietary Supplements"
                            })

            # Debug output if page 1 finds 0 rows so we can see the exact layout
            if page_num == 1 and len(records) == 0:
                print("\n--- DEBUG: BSCG PAGE TEXT ---")
                main_area = soup.select_one("main, #main, #content, .entry-content, body")
                print(main_area.get_text("\n", strip=True)[:1000] if main_area else "")
                break

            next_btn = page.locator("a:has-text('Next'), a.next, li.next a, button:has-text('Next')").first
            if next_btn.count() > 0 and next_btn.is_visible():
                next_btn.click()
                page.wait_for_timeout(1500)
                page_num += 1
            else:
                break

        browser.close()
    return records

if __name__ == "__main__":
    # Load existing NSF records so we append rather than overwrite
    existing = []
    if os.path.exists("certified_registry.json"):
        with open("certified_registry.json", "r", encoding="utf-8") as f:
            existing = json.load(f)
    print(f"Loaded {len(existing)} existing records from certified_registry.json")

    bscg_items = scrape_bscg_directory()
    print(f"Collected {len(bscg_items)} BSCG rows.")

    combined = existing + bscg_items
    unique = {
        (item["brand"].lower().strip(), item["product_name"].lower().strip(), item["cert"]): item
        for item in combined
        if item.get("brand") and item.get("product_name")
    }

    with open("certified_registry.json", "w", encoding="utf-8") as f:
        json.dump(list(unique.values()), f, indent=2, ensure_ascii=False)

    print(f"Saved {len(unique)} total unique products (NSF + BSCG) to certified_registry.json")