import json
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

def scrape_all_nsf_categories() -> list[dict]:
    records = []
    url = "https://www.nsfsport.com/certified-products/"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)

        # Read all valid category labels from the first dropdown
        first_dropdown = page.locator("select").first
        options = first_dropdown.locator("option").all()
        categories = []
        for opt in options:
            label = opt.inner_text().strip()
            val = opt.get_attribute("value") or ""
            # Skip placeholder options like "All Categories" if empty, or keep specific ones
            if label and val:
                categories.append(label)

        print(f"Found categories in dropdown: {categories}")

        for category in categories:
            print(f"\n=== Scraping Category: {category} ===")
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)

            dropdown = page.locator("select").first
            dropdown.select_option(label=category)
            page.wait_for_timeout(400)

            page.locator("button:has-text('Browse'), input[value*='Browse'], a:has-text('Browse')").first.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500)

            page_num = 1
            while True:
                print(f"  [{category}] Page {page_num}...")
                soup = BeautifulSoup(page.content(), "html.parser")

                items = soup.select(".search-results li, .results-list li, ul.products li, .product-item, .result-row")
                if not items:
                    items = [
                        li for li in soup.select("main li, #content li, .content li")
                        if len(li.get_text("\n", strip=True).splitlines()) >= 2
                    ]

                for item in items:
                    lines = [line.strip() for line in item.get_text("\n", strip=True).splitlines() if line.strip()]
                    if len(lines) >= 2:
                        product_name = lines[0]
                        brand = lines[1]
                        if product_name.lower() not in ["next", "previous", "home", "certified products"]:
                            records.append({
                                "brand": brand,
                                "product_name": product_name,
                                "cert": "NSF Certified for Sport",
                                "category": category
                            })

                next_btn = page.locator("a:has-text('Next'), a[rel='next'], li.next a").first
                if next_btn.count() > 0 and next_btn.is_visible():
                    next_btn.click()
                    page.wait_for_load_state("networkidle")
                    page.wait_for_timeout(1200)
                    page_num += 1
                else:
                    break

        browser.close()
    return records

if __name__ == "__main__":
    all_nsf = scrape_all_nsf_categories()
    print(f"\nTotal raw NSF rows collected: {len(all_nsf)}")

    unique = {
        (item["brand"].lower(), item["product_name"].lower(), item["cert"]): item
        for item in all_nsf
    }

    with open("certified_registry.json", "w", encoding="utf-8") as f:
        json.dump(list(unique.values()), f, indent=2, ensure_ascii=False)

    print(f"Saved {len(unique)} unique NSF Certified for Sport products to certified_registry.json")