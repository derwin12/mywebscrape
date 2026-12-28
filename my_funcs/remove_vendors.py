"""Remove vendors, along with their URLs and sequences, from the database.

Shows what it would delete unless --apply is given. With --apply, the
database is first backed up next to the original.

    python my_funcs/remove_vendors.py "Vendor Name" ["Another Vendor" ...] [--db path/to/sequences.db] [--apply]
"""
import argparse
import sqlite3
from datetime import datetime
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vendors", nargs="+", help="exact vendor names")
    parser.add_argument("--db", default="app/sequences.db")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    if not Path(args.db).is_file():
        raise SystemExit(f"No database at {args.db}")
    con = sqlite3.connect(args.db)

    # Look every name up before deleting anything, so a typo stops the run.
    doomed = []
    for name in dict.fromkeys(args.vendors):
        row = con.execute("SELECT id FROM vendor WHERE name = ?", (name,)).fetchone()
        if not row:
            raise SystemExit(f"No vendor named {name!r}; nothing deleted")
        doomed.append((row[0], name))

    for vendor_id, name in doomed:
        urls = con.execute("SELECT url FROM base_url WHERE vendor_id = ?", (vendor_id,)).fetchall()
        sequences = con.execute("SELECT name, link FROM sequence WHERE vendor_id = ?", (vendor_id,)).fetchall()
        print(f"{name} (id {vendor_id}): {len(urls)} urls, {len(sequences)} sequences")
        for (url,) in urls:
            print(f"    url: {url}")
        for seq_name, link in sequences:
            print(f"    {seq_name} | {link}")

    if not args.apply:
        print("Dry run; add --apply to delete.")
        return

    backup_path = f"{args.db}.{datetime.now():%Y%m%d-%H%M%S}.bak"
    backup = sqlite3.connect(backup_path)
    con.backup(backup)
    backup.close()
    print(f"Backed up to {backup_path}")

    with con:  # one transaction: all of it or none of it
        for vendor_id, _ in doomed:
            con.execute("DELETE FROM sequence WHERE vendor_id = ?", (vendor_id,))
            con.execute("DELETE FROM base_url WHERE vendor_id = ?", (vendor_id,))
            con.execute("DELETE FROM vendor WHERE id = ?", (vendor_id,))
    print(f"Deleted {len(doomed)} vendors.")


if __name__ == "__main__":
    main()
