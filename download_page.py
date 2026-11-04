"""Download a web page with Selenium (headless Chrome) and save its HTML.

A real browser runs the page's JavaScript, so this gets content that a plain
HTTP request misses, and it can sit through some bot-check pages.

Usage:
    python download_page.py https://example.com/page
    python download_page.py https://example.com/page -o saved/page.html
    python download_page.py https://example.com/page --wait-for "div.structItem"
"""
import argparse
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

if os.name != "posix":
    import selenium.webdriver.chrome.service as Service
    from chromedriver_py import binary_path
else:
    from selenium.webdriver.chrome.service import Service

# Headless Chrome announces itself as "HeadlessChrome"; use a normal one instead.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)

# Text that usually means we're looking at a bot-check page, not the real one.
BOT_CHECK_MARKERS = [
    "just a moment",
    "cf-challenge",
    "verify you are human",
    "checking your browser",
    "validating browser",  # xlightsseq.com bot guard
    "zeebotguardconfig",
]


def default_filename(url: str) -> str:
    """Build a file name like 'example.com_some_page.html' from the URL."""
    parsed = urlparse(url)
    name = f"{parsed.netloc}{parsed.path}".rstrip("/")
    name = re.sub(r"[^A-Za-z0-9.\-]+", "_", name)
    return f"{name or 'page'}.html"


def make_driver(show: bool) -> webdriver.Chrome:
    options = Options()
    if not show:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument(f"--user-agent={USER_AGENT}")
    if os.name != "posix":
        return webdriver.Chrome(service=Service.Service(binary_path), options=options)
    return webdriver.Chrome(service=Service("/usr/bin/chromedriver"), options=options)


def looks_like_bot_check(html: str) -> bool:
    html = html.lower()
    return any(marker in html for marker in BOT_CHECK_MARKERS)


def wait_for_page(driver: webdriver.Chrome, timeout: int, selector: str | None) -> bool:
    """Wait until the page is past any bot check (and the selector shows up, if given)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        ready = not looks_like_bot_check(driver.page_source)
        if ready and selector:
            ready = bool(driver.find_elements(By.CSS_SELECTOR, selector))
        if ready:
            return True
        time.sleep(1)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Download a web page with Selenium")
    parser.add_argument("url", help="the page to download")
    parser.add_argument("-o", "--output", help="where to save it (default: name based on the URL)")
    parser.add_argument("--wait-for", metavar="CSS", help="wait until this CSS selector is on the page")
    parser.add_argument("--timeout", type=int, default=30, help="seconds to wait for the page (default 30)")
    parser.add_argument("--show", action="store_true", help="show the browser window (not headless)")
    args = parser.parse_args()

    output = Path(args.output or default_filename(args.url))

    print(f"Downloading {args.url}")
    try:
        driver = make_driver(args.show)
    except WebDriverException as exc:
        sys.exit(f"Could not start Chrome: {exc.msg}")
    try:
        driver.get(args.url)
        if not wait_for_page(driver, args.timeout, args.wait_for):
            print(f"Warning: page didn't finish loading within {args.timeout}s; saving what we have.")
        html = driver.page_source
    except WebDriverException as exc:
        sys.exit(f"Download failed: {exc.msg}")
    finally:
        driver.quit()

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
    print(f"Saved {len(html):,} characters to {output}")

    if looks_like_bot_check(html):
        print("Warning: this still looks like a bot-check page, not the real content.")


if __name__ == "__main__":
    main()
