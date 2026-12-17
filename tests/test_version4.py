"""Version 4: merge many files and find inactive repeat customers."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from messy_data_cleaner.analysis import find_inactive_customers
from messy_data_cleaner.cli import main
from messy_data_cleaner.pipeline import clean_file, clean_files

JAN = """Name,Mobile,City,Date,Total,Product
Ali Raza,0300-0000001,Lahore,01/01/2026,1000,Shoes
Ali Raza,0300-0000001,Lahore,15/01/2026,2000,Shoes
Fatima Noor,0321-0000002,Karachi,05/01/2026,500,Bag
Bad Row,123,Lahore,06/01/2026,900,Hat
"""

FEB = """Customer Name,Phone,Email,Order Date,Grand Total,Quantity
Ali Raza,+923000000001,ali@example.com,01/01/2026,1000,1
Ayesha Khan,0333-0000003,ayesha@example.com,10/02/2026,700,2
Ayesha Khan,0333-0000003,ayesha@example.com,20/02/2026,800,1
"""


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class MergeFilesTests(unittest.TestCase):
    def test_merge_two_csvs_union_columns_provenance_and_cross_file_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jan = write(root / "jan.csv", JAN)
            feb = write(root / "feb.csv", FEB)
            out = root / "out"
            audit = clean_files(
                [jan, feb], out, inactive_days=90, as_of="2026-05-02"
            )

            self.assertEqual(
                (audit["input_rows"], audit["clean_rows"],
                 audit["rejected_rows"]),
                (7, 6, 1),
            )
            self.assertTrue(audit["row_accounting_ok"])
            self.assertEqual(
                [(i["source_file"], i["input_rows"], i["clean_rows"],
                  i["rejected_rows"]) for i in audit["inputs"]],
                [("jan.csv", 4, 3, 1), ("feb.csv", 3, 3, 0)],
            )
            self.assertEqual(
                audit["inputs"][0]["column_mapping"]["phone"], "Mobile"
            )
            self.assertEqual(
                audit["inputs"][1]["column_mapping"]["phone"], "Phone"
            )

            clean = read_csv(out / "clean.csv")
            self.assertEqual(
                [(r["source_file"], r["source_row"]) for r in clean],
                [("jan.csv", "2"), ("jan.csv", "3"), ("jan.csv", "4"),
                 ("feb.csv", "2"), ("feb.csv", "3"), ("feb.csv", "4")],
            )
            # Extra columns are the union; missing ones stay blank.
            self.assertEqual(clean[0]["Product"], "Shoes")
            self.assertEqual(clean[0]["Quantity"], "")
            self.assertEqual(clean[3]["Product"], "")
            self.assertEqual(clean[3]["Quantity"], "1")

            rejected = read_csv(out / "rejected.csv")
            self.assertEqual(len(rejected), 1)
            self.assertEqual(rejected[0]["source_file"], "jan.csv")
            self.assertEqual(rejected[0]["source_row"], "5")
            self.assertEqual(rejected[0]["Name"], "Bad Row")
            self.assertEqual(rejected[0]["Product"], "Hat")
            self.assertEqual(rejected[0]["Customer Name"], "")
            self.assertEqual(rejected[0]["Quantity"], "")

            duplicates = read_csv(out / "duplicates.csv")
            possible = [
                r for r in duplicates
                if r["candidate_type"] == "possible_duplicate_order"
            ]
            self.assertEqual(len(possible), 1)
            self.assertEqual(possible[0]["source_files"], "jan.csv;feb.csv")
            self.assertEqual(
                possible[0]["source_references"], "jan.csv:2;feb.csv:2"
            )

            inactive = read_csv(out / "inactive_customers.csv")
            self.assertEqual(len(inactive), 1)
            row = inactive[0]
            self.assertEqual(row["phone"], "+923000000001")
            self.assertEqual(row["order_count"], "3")
            self.assertEqual(row["total_spent_pkr"], "4000")
            self.assertEqual(row["average_order_pkr"], "1333.33")
            self.assertEqual(row["first_order_date"], "2026-01-01")
            self.assertEqual(row["last_order_date"], "2026-01-15")
            # Wait: the February file repeats the 1 Jan order, so the
            # last order is still 15 Jan; 15 Jan -> 2 May is 107 days.
            self.assertEqual(row["days_since_last_order"], "107")
            self.assertEqual(row["typical_gap_days"], "7")
            self.assertEqual(row["source_files"], "jan.csv;feb.csv")
            self.assertEqual(audit["inactive_customers"], 1)

            report = json.loads((out / "business_report.json").read_text())
            self.assertEqual(
                [i["source_file"] for i in report["input_files"]],
                ["jan.csv", "feb.csv"],
            )
            self.assertEqual(len(report["inactive_customers"]), 1)
            self.assertIn(
                "Inactive repeat customers",
                (out / "business_report.md").read_text(),
            )
            self.assertIn("jan.csv", (out / "audit.md").read_text())

    def test_duplicate_basenames_are_disambiguated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = write(root / "a" / "shop" / "sales.csv", JAN)
            second = write(root / "b" / "shop" / "sales.csv", FEB)
            out = root / "out"
            audit = clean_files([first, second], out)
            self.assertEqual(
                audit["input_files"],
                ["shop/sales.csv (1)", "shop/sales.csv (2)"],
            )
            clean = read_csv(out / "clean.csv")
            self.assertEqual(clean[0]["source_file"], "shop/sales.csv (1)")
            self.assertEqual(clean[-1]["source_file"], "shop/sales.csv (2)")

    def test_no_input_is_ever_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jan = write(root / "jan.csv", JAN)
            out = root / "out"
            trapped = write(out / "clean.csv", FEB)
            with self.assertRaisesRegex(
                ValueError, "Refusing to overwrite the input"
            ):
                clean_files([jan, trapped], out, force=True)

    def test_mixed_csv_xlsx_and_option_errors(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jan = write(root / "jan.csv", JAN)
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "March"
            sheet.append(["Name", "Mobile", "Date", "Total", "Channel"])
            sheet.append(["Ali Raza", "0300-0000001", "01/03/2026", 3000,
                          "WhatsApp"])
            mar = root / "mar.xlsx"
            workbook.save(mar)

            with self.assertRaisesRegex(ValueError, "only applies to Excel"):
                clean_files([jan, mar], root / "o1", sheet="March")
            with self.assertRaisesRegex(ValueError, "only applies to CSV"):
                clean_files([jan, mar], root / "o2", encoding="utf-8")

            audit = clean_files([jan, mar], root / "out")
            self.assertEqual(audit["input_format"], "mixed")
            self.assertEqual(
                [(i["source_file"], i["input_format"], i["sheet"])
                 for i in audit["inputs"]],
                [("jan.csv", "csv", None), ("mar.xlsx", "xlsx", "March")],
            )
            clean = read_csv(root / "out" / "clean.csv")
            self.assertEqual(clean[-1]["source_file"], "mar.xlsx")
            self.assertEqual(clean[-1]["Channel"], "WhatsApp")
            self.assertEqual(clean[0]["Channel"], "")

    def test_cli_accepts_many_inputs_and_inactive_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            jan = write(root / "jan.csv", JAN)
            feb = write(root / "feb.csv", FEB)
            out = root / "out"
            code = main([
                str(jan), str(feb), "--outdir", str(out),
                "--inactive-days", "60", "--as-of", "2026-05-02",
            ])
            self.assertEqual(code, 0)
            self.assertTrue((out / "inactive_customers.csv").is_file())
            self.assertEqual(
                main([str(jan), "--outdir", str(root / "o2"),
                      "--inactive-days", "0"]),
                2,
            )


class InactiveCustomerTests(unittest.TestCase):
    def row(self, source_row, phone, order_date, amount="1000",
            source_file="jan.csv", name="Ali Raza", city="Lahore"):
        return {
            "source_file": source_file, "source_row": str(source_row),
            "customer_name": name, "phone": phone, "email": "",
            "city": city, "order_date": order_date, "amount_pkr": amount,
        }

    def test_default_as_of_is_latest_clean_order_not_today(self):
        rows = [
            self.row(2, "+923000000001", "2026-01-01"),
            self.row(3, "+923000000001", "2026-01-31", amount="3000"),
            self.row(4, "+923210000002", "2026-05-01", name="Fatima Noor"),
            self.row(5, "+923210000002", "2026-05-11", name="Fatima Noor"),
            # One-order customer: never "regular", however old.
            self.row(6, "+923330000003", "2025-01-01", name="Ayesha Khan"),
        ]
        inactive, summary = find_inactive_customers(rows)
        self.assertEqual(summary["as_of"], "2026-05-11")
        self.assertEqual(summary["as_of_source"], "latest_clean_order_date")
        self.assertEqual([r["phone"] for r in inactive], ["+923000000001"])
        self.assertEqual(inactive[0]["days_since_last_order"], "100")
        self.assertEqual(inactive[0]["typical_gap_days"], "30")
        self.assertEqual(inactive[0]["average_order_pkr"], "2000")

    def test_threshold_boundary_and_validation(self):
        rows = [
            self.row(2, "+923000000001", "2026-01-01"),
            self.row(3, "+923000000001", "2026-01-02"),
        ]
        # 2 Jan -> 2 Apr is exactly 90 days: included ("at least").
        inactive, _ = find_inactive_customers(
            rows, inactive_days=90, as_of="2026-04-02"
        )
        self.assertEqual(len(inactive), 1)
        inactive, _ = find_inactive_customers(
            rows, inactive_days=91, as_of="2026-04-02"
        )
        self.assertEqual(inactive, [])
        with self.assertRaisesRegex(ValueError, "positive"):
            find_inactive_customers(rows, inactive_days=0)
        with self.assertRaisesRegex(ValueError, "ISO date"):
            find_inactive_customers(rows, as_of="02/04/2026")
        with tempfile.TemporaryDirectory() as tmp:
            src = write(Path(tmp) / "jan.csv", JAN)
            with self.assertRaisesRegex(ValueError, "positive"):
                clean_file(src, Path(tmp) / "out", inactive_days=-1)
            with self.assertRaisesRegex(ValueError, "ISO date"):
                clean_file(src, Path(tmp) / "out", as_of="2026-13-01")


if __name__ == "__main__":
    unittest.main()
