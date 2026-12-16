
import json
import re
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

CATALOGUE_URL = (
    "https://www.chemistwarehouse.com.au/"
    "shop-online/600/fragrances-mens"
)

LIMIT = 100.00
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; FragrancePriceTracker/1.0)"
}

ARABIC_BRANDS = {
    "lattafa", "afnan", "armaf", "rasasi",
    "swiss arabian", "al haramain", "ajmal",
    "maison alhambra", "paris corner",
    "fragrance world", "khadlaj",
    "ard al zaafaran"
}


def money(value):
    if isinstance(value, (int, float)):
        return float(value)

    if isinstance(value, str):
        match = re.search(r"\d+(?:\.\d{1,2})?", value.replace(",", ""))
        if match:
            return float(match.group())

    return None


def walk_products(data):
    if isinstance(data, dict):
        types = data.get("@type", [])
        if isinstance(types, str):
            types = [types]

        if "Product" in types:
            yield data

        for value in data.values():
            yield from walk_products(value)

    elif isinstance(data, list):
        for value in data:
            yield from walk_products(value)


def get_products(html):
    soup = BeautifulSoup(html, "html.parser")
    found = {}

    # Read structured product information.
    for script in soup.find_all(
        "script", type="application/ld+json"
    ):
        try:
            data = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue

        for product in walk_products(data):
            name = product.get("name")
            if not name:
                continue

            offers = product.get("offers", {})
            if isinstance(offers, list):
                offers = offers[0] if offers else {}

            price = money(
                offers.get("price")
                or offers.get("lowPrice")
            )

            if price is None:
                continue

            url = offers.get("url") or product.get("url")
            image = product.get("image")

            if isinstance(image, list):
                image = image[0] if image else None

            if isinstance(image, dict):
                image = image.get("url")

            if not url:
                continue

            url = urljoin(CATALOGUE_URL, url)

            brand = product.get("brand", {})
            if isinstance(brand, dict):
                brand = brand.get("name", "")

            found[url] = {
                "name": name.strip(),
                "brand": str(brand),
                "price": price,
                "url": url,
                "image": image,
                "currency": offers.get("priceCurrency", "AUD")
            }

    return list(found.values())


def brand_category(brand):
    if brand.lower().strip() in ARABIC_BRANDS:
        return "Arabic"
    return "Designer / Other"


def main():
    print("Checking Chemist Warehouse catalogue...")

    response = requests.get(
        CATALOGUE_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    products = get_products(response.text)

    if not products:
        raise RuntimeError(
            "No structured products found. "
            "The catalogue format may have changed. "
            "No empty sales feed will be published."
        )

    history_file = Path("history.json")
    sales_file = Path("sales.json")

    history = (
        json.loads(history_file.read_text())
        if history_file.exists()
        else {}
    )

    now = datetime.now(timezone.utc).isoformat()
    sales = []

    for product in products:
        price = product["price"]

        if price <= 0 or price > LIMIT:
            continue

        url = product["url"]
        previous = history.get(url, {}).get("last_price")

        new_sale = (
            previous is not None and price < previous
        )

        category = brand_category(product["brand"])

        record = {
            **product,
            "category": category,
            "previous_observed_price": previous,
            "new_sale": new_sale,
            "checked_at": now,
            "fragrantica_search": (
                "https://www.fragrantica.com/search/?query="
                + requests.utils.quote(product["name"])
            )
        }

        sales.append(record)

        history[url] = {
            "name": product["name"],
            "brand": product["brand"],
            "last_price": price,
            "last_checked": now
        }

    sales.sort(key=lambda item: item["price"])

    sales_file.write_text(
        json.dumps(sales, indent=2, ensure_ascii=False)
    )

    history_file.write_text(
        json.dumps(history, indent=2, ensure_ascii=False)
    )

    print(f"Products found: {len(products)}")
    print(f"Products under $100: {len(sales)}")
    print(f"New price reductions: {sum(p['new_sale'] for p in sales)}")


if __name__ == "__main__":
    main()
