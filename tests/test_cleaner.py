import csv
import json
import tempfile
import unittest
from pathlib import Path

from messy_data_cleaner.normalize import (
    clean_amount,
    clean_city,
    clean_date,
    clean_email,
    clean_phone,
    detect_columns,
)
from messy_data_cleaner.pipeline import clean_file

ROOT = Path(__file__).resolve().parents[1]


class PhoneTests(unittest.TestCase):
    def test_common_forms_become_one_canonical_number(self):
        forms = [
            "0300-0000001", "0300 0000001", "+92 300 0000001",
            "923000000001", "00923000000001", "3000000001", "(0300) 0000001",
        ]
        self.assertEqual({clean_phone(f) for f in forms}, {"+923000000001"})

    def test_landline_short_and_missing_are_rejected(self):
        for bad, reason in [
            ("042-35700000", "invalid_phone"),
            ("0300-123", "invalid_phone"),
            ("", "missing_phone"),
            ("call me", "invalid_phone"),
        ]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, reason):
                clean_phone(bad)


class DateTests(unittest.TestCase):
    def test_day_first_policy(self):
        self.assertEqual(clean_date("12/03/2026"), "2026-03-12")
        self.assertEqual(clean_date("03/04/2026"), "2026-04-03")
        self.assertEqual(clean_date("21-05-2026"), "2026-05-21")

    def test_iso_and_named_months(self):
        self.assertEqual(clean_date("2026-03-20"), "2026-03-20")
        self.assertEqual(clean_date("15 Mar 2026"), "2026-03-15")
        self.assertEqual(clean_date("May 2, 2026"), "2026-05-02")

    def test_invalid_dates_are_not_flipped_or_guessed(self):
        for bad in ["04/13/2026", "31/02/2026", "13/04/26", "yesterday"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "invalid_date"):
                clean_date(bad)


class AmountTests(unittest.TestCase):
    def test_pkr_forms(self):
        cases = {
            "Rs 12,000/-": "12000",
            "PKR 8500": "8500",
            "1,25,000": "125000",
            "12500.50": "12500.5",
            "1.5 lakh": "150000",
            "75 thousand": "75000",
            "2 crore": "20000000",
            "0": "0",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_amount(raw), expected)

    def test_bad_amounts(self):
        for bad, reason in [
            ("-5000", "negative_amount"),
            ("(5,000)", "negative_amount"),
            ("", "missing_amount"),
            ("free", "invalid_amount"),
        ]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, reason):
                clean_amount(bad)


class FieldAndColumnTests(unittest.TestCase):
    def test_city_alias_and_unknown_city_preserved(self):
        self.assertEqual(clean_city(" LHR "), "Lahore")
        self.assertEqual(clean_city("chiniot"), "Chiniot")

    def test_email(self):
        self.assertEqual(clean_email(" ALI@Example.COM "), "ali@example.com")
        self.assertEqual(clean_email(""), "")
        with self.assertRaisesRegex(ValueError, "invalid_email"):
            clean_email("ali-at-example.com")

    def test_column_aliases(self):
        mapping = detect_columns(
            ["Customer Name", "Mobile", "Email", "City", "Order Date", "Total"]
        )
        self.assertEqual(mapping["phone"], "Mobile")
        self.assertEqual(mapping["amount_pkr"], "Total")

    def test_missing_required_column_is_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, "Missing required column.*phone"):
            detect_columns(["Name", "Date", "Amount"])


class PipelineTests(unittest.TestCase):
    def test_demo_row_accounting_outputs_and_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = clean_file(ROOT / "data" / "messy_sales_sample.csv", tmp)
            self.assertEqual(audit["input_rows"], 18)
            self.assertEqual(audit["clean_rows"], 10)
            self.assertEqual(audit["rejected_rows"], 8)
            self.assertTrue(audit["row_accounting_ok"])
            # Groups, not pairs: 2 same-phone, 1 possible double entry,
            # 1 similar-name group (was 3 pair rows before 0.3.0).
            self.assertEqual(audit["duplicate_candidate_groups"], 4)

            out = Path(tmp)
            for name in ["clean.csv", "rejected.csv", "duplicates.csv",
                         "audit.json", "audit.md"]:
                self.assertTrue((out / name).is_file(), name)
            self.assertEqual(
                json.loads((out / "audit.json").read_text())["input_rows"], 18
            )

            with (out / "clean.csv").open(newline="") as handle:
                clean = list(csv.DictReader(handle))
            self.assertEqual(clean[0]["customer_name"], "Ali Raza")
            self.assertEqual(clean[0]["phone"], "+923000000001")
            self.assertEqual(clean[0]["city"], "Lahore")
            self.assertEqual(clean[0]["order_date"], "2026-03-12")
            self.assertEqual(clean[0]["amount_pkr"], "12000")

            with (out / "rejected.csv").open(newline="") as handle:
                rejected = list(csv.DictReader(handle))
            self.assertTrue(all(row["reasons"] for row in rejected))
            # No silent loss: clean + rejected source rows = every input line.
            seen = {int(r["source_row"]) for r in clean + rejected}
            self.assertEqual(seen, set(range(2, 20)))

            with (out / "duplicates.csv").open(newline="") as handle:
                duplicates = list(csv.DictReader(handle))
            reasons = ";".join(r["match_reasons"] for r in duplicates)
            self.assertIn("same_phone", reasons)
            self.assertIn("possible_duplicate_order", reasons)
            self.assertIn("similar_name_same_city", reasons)

    def test_optional_email_and_city_columns_may_be_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "in.csv"
            source.write_text(
                "Name,Phone,Date,Amount\nAli Raza,0300-0000001,2026-03-12,12000\n"
            )
            audit = clean_file(source, Path(tmp) / "out")
            self.assertEqual(audit["clean_rows"], 1)


if __name__ == "__main__":
    unittest.main()
