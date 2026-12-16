"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .pipeline import clean_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="messy-data-cleaner",
        description=(
            "Clean a messy Pakistani small-business customer/sales CSV into "
            "clean.csv, rejected.csv, duplicates.csv and an audit report. "
            "Numeric dates are read day-first (12/03/2026 = 2026-03-12)."
        ),
    )
    parser.add_argument("input", help="Path to the messy CSV file")
    parser.add_argument(
        "--outdir", default="output", help="Output directory (default: output)"
    )
    args = parser.parse_args(argv)

    try:
        audit = clean_file(args.input, args.outdir)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    outdir = Path(args.outdir)
    print(f"Input rows: {audit['input_rows']}")
    print(f"Clean rows: {audit['clean_rows']}  -> {outdir / 'clean.csv'}")
    print(f"Rejected rows: {audit['rejected_rows']}  -> {outdir / 'rejected.csv'}")
    print(
        f"Duplicate candidate pairs: {audit['duplicate_candidate_pairs']}"
        f"  -> {outdir / 'duplicates.csv'}"
    )
    print(f"Audit: {outdir / 'audit.md'} and {outdir / 'audit.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
