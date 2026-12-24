import requests
from bs4 import BeautifulSoup

TEST_URL = "https://www.nsfsport.com/certified-products/search-results.php?keyword=creatine"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; AvouchBot/1.0)"}


def check_selector() -> None:
    resp = requests.get(TEST_URL, headers=HEADERS, timeout=15)
    print(f"Status: {resp.status_code} | HTML length: {len(resp.text)}")

    soup = BeautifulSoup(resp.text, "html.parser")
    links = [
        a.get("href")
        for a in soup.find_all("a", href=True)
        if "product" in a["href"].lower() and "search-results" not in a["href"].lower()
    ]

    print(f"Matching product links found: {len(links)}")
    for link in links[:10]:
        print(" ", link)

    if not links:
        print(
            "\nNo static product links found. If the page shows products in your browser, "
            "it likely renders via JavaScript and will need Playwright or Selenium."
        )


if __name__ == "__main__":
    check_selector()