"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .pipeline import clean_files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="messy-data-cleaner",
        description=(
            "Clean and merge one or more messy Pakistani small-business "
            "customer/sales CSV or Excel (.xlsx) files into clean.csv, "
            "rejected.csv, duplicates.csv, unusual_amounts.csv, "
            "inactive_customers.csv, an audit report and a business "
            "report. Rules and simple statistics only, no ML. "
            "Text numeric dates are read day-first (12/03/2026 = "
            "2026-03-12); native Excel dates are used as stored."
        ),
    )
    parser.add_argument("--version", action="version",
                        version=f"messy-data-cleaner {__version__}")
    parser.add_argument(
        "inputs", nargs="+",
        help="One or more messy .csv/.xlsx files to clean and merge, "
             "for example January.xlsx February.xlsx March.xlsx",
    )
    parser.add_argument(
        "--outdir", default="output", help="Output directory (default: output)"
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help=(
            "Excel only, and only when every input is .xlsx: sheet to "
            "read in each workbook. By default each workbook's one "
            "customer/sales table is found automatically, and an "
            "ambiguous workbook is an error rather than a silent guess."
        ),
    )
    parser.add_argument(
        "--header-row",
        type=int,
        default=None,
        help=(
            "1-based row/line number of the column headings, applied "
            "to every input. By default each file's first 50 rows are "
            "searched, skipping title and blank rows above the table."
        ),
    )
    parser.add_argument(
        "--encoding", default=None,
        help=("CSV only, and only when every input is .csv: text "
              "encoding. By default UTF-8 (with or without BOM) is "
              "tried, then cp1252 for Windows/Excel exports; the "
              "encoding used is recorded in the audit."),
    )
    parser.add_argument(
        "--inactive-days", type=int, default=90,
        help=("A repeat customer (at least 2 clean orders by phone) is "
              "inactive when their last clean order is at least this "
              "many days before --as-of (default: 90)."),
    )
    parser.add_argument(
        "--as-of", default=None, metavar="YYYY-MM-DD",
        help=("Date inactive customers are measured against. Default: "
              "the latest clean order date in the combined data, not "
              "today."),
    )
    parser.add_argument(
        "--force", action="store_true",
        help=("Replace outputs that already exist in --outdir. Input "
              "files themselves are never overwritten, with or without "
              "--force."),
    )
    args = parser.parse_args(argv)

    try:
        audit = clean_files(
            args.inputs, args.outdir, sheet=args.sheet,
            header_row=args.header_row, encoding=args.encoding,
            force=args.force, inactive_days=args.inactive_days,
            as_of=args.as_of,
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    outdir = Path(args.outdir)
    for item in audit["inputs"]:
        detail = item["input_format"]
        if item.get("sheet"):
            detail += f", sheet {item['sheet']!r}"
        print(
            f"Input {item['source_file']}: {detail}, heading row "
            f"{item['header_row']}, {item['input_rows']} rows "
            f"(clean {item['clean_rows']}, rejected {item['rejected_rows']})"
        )
    print(f"Input rows: {audit['input_rows']}")
    print(f"Clean rows: {audit['clean_rows']}  -> {outdir / 'clean.csv'}")
    print(f"Rejected rows: {audit['rejected_rows']}  -> {outdir / 'rejected.csv'}")
    print(
        f"Duplicate candidate groups: {audit['duplicate_candidate_groups']}"
        f"  -> {outdir / 'duplicates.csv'}"
    )
    check = audit["unusual_amount_check"]
    if check["status"].startswith("evaluated"):
        print(
            f"Unusual amounts flagged for review: {audit['unusual_amount_rows']}"
            f"  -> {outdir / 'unusual_amounts.csv'}"
        )
    else:
        print(f"Unusual-amount check: {check['note']}")
    inactive = audit["inactive_customer_summary"]
    print(
        f"Inactive repeat customers: {audit['inactive_customers']} "
        f"(>= {inactive['inactive_days']} days before "
        f"{inactive['as_of'] or 'no clean order date'})"
        f"  -> {outdir / 'inactive_customers.csv'}"
    )
    print(f"Total sales from clean rows (PKR): {audit['total_sales_pkr']}")
    print(f"Audit: {outdir / 'audit.md'} and {outdir / 'audit.json'}")
    print(
        f"Business report: {outdir / 'business_report.md'} "
        f"and {outdir / 'business_report.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
