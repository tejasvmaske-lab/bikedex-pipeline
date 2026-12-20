import json
import re
from playwright.sync_api import sync_playwright

BASE_URL = "https://www.bikewale.com"
OUTPUT_FILE = "all_bike_urls.json"

BIKE_PATH_RE = re.compile(r"^/[a-z0-9-]+-bikes/[a-z0-9-]+/$")
UPCOMING_MARKERS = (
    "expected launch",
    "estimated price",
    "upcoming",
    "not launched",
    "unlaunched",
)

BRAND_PATHS = [
    "/aprilia-bikes/",
    "/bajaj-bikes/",
    "/benelli-bikes/",
    "/bmw-bikes/",
    "/brixton-bikes/",
    "/bsa-bikes/",
    "/ducati-bikes/",
    "/harleydavidson-bikes/",
    "/hero-bikes/",
    "/honda-bikes/",
    "/husqvarna-bikes/",
    "/indian-bikes/",
    "/jawa-bikes/",
    "/kawasaki-bikes/",
    "/keeway-bikes/",
    "/ktm-bikes/",
    "/motoguzzi-bikes/",
    "/motomorini-bikes/",
    "/qjmotor-bikes/",
    "/royalenfield-bikes/",
    "/suzuki-bikes/",
    "/triumph-bikes/",
    "/tvs-bikes/",
    "/yamaha-bikes/",
    "/yezdi-bikes/",
    "/zontes-bikes/",
]


def is_upcoming_card(anchor):
    try:
        card_text = anchor.evaluate(
            """el => {
                const card = el.closest('li, article, section, [class*="card"], [class*="item"]') || el.parentElement;
                return card ? card.innerText.toLowerCase() : '';
            }"""
        )
        return any(marker in card_text for marker in UPCOMING_MARKERS)
    except Exception:
        return False


def collect_links_from_page(page):
    for _ in range(4):
        page.mouse.wheel(0, 1500)
        page.wait_for_timeout(300)

    found = set()
    scope = page.locator("main").first if page.locator("main").count() > 0 else page

    for a in scope.locator("a[href]").all():
        href = a.get_attribute("href")
        if not href:
            continue

        clean_path = href.split("?", 1)[0].split("#", 1)[0]
        if clean_path.startswith("/compare-bikes/"):
            continue
        if not BIKE_PATH_RE.match(clean_path):
            continue
        if is_upcoming_card(a):
            continue

        found.add(BASE_URL + clean_path)
    return found


def fetch_all_bike_urls(page) -> list[str]:
    """Discovers unique, on-sale bike URLs across BikeWale brand pages."""
    all_urls = set()

    for path in BRAND_PATHS:
        url = BASE_URL + path
        print(f"Scanning brand page: {url}")
        try:
            page.goto(url, wait_until="networkidle", timeout=45000)
            page.wait_for_timeout(800)
            page_links = collect_links_from_page(page)
            new_links = page_links - all_urls
            print(f"  Found {len(page_links)} bike link(s) ({len(new_links)} new)")
            all_urls.update(new_links)
        except Exception as exc:
            print(f"  [WARN] Failed scanning {url}: {exc}")

    return sorted(all_urls)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()
        sorted_urls = fetch_all_bike_urls(page)
        browser.close()

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted_urls, f, indent=2)

    print(f"\nSaved {len(sorted_urls)} unique on-sale bike URLs to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()