import json
import re
from urllib.parse import urljoin

from app import Sequence, Vendor
from bs4 import BeautifulSoup
from my_funcs import create_or_update_sequences, get_unique_vendor, http_get

storename = "Lights of Elm Ridge"


def get_page_data(soup: BeautifulSoup) -> str:
    """Join the data chunks that Next.js embeds in the page's script tags."""
    chunks = []
    for script in soup.find_all("script"):
        match = re.fullmatch(r"\s*self\.__next_f\.push\((.*)\);?\s*", script.string or "", re.DOTALL)
        if match:
            chunk = json.loads(match.group(1))
            if len(chunk) > 1 and isinstance(chunk[1], str):
                chunks.append(chunk[1])
    return "".join(chunks)


def get_products_from_page(
    soup: BeautifulSoup, url: str, vendor: Vendor
) -> list[Sequence]:
    # The visible cards cover only the current season. The embedded data has
    # every sequence, so read that instead.
    data = get_page_data(soup)
    decoder = json.JSONDecoder()
    sequences = {}
    for match in re.finditer(r'\{"id":[^,{}]+,"slug":"', data):
        product, _ = decoder.raw_decode(data, match.start())
        if not {"title", "artist", "price"} <= product.keys():
            continue
        product_url = urljoin(url, f"/sequences/{product['slug']}")
        sequence_name = " - ".join(x.strip() for x in (product["title"], product["artist"]) if x)
        price = f"${product['price']:.2f}" if product["price"] else "Free"
        sequences[product_url] = Sequence(
            name=sequence_name, vendor_id=vendor.id, link=product_url, price=price
        )
    return list(sequences.values())


def main() -> None:
    print(f"Loading {storename}")
    vendor = get_unique_vendor(storename)

    for url in vendor.urls:
        print(f"Loading {url.url}")
        response = http_get(url.url, headers={"User-Agent": "Mozilla/5.0"})
        soup = BeautifulSoup(response.text, "html.parser")
        sequences = get_products_from_page(soup=soup, url=url.url, vendor=vendor)
        if not sequences:
            raise SystemExit("No sequences found; has the site's page layout changed?")
        create_or_update_sequences(sequences)


if __name__ == "__main__":
    main()
