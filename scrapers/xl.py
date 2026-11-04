import argparse
import re
from urllib.parse import urljoin

from app import Sequence, Vendor
from bs4 import BeautifulSoup
from my_funcs import create_or_update_sequences, get_unique_vendor, http_get, limit_pagination, link_variants


storename = "xLightsSequences"

# xlightsseq.com blocks scrapers, but sequencescout.com publishes a daily JSON
# feed (refreshed around 11:00 UTC) that lists its xlightsseq.com listings.
SEQUENCESCOUT_FEED = "https://sequencehubstorage.blob.core.windows.net/data/sequences.json"
NAME_PATTERN = r"[^A-Za-z0-9\-\'\.()&]+"
# A normal day adds a few sequences; many more means the filters below missed something.
MAX_NEW = 25

# The site scraper skipped xlightsseq.com's "Vendor" and "Model" categories, but
# the feed has no category. These creators post their shop catalogs in the
# Vendor category (several have their own scraper), so skip them by name.
SKIP_CREATORS = {
    "lightlink",
    "Showstopper Sequences",
    "Lights on Abby Sequences",
    "Visionary Light Shows",
    "hausofholidaylights",
    "Spectacle of Light Seq",
    "PixelSequencePros",
    "Dancing Lights Design",
    "Luminary light shows",
    "vividsequences",
    "aroundtheworldsequences",
    "tinkerforwardHL",
    "JL PIXEL SEQUENCE",
    "RgbDisplays",
    "SequenceDepot",
}
# Prop/model files from the Model category, matched by title.
MODEL_TITLE = re.compile(
    r"\bmodels?\b|build a light show|boscoyo|megawreath|spinarchy|wire watts|wire frame|singing tree by|"
    r"candy cane effects|cactus 3d|snowflake single color|wreath plain|mega tree only",
    re.I,
)


def skip_reason(listing: dict, name: str) -> str | None:
    # Add-ons (mega tree only, HD, moving heads) are partial sequences for a main one.
    if listing.get("listingType") == "addon" or listing.get("listingCategory"):
        return "add-on"
    if "delete" in name.lower():
        return "deleted"
    if listing.get("creator") in SKIP_CREATORS:
        return f"vendor {listing.get('creator')}"
    if MODEL_TITLE.search(name):
        return "model"
    return None


def iter_sequencescout_listings():
    """Yield (listing, cleaned name) for each xlightsseq.com listing in the feed."""
    print(f"Loading {SEQUENCESCOUT_FEED}")
    songs = http_get(SEQUENCESCOUT_FEED, timeout=60.0).json()
    seen = set()
    for song in songs:
        for listing in song.get("vendors", []):
            url = listing.get("url", "")
            if "xlightsseq.com/" not in url or url in seen:
                continue
            seen.add(url)
            name = re.sub(NAME_PATTERN, " ", listing.get("siteTitle") or song["songTitle"]).strip()
            yield listing, name


def get_products_from_sequencescout(vendor: Vendor) -> list[Sequence]:
    sequences = []
    for listing, sequence_name in iter_sequencescout_listings():
        reason = skip_reason(listing, sequence_name)
        if reason:
            print(f"Skipping ({reason}) {sequence_name}")
            continue
        price = listing.get("price") or 0
        price = f"${price:.2f}" if price > 0 else "Free"
        sequences.append(Sequence(name=sequence_name, vendor_id=vendor.id, link=listing["url"], price=price))
    return sequences


@limit_pagination
def get_products_from_page(
    soup: BeautifulSoup, url: str, vendor: Vendor, follow_next: bool = True
) -> list[Sequence]:

    products = soup.find_all("div", class_="structItem")
    sequences = []
    pattern = NAME_PATTERN
    for product in products:
        category = product.find("a", class_="labelLink").text.lower()
        s = (
            product.find("div", class_="structItem-title")
            .find("a", attrs={"data-tp-primary": "on"})
            .text
        )
        sequence_name = re.sub(pattern, " ", s).strip()
        if sequence_name == "Thunderstruck - AC DC":
            print(f"Testing")
        if any(x in category.lower() for x in ["model", "vendor"]):
            print(f"Skipping ({category}) {sequence_name}")
            continue
        if any(x in sequence_name.lower() for x in ["delete"]):
            print(f"Skipping {sequence_name}")
            continue
        product_url = urljoin(
            url,
            product.find("div", class_="structItem-title").find(
                "a", attrs={"data-tp-primary": "on"}
            )["href"],
        )
        price_text = product.find("span", class_="label--primary")
        username = product.find('a', class_='username').text.strip()
        if username == "lightlink":
            print(f"Skipping {username} {sequence_name}")
            continue
        price = price_text.text if price_text else "Free"
        if price == "0.00":
            price = "Free"
        sequences.append(
            Sequence(
                name=sequence_name, vendor_id=vendor.id, link=product_url, price=price
            )
        )
    next_page = soup.find(class_="pageNav-jump pageNav-jump--next")
    if next_page and follow_next:
        next_page_url = urljoin(url, soup.find("a", class_="pageNav-jump pageNav-jump--next")["href"])  # type: ignore
        print(f"Loading {next_page_url}")
        response = http_get(next_page_url, timeout=30.0)
        next_soup = BeautifulSoup(response.text, "html.parser")
        sequences.extend(get_products_from_page(soup=next_soup, url=url, vendor=vendor))

    return sequences


def main(file: str | None = None, dry_run: bool = False, direct: bool = False, force: bool = False) -> None:
    print(f"Loading {storename}")
    vendor = get_unique_vendor(storename)

    if not file and not direct:
        sequences = get_products_from_sequencescout(vendor)
        print(f"Found {len(sequences)} sequences in the sequencescout.com feed")
        if not sequences:
            raise SystemExit("No xlightsseq.com listings found in the sequencescout.com feed")
        new, repriced = [], []
        for seq in sequences:
            curr = Sequence.query.filter(Sequence.link.in_(link_variants(seq.link))).first()
            if not curr:
                new.append(seq)
            elif curr.price != seq.price:
                repriced.append((seq, curr.price))
        for seq in new:
            print(f"  NEW   {seq.name} | {seq.price} | {seq.link}")
        for seq, old_price in repriced:
            print(f"  PRICE {seq.name} | {old_price} -> {seq.price} | {seq.link}")
        print(f"{len(new)} new, {len(repriced)} price changes, {len(sequences) - len(new) - len(repriced)} unchanged")
        if dry_run:
            return
        if len(new) > MAX_NEW and not force:
            raise SystemExit(
                f"Refusing to add {len(new)} new sequences (limit {MAX_NEW}); nothing saved. "
                "Check the list above and rerun with --force if it is right."
            )
        create_or_update_sequences(sequences)
        return

    if file:
        # The site blocks scrapers with a bot check, so parse a page saved from a browser instead.
        # Links are resolved against the vendor URL, and next-page links are not followed.
        print(f"Loading saved page {file}")
        with open(file, encoding="utf-8") as f:
            soup = BeautifulSoup(f.read(), "html.parser")
        sequences = get_products_from_page(
            soup=soup, url=vendor.urls[0].url, vendor=vendor, follow_next=False
        )
        print(f"Found {len(sequences)} sequences in saved page")
        if not sequences:
            raise SystemExit("No sequences found; is this a saved xlightsseq.com/sequences/ page?")
        if dry_run:
            for seq in sequences:
                print(f"  {seq.name} | {seq.price} | {seq.link}")
            return
        create_or_update_sequences(sequences)
        return

    for url in vendor.urls:
        print(f"Loading {url.url}")
        response = http_get(url.url, timeout=30.0)
        soup = BeautifulSoup(response.text, "html.parser")
        sequences = get_products_from_page(soup=soup, url=url.url, vendor=vendor)

        create_or_update_sequences(sequences)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=f"Scrape {storename}")
    parser.add_argument("--file", help="parse a saved HTML page instead of fetching the site")
    parser.add_argument("--direct", action="store_true", help="scrape xlightsseq.com directly instead of the sequencescout.com feed")
    parser.add_argument("--dry-run", action="store_true", help="list sequences without saving (feed or --file)")
    parser.add_argument("--force", action="store_true", help=f"allow a feed run to add more than {MAX_NEW} new sequences")
    args = parser.parse_args()
    main(file=args.file, dry_run=args.dry_run, direct=args.direct, force=args.force)
