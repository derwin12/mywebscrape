"""Remove xlightsseq.com rows that the xl.py scraper now skips.

The first sequencescout.com feed runs of scrapers/xl.py added vendor
catalogs and model files that the old site scraper skipped. This deletes
xLightsSequences rows whose link the scraper now skips, but only rows
created on or after --since, so rows from before the feed change are kept.
With --all, every xLightsSequences row created since then is removed, which
undoes the load entirely; the next scraper run adds back any that belong.

Shows what it would delete unless --apply is given.

    PYTHONPATH=. python my_funcs/xl_remove_skipped.py [path/to/sequences.db] [--since YYYY-MM-DD] [--all] [--apply]
"""
import argparse
import sqlite3

from scrapers.xl import iter_sequencescout_listings, skip_reason, storename


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("db_path", nargs="?", default="app/sequences.db")
    parser.add_argument("--since", default="2026-11-04", help="only rows created on/after this date (UTC)")
    parser.add_argument("--all", action="store_true", help="remove every row created since --since (undo the load)")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    skipped = {}
    if not args.all:
        for listing, name in iter_sequencescout_listings():
            reason = skip_reason(listing, name)
            if reason:
                skipped[listing["url"].rstrip("/")] = reason

    con = sqlite3.connect(args.db_path)
    vendor = con.execute("SELECT id FROM vendor WHERE name = ?", (storename,)).fetchone()
    if not vendor:
        raise SystemExit(f"No vendor named {storename}")
    rows = con.execute(
        "SELECT id, name, price, link, time_created FROM sequence WHERE vendor_id = ? AND time_created >= ?",
        (vendor[0], args.since),
    ).fetchall()
    doomed = rows if args.all else [r for r in rows if r[3].rstrip("/") in skipped]

    for row_id, name, price, link, created in doomed:
        print(f"{skipped.get(link.rstrip('/'), 'added since ' + args.since):35} | {name} | {price} | {created}")
    print(f"{len(rows)} rows created since {args.since}; {len(doomed)} would be removed")

    if args.apply and doomed:
        con.executemany("DELETE FROM sequence WHERE id = ?", [(r[0],) for r in doomed])
        con.commit()
        print(f"Deleted {len(doomed)} rows. Run my_funcs/update_vendor_counts.py to refresh counts.")
    elif doomed:
        print("Dry run; add --apply to delete.")


if __name__ == "__main__":
    main()
