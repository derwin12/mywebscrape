from my_funcs import create_or_update_sequences, get_unique_vendor
from xlightsforsale import get_products  # same WooCommerce product feed

storename = "Dancing Lights Design"


def main() -> None:
    print(f"Loading {storename}")
    vendor = get_unique_vendor(storename)

    for url in vendor.urls:
        print(f"Loading {url.url}")
        create_or_update_sequences(get_products(url.url, vendor))


if __name__ == "__main__":
    main()
