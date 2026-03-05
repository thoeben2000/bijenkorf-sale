"""
Scraper voor debijenkorf.nl outlet/sale pagina's.
Gebruikt Playwright met infinite-scroll ondersteuning.
"""
import re
import logging
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

import database

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

BASE = "https://www.debijenkorf.nl"

SALE_URLS = [
    (f"{BASE}/outlet",          "Algemeen"),
    (f"{BASE}/dames/outlet",    "Dames"),
    (f"{BASE}/heren/outlet",    "Heren"),
    (f"{BASE}/kinderen/outlet", "Kinderen"),
    (f"{BASE}/wonen/outlet",    "Wonen"),
]

# Hoeveel keer scrollen per pagina (elke scroll laadt ~12-24 extra items)
MAX_SCROLLS = 10


def parse_price(text: str) -> float | None:
    if not text:
        return None
    # Verwijder alles behalve cijfers, punt en komma; vervang komma door punt
    match = re.search(r"[\d]+[,.]?[\d]*", text.replace(".", "").replace(",", "."))
    if match:
        try:
            return float(match.group())
        except ValueError:
            return None
    return None


def scroll_to_bottom(page, max_scrolls: int) -> None:
    """Scroll stap voor stap naar beneden om lazy-load te triggeren."""
    prev_count = 0
    for i in range(max_scrolls):
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1500)
        count = len(page.query_selector_all("[class*='ProductItem-module_Wrapper']"))
        log.info(f"  Scroll {i+1}: {count} producten geladen")
        if count == prev_count:
            log.info("  Geen nieuwe producten — stoppen met scrollen")
            break
        prev_count = count


def parse_card(card, category: str) -> dict | None:
    try:
        # --- Link ---
        link_el = card.query_selector("a[href]")
        href = link_el.get_attribute("href") if link_el else None
        if href and not href.startswith("http"):
            href = BASE + href

        # --- Afbeelding ---
        img_el = card.query_selector("img[data-testid='image'], img[src]")
        image_url = img_el.get_attribute("src") if img_el else None

        # --- Merk + productnaam ---
        brand_el = card.query_selector("[class*='ProductDescription-module_Title']")
        brand = brand_el.inner_text().strip() if brand_el else ""

        # De productnaam staat in het alt-attribuut van de afbeelding of in een sub-element
        sub_el = card.query_selector(
            "[class*='ProductDescription-module_Sub'], "
            "[class*='ProductDescription-module_Description']"
        )
        sub = sub_el.inner_text().strip() if sub_el else ""

        if not sub and img_el:
            sub = img_el.get_attribute("alt") or ""

        name = f"{brand} — {sub}" if brand and sub else (brand or sub)
        if not name:
            return None

        # --- Prijzen ---
        price_block = card.query_selector("[data-testid='price']")
        if not price_block:
            return None

        # Verkoopprijs (huidig)
        sale_el = price_block.query_selector("[class*='SellingPrice-module_Label']")
        sale_price = parse_price(sale_el.inner_text()) if sale_el else None
        if not sale_price:
            return None

        # Originele prijs (staat in LowestPrice-blok als "Originele prijs: 150,-")
        orig_price = None
        lowest_el = price_block.query_selector("[class*='LowestPrice-module_LowestPrice']")
        if lowest_el:
            text = lowest_el.inner_text()
            # Zoek "Originele prijs: 150,-"
            match = re.search(r"Originele prijs[:\s]+([\d.,]+)", text)
            if match:
                orig_price = parse_price(match.group(1))

        # Kortingspercentage berekenen
        if orig_price and orig_price > sale_price:
            discount_pct = round((1 - sale_price / orig_price) * 100)
        else:
            return None  # Geen aantoonbare korting

        # Product-ID uit de URL (stabiel)
        product_id = re.sub(r"[^a-zA-Z0-9_-]", "_", href or name)[:120]

        return {
            "product_id": product_id,
            "name": name,
            "url": href or "",
            "image_url": image_url,
            "category": category,
            "original_price": orig_price,
            "sale_price": sale_price,
            "discount_pct": discount_pct,
        }
    except Exception as e:
        log.debug(f"Card parse fout: {e}")
        return None


def scrape_url(page, url: str, category: str) -> list[dict]:
    log.info(f"Laden: {url}")
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_selector("[class*='ProductItem-module_Wrapper']", timeout=15_000)
    except PWTimeout:
        log.warning(f"Timeout bij {url}")
        return []

    scroll_to_bottom(page, MAX_SCROLLS)

    cards = page.query_selector_all("[class*='ProductItem-module_Wrapper']")
    log.info(f"  Totaal {len(cards)} kaarten gevonden op {url}")

    items = []
    for card in cards:
        item = parse_card(card, category)
        if item:
            items.append(item)

    log.info(f"  {len(items)} afgeprijsde items geparsed")
    return items


def run_scrape():
    log.info("=== Start scrape debijenkorf.nl ===")
    database.init_db()

    all_items: list[dict] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/121.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 900},
            locale="nl-NL",
        )
        page = context.new_page()
        page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )

        for url, category in SALE_URLS:
            items = scrape_url(page, url, category)
            all_items.extend(items)

        browser.close()

    # Dedupliceer op product_id
    seen = set()
    unique = []
    for item in all_items:
        if item["product_id"] not in seen:
            seen.add(item["product_id"])
            unique.append(item)

    # Sla op in database
    saved = 0
    for item in unique:
        try:
            database.upsert_product(
                item["product_id"], item["name"], item["url"],
                item["image_url"], item["category"]
            )
            database.insert_price(
                item["product_id"], item["original_price"],
                item["sale_price"], item["discount_pct"]
            )
            saved += 1
        except Exception as e:
            log.warning(f"Opslaan mislukt voor '{item['name']}': {e}")

    log.info(f"=== Klaar: {saved} unieke afgeprijsde items opgeslagen ===")
    return saved


if __name__ == "__main__":
    run_scrape()
