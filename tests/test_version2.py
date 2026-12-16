"""Version 2: Excel input, unusual amounts, and the business report.

Version 1 behaviour is covered unchanged in test_cleaner.py. Excel tests
are skipped, not failed, when the optional openpyxl dependency is absent.
"""

import contextlib
import csv
import io
import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from messy_data_cleaner.analysis import build_business_report, find_unusual_amounts
from messy_data_cleaner.cli import main
from messy_data_cleaner.pipeline import clean_file

try:
    import openpyxl  # noqa: F401
    from openpyxl import Workbook
except ImportError:  # pragma: no cover - depends on the environment
    Workbook = None

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ["Customer Name", "Mobile", "Email", "City", "Order Date", "Total"]


def read_csv(path):
    with Path(path).open(newline="") as handle:
        return list(csv.DictReader(handle))


def clean_row(source_row, amount, phone="+923000000001", city="Lahore",
              order_date="2026-03-12", name="Ali Raza"):
    return {
        "source_row": str(source_row), "customer_name": name, "phone": phone,
        "email": "", "city": city, "order_date": order_date,
        "amount_pkr": str(amount),
    }


def sales_sheet(workbook, title, header_row=1, rows=()):
    sheet = workbook.create_sheet(title)
    for column, header in enumerate(HEADERS, start=1):
        sheet.cell(row=header_row, column=column, value=header)
    for offset, row in enumerate(rows):
        for column, value in enumerate(row, start=1):
            if value is not None:
                sheet.cell(row=header_row + 1 + offset, column=column, value=value)
    return sheet


ONE_SALE = ["Ali Raza", "0300-0000001", None, "Lahore", date(2026, 3, 12), 12000]


@unittest.skipIf(Workbook is None, "openpyxl (the excel extra) is not installed")
class ExcelDemoTests(unittest.TestCase):
    def test_demo_sheet_header_titles_blanks_and_row_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = clean_file(ROOT / "data" / "messy_sales_sample.xlsx", tmp)
            self.assertEqual(audit["input_format"], "xlsx")
            self.assertEqual(audit["sheet"], "Sales 2026")  # not Instructions
            self.assertEqual(audit["header_row"], 4)  # below the title rows
            self.assertEqual(audit["blank_rows_ignored"], 1)
            self.assertEqual(
                (audit["input_rows"], audit["clean_rows"], audit["rejected_rows"]),
                (15, 12, 3),
            )
            self.assertTrue(audit["row_accounting_ok"])
            self.assertEqual(audit["duplicate_candidate_groups"], 1)

            clean = {int(r["source_row"]): r for r in read_csv(Path(tmp) / "clean.csv")}
            rejected = read_csv(Path(tmp) / "rejected.csv")
            # Actual Excel row numbers: data starts at 5, row 10 is blank.
            self.assertEqual(
                set(clean) | {int(r["source_row"]) for r in rejected},
                set(range(5, 21)) - {10},
            )
            # Text numeric dates stay day-first; native dates are as stored.
            self.assertEqual(clean[5]["order_date"], "2026-03-12")   # 12/03/2026
            self.assertEqual(clean[11]["order_date"], "2026-05-02")  # 02/05/2026
            self.assertEqual(clean[6]["order_date"], "2026-03-15")   # native date
            self.assertEqual(clean[9]["order_date"], "2026-04-18")   # native datetime
            # Native numbers: decimal amount, phone with its leading zero lost.
            self.assertEqual(clean[8]["amount_pkr"], "12500.5")
            self.assertEqual(clean[12]["phone"], "+923050000006")
            self.assertEqual(clean[13]["city"], "")  # blank city kept, not invented
            self.assertEqual(
                {r["reasons"] for r in rejected},
                {"invalid_email", "invalid_date", "invalid_phone"},
            )

    def test_demo_unusual_amount_and_report_reconcile(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = clean_file(ROOT / "data" / "messy_sales_sample.xlsx", tmp)
            out = Path(tmp)
            unusual = read_csv(out / "unusual_amounts.csv")
            self.assertEqual(len(unusual), 1)
            self.assertEqual(unusual[0]["source_row"], "14")
            self.assertEqual(unusual[0]["amount_pkr"], "1200000")
            self.assertEqual(unusual[0]["median_pkr"], "12250.25")
            self.assertEqual(unusual[0]["lower_bound_pkr"], "4156.25")
            self.assertEqual(unusual[0]["upper_bound_pkr"], "20606.25")
            self.assertEqual(unusual[0]["reason"], "above_upper_bound")
            # Flagged, never removed: the row is still clean and in the total.
            self.assertIn("14", {r["source_row"] for r in read_csv(out / "clean.csv")})

            report = json.loads((out / "business_report.json").read_text())
            self.assertEqual(report["total_sales_pkr"], "1332250.5")
            self.assertEqual(audit["total_sales_pkr"], "1332250.5")
            self.assertTrue(all(report["reconciliation"].values()))
            self.assertEqual(
                sum(Decimal(r["total_pkr"]) for r in report["sales_by_month"]),
                Decimal("1332250.5"),
            )
            self.assertEqual(
                sum(Decimal(r["total_pkr"]) for r in report["sales_by_city"]),
                Decimal("1332250.5"),
            )
            self.assertEqual(
                [(r["month"], r["orders"]) for r in report["sales_by_month"]],
                [("2026-03", 3), ("2026-04", 2), ("2026-05", 4), ("2026-06", 3)],
            )
            blank_city = [r for r in report["sales_by_city"] if r["city"] is None]
            self.assertEqual(blank_city[0]["total_pkr"], "13500")
            self.assertEqual(len(report["repeat_customers"]), 1)
            repeat = report["repeat_customers"][0]
            self.assertEqual(
                (repeat["phone"], repeat["orders"], repeat["total_pkr"]),
                ("+923000000001", 2, "20500"),
            )
            markdown = (out / "business_report.md").read_text()
            for text in ["Rs 1,332,250.5", "(blank)", "not fraud", "by phone"]:
                self.assertIn(text, markdown)


@unittest.skipIf(Workbook is None, "openpyxl (the excel extra) is not installed")
class ExcelSelectionTests(unittest.TestCase):
    def test_two_sales_sheets_are_an_error_until_sheet_is_chosen(self):
        with tempfile.TemporaryDirectory() as tmp:
            workbook = Workbook()
            workbook.remove(workbook.active)
            sales_sheet(workbook, "January", rows=[ONE_SALE])
            sales_sheet(workbook, "February", rows=[ONE_SALE, ONE_SALE])
            source = Path(tmp) / "two.xlsx"
            workbook.save(source)

            with self.assertRaisesRegex(ValueError, "More than one plausible.*--sheet"):
                clean_file(source, Path(tmp) / "out")
            audit = clean_file(source, Path(tmp) / "out", sheet="February")
            self.assertEqual((audit["sheet"], audit["input_rows"]), ("February", 2))

    def test_two_heading_rows_are_an_error_until_header_row_is_chosen(self):
        with tempfile.TemporaryDirectory() as tmp:
            workbook = Workbook()
            workbook.remove(workbook.active)
            sheet = sales_sheet(workbook, "Sales", rows=[ONE_SALE])
            for column, header in enumerate(HEADERS, start=1):
                sheet.cell(row=3, column=column, value=header)
            for column, value in enumerate(ONE_SALE, start=1):
                if value is not None:
                    sheet.cell(row=4, column=column, value=value)
            source = Path(tmp) / "twice.xlsx"
            workbook.save(source)

            with self.assertRaisesRegex(ValueError, "More than one plausible"):
                clean_file(source, Path(tmp) / "out")
            audit = clean_file(source, Path(tmp) / "out", header_row=3)
            self.assertEqual((audit["header_row"], audit["clean_rows"]), (3, 1))

    def test_missing_sheet_no_table_and_bad_rows_are_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            workbook = Workbook()
            workbook.active.title = "Notes"
            workbook.active["A1"] = "Nothing to clean here."
            source = Path(tmp) / "empty.xlsx"
            workbook.save(source)
            with self.assertRaisesRegex(ValueError, "No customer/sales heading row"):
                clean_file(source, Path(tmp) / "out")
            with self.assertRaisesRegex(ValueError, "No sheet named 'Sales'"):
                clean_file(source, Path(tmp) / "out", sheet="Sales")

    def test_native_negative_uncalculated_formula_and_extra_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            workbook = Workbook()
            workbook.remove(workbook.active)
            sheet = sales_sheet(workbook, "Sales", rows=[
                ["Ali Raza", "0300-0000001", None, "Lahore", date(2026, 3, 12), -5000],
                ["Ayesha Khan", "0321-0000002", None, "Karachi", date(2026, 3, 13), None],
            ])
            sheet["F3"] = "=6000*2"  # never calculated by Excel: reads as blank
            sheet["H2"] = "data beyond the headings"
            source = Path(tmp) / "bad.xlsx"
            workbook.save(source)

            audit = clean_file(source, Path(tmp) / "out")
            self.assertEqual(audit["rejected_rows"], 2)
            rejected = read_csv(Path(tmp) / "out" / "rejected.csv")
            self.assertEqual(
                [r["reasons"] for r in rejected],
                ["negative_amount", "missing_amount"],
            )
            # Kept under its column letter, not silently dropped.
            self.assertEqual(rejected[0]["(blank column H)"], "data beyond the headings")

    def test_cli_accepts_excel_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                code = main([
                    str(ROOT / "data" / "messy_sales_sample.xlsx"),
                    "--outdir", tmp, "--sheet", "Sales 2026", "--header-row", "4",
                ])
            self.assertEqual(code, 0)
            self.assertTrue((Path(tmp) / "business_report.md").is_file())


class UnusualAmountTests(unittest.TestCase):
    def test_high_and_low_flags_with_bounds(self):
        amounts = [100, 10000, 10500, 11000, 11500, 12000, 12500, 13000, 13500, 500000]
        rows = [clean_row(i + 2, a) for i, a in enumerate(amounts)]
        flagged, summary = find_unusual_amounts(rows)
        self.assertEqual(summary["status"], "evaluated")
        self.assertEqual(summary["lower_bound_pkr"], "7250")
        self.assertEqual(summary["upper_bound_pkr"], "16250")
        self.assertEqual(
            [(r["amount_pkr"], r["reason"]) for r in flagged],
            [("100", "below_lower_bound"), ("500000", "above_upper_bound")],
        )

    def test_small_sample_flags_nothing_however_large(self):
        rows = [clean_row(i + 2, a) for i, a in enumerate([10000] * 6 + [9999999])]
        flagged, summary = find_unusual_amounts(rows)
        self.assertEqual(flagged, [])
        self.assertEqual(summary["status"], "insufficient_data")
        self.assertIn("at least 8", summary["note"])

    def test_zero_iqr_fallback_flags_only_extremes(self):
        # Changed in 0.3.0: a fixed-price business no longer misses the
        # extra-zeros mistake, but ordinary variation stays unflagged.
        rows = [clean_row(i + 2, a) for i, a in enumerate([10000] * 9 + [500000])]
        flagged, summary = find_unusual_amounts(rows)
        self.assertEqual([r["amount_pkr"] for r in flagged], ["500000"])
        self.assertEqual(summary["status"], "evaluated_zero_iqr_fallback")
        self.assertEqual(summary["upper_bound_pkr"], "100000")


class ReportAndCsvTests(unittest.TestCase):
    def test_report_exact_decimals_blank_city_and_repeat_by_phone(self):
        rows = [
            clean_row(2, "10000.1", order_date="2026-03-01"),
            clean_row(3, "20000.2", city="", order_date="2026-04-01", name="A. Raza"),
            clean_row(4, "5000", phone="+923210000002", city="Karachi",
                      order_date="2026-04-02", name="Ayesha Khan"),
        ]
        report = build_business_report(
            input_file="x.csv",
            metadata={"input_format": "csv", "sheet": None, "header_row": 1,
                      "blank_rows_ignored": 0},
            input_rows=4, clean_rows=rows,
            rejected_rows=[{"source_row": "5", "reasons": "invalid_phone"}],
            rejection_reasons={"invalid_phone": 1},
            duplicate_candidate_groups=1,
            unusual_summary=find_unusual_amounts(rows)[1],
        )
        self.assertEqual(report["total_sales_pkr"], "35000.3")  # no float error
        self.assertTrue(all(report["reconciliation"].values()))
        self.assertEqual(report["repeat_customers"][0]["names_seen"],
                         ["A. Raza", "Ali Raza"])
        self.assertEqual(report["data_quality"]["rejected_rows"], 1)

    def test_csv_demo_gains_unusual_and_report_without_losing_v1_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = clean_file(ROOT / "data" / "messy_sales_sample.csv", tmp)
            self.assertEqual(
                (audit["input_rows"], audit["clean_rows"], audit["rejected_rows"],
                 audit["duplicate_candidate_groups"]),
                (18, 10, 8, 4)  # duplicate groups, not pairs,
            )
            self.assertEqual(audit["total_sales_pkr"], "20450301")
            unusual = read_csv(Path(tmp) / "unusual_amounts.csv")
            # The 2-crore sale is flagged for review and stays in clean.csv.
            self.assertEqual([(r["source_row"], r["amount_pkr"]) for r in unusual],
                             [("9", "20000000")])
            report = json.loads((Path(tmp) / "business_report.json").read_text())
            self.assertTrue(all(report["reconciliation"].values()))

    def test_unsupported_type_and_excel_options_on_csv_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "sales.xls"
            old.write_bytes(b"not a workbook")
            with self.assertRaisesRegex(ValueError, "saved as .xlsx"):
                clean_file(old, Path(tmp) / "out")
            with self.assertRaisesRegex(ValueError, "only applies to Excel"):
                clean_file(ROOT / "data" / "messy_sales_sample.csv",
                           Path(tmp) / "out", sheet="Sales")


if __name__ == "__main__":
    unittest.main()
