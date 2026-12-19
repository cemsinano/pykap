"""Refresh the bundled BIST company snapshot from KAP.

Run from the repository root:

    python scripts/refresh_company_data.py

It scrapes https://www.kap.org.tr/tr/bist-sirketler, prints what changed, and
overwrites pykap/data/bist_companies_general.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pykap.get_bist_companies import _get_bist_companies

DATA_FILE = Path(__file__).resolve().parent.parent / "pykap" / "data" / "bist_companies_general.json"


def main() -> int:
    new = _get_bist_companies(output_format="dict")
    old = json.loads(DATA_FILE.read_text(encoding="utf-8")) if DATA_FILE.exists() else []

    old_t = {c["ticker"] for c in old}
    new_t = {c["ticker"] for c in new}
    print(f"Companies: {len(old)} -> {len(new)}")
    print(f"Added ({len(new_t - old_t)}): {', '.join(sorted(new_t - old_t)) or '-'}")
    print(f"Removed ({len(old_t - new_t)}): {', '.join(sorted(old_t - new_t)) or '-'}")

    if len(new) < 0.9 * len(old):
        print("Refusing to write: the new list is more than 10% shorter than the old one. "
              "KAP's page layout may have changed.", file=sys.stderr)
        return 1

    DATA_FILE.write_text(json.dumps(new, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    print(f"Wrote {DATA_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
