"""Regression tests for the 0.3.0 audit fixes (items 1-14)."""
import csv, json, tempfile, unittest
from datetime import date
from pathlib import Path

from messy_data_cleaner.analysis import find_unusual_amounts
from messy_data_cleaner.cli import main
from messy_data_cleaner.duplicates import find_duplicate_candidates
from messy_data_cleaner.normalize import clean_amount, clean_date, clean_email, detect_columns
from messy_data_cleaner.pipeline import clean_file

try:
    from openpyxl import Workbook
except ImportError:
    Workbook = None

ROOT = Path(__file__).resolve().parents[1]
H = ["Customer Name", "Mobile", "Email", "City", "Order Date", "Total"]
SALE = ["Ali Raza", "0300-0000001", None, "Lahore", date(2026, 3, 12), 12000]

def read_csv(p):
    with Path(p).open(newline="", encoding="utf-8") as h: return list(csv.DictReader(h))

def write(tmp, text, name="in.csv"):
    p = Path(tmp) / name; p.write_text(text, encoding="utf-8"); return p

def sheet(wb, title, headers=H, rows=(), header_row=1):
    ws = wb.create_sheet(title)
    for c, v in enumerate(headers, 1): ws.cell(row=header_row, column=c, value=v)
    for i, row in enumerate(rows):
        for c, v in enumerate(row, 1):
            if v is not None: ws.cell(row=header_row+1+i, column=c, value=v)
    return ws

class ExtraAndRows(unittest.TestCase):
    def test_extra_columns_and_csv_extra_fields_preserved(self):  # 1
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "Name,Mobile,Date,Total,Product,Qty,Invoice No,Notes\n"
                "Ali,0300-0000001,12/03/2026,12000,Widget,3,INV-1,paid,SECRET_EXTRA,more\n")
            audit = clean_file(src, Path(tmp)/"out"); clean = read_csv(Path(tmp)/"out/clean.csv")
            self.assertEqual(clean[0]["Product"], "Widget")
            self.assertEqual(clean[0]["Invoice No"], "INV-1")
            self.assertEqual(clean[0]["(extra field 1)"], "SECRET_EXTRA")
            self.assertEqual(clean[0]["(extra field 2)"], "more")
            self.assertEqual(audit["rows_with_extra_fields"], [2])

    def test_collision_headings_renamed(self):  # 1
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "Name,Mobile,Date,Total,source_row\nAli,0300-0000001,12/03/2026,12000,mine\n")
            clean_file(src, Path(tmp)/"out")
            self.assertEqual(read_csv(Path(tmp)/"out/clean.csv")[0]["extra: source_row"], "mine")

    def test_physical_lines_blanks_and_multiline(self):  # 2, 14
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "Name,Mobile,Date,Total,Notes\nAli,0300-0000001,12/03/2026,12000,\n\n\n"
                'Bee,0300-0000002,12/03/2026,9000,"two\nlines"\nCee,0300-0000003,12/03/2026,8000,\n')
            audit = clean_file(src, Path(tmp)/"out")
            self.assertEqual([r["source_row"] for r in read_csv(Path(tmp)/"out/clean.csv")], ["2","5","7"])
            self.assertEqual(audit["blank_rows_ignored"], 2)

    def test_overwrite_refused_and_force(self):  # 3
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"out"; out.mkdir()
            src = write(out, "Name,Mobile,Date,Total\nAli,0300-0000001,12/03/2026,12000\n", "clean.csv")
            with self.assertRaisesRegex(ValueError, "never|Refusing to overwrite the input"):
                clean_file(src, out, force=True)
            src2 = write(tmp, "Name,Mobile,Date,Total\nAli,0300-0000001,12/03/2026,12000\n")
            clean_file(src2, Path(tmp)/"o2")
            with self.assertRaisesRegex(ValueError, "--force"): clean_file(src2, Path(tmp)/"o2")
            self.assertEqual(clean_file(src2, Path(tmp)/"o2", force=True)["clean_rows"], 1)

class HeadingsAmountsDates(unittest.TestCase):
    def test_common_headings_and_preference(self):  # 4
        m = detect_columns(["Name","Mobile No","OrderDate","Price","Qty","Total","City","Location"])
        self.assertEqual((m["amount_pkr"], m["city"], m["phone"]), ("Total","City","Mobile No"))
        self.assertEqual(detect_columns(["Name","Mobile","Date","Grand Total"])["amount_pkr"], "Grand Total")
        self.assertEqual(detect_columns(["Name","Mobile","Date","Total Amount (Rs)"])["amount_pkr"], "Total Amount (Rs)")
        with self.assertRaisesRegex(ValueError, "Two columns"):
            detect_columns(["Name","Mobile","Phone","Date","Total"])

    def test_amount_validation(self):  # 7, 12
        for bad in ["5000 Cr","12,,000","1,2,3","12000,","Rs12,000PKR/-"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "invalid_amount"): clean_amount(bad)
        with self.assertRaisesRegex(ValueError, "negative_amount"): clean_amount("Rs -500")
        self.assertEqual(clean_amount("2 crore"), "20000000")
        self.assertEqual(clean_amount("1,25,000"), "125000")
        long = "123456789012345678901234567890.5"
        self.assertEqual(clean_amount(long), long)

    def test_dates_and_emails(self):  # 10, 11
        self.assertEqual(clean_date("12/03/2026 14:30"), "2026-03-12")
        self.assertEqual(clean_date("3 Sept 2026"), "2026-09-03")
        for bad in ["a@..com","a@b..com",".a@b.com","a.@b.com","a@-b.com"]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "invalid_email"): clean_email(bad)

class CsvVariants(unittest.TestCase):
    def test_title_semicolon_and_cp1252(self):  # 10
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "Example Traders\nName;Mobile;Date;Total\nAli;0300-0000001;12/03/2026;12000\n")
            audit = clean_file(src, Path(tmp)/"out")
            self.assertEqual((audit["delimiter"], audit["header_row"], audit["clean_rows"]), ("semicolon",2,1))
            p = Path(tmp)/"win.csv"
            p.write_bytes("Name,Mobile,Date,Total,Notes\nAli,0300-0000001,12/03/2026,12000,café\n".encode("cp1252"))
            audit = clean_file(p, Path(tmp)/"o2")
            self.assertEqual(audit["encoding"], "cp1252")
            self.assertEqual(read_csv(Path(tmp)/"o2/clean.csv")[0]["Notes"], "café")

    def test_formula_injection_and_phone_kept(self):  # 13
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "Name,Mobile,Date,Total,Notes\n=2+2,0300-0000001,12/03/2026,12000,@SUM(A1)\n")
            clean_file(src, Path(tmp)/"out"); row = read_csv(Path(tmp)/"out/clean.csv")[0]
            self.assertEqual(row["customer_name"], "'=2+2")
            self.assertEqual(row["Notes"], "'@SUM(A1)")
            self.assertEqual(row["phone"], "+923000000001")

    def test_count_terminology(self):  # 14
        with tempfile.TemporaryDirectory() as tmp:
            src = write(tmp, "Name,Mobile,Email,Date,Total\n,123,bad,99/99/2026,free\n")
            audit = clean_file(src, Path(tmp)/"out")
            self.assertEqual(audit["rejected_rows"], 1)
            self.assertGreater(sum(audit["rejection_reason_occurrences"].values()), 1)
            self.assertIn("field_change_counts_clean_rows", audit)
            md = (Path(tmp)/"out/audit.md").read_text()
            self.assertIn("occurrences", md); self.assertIn("clean rows only", md)
            self.assertIn(audit["unusual_amount_check"]["note"], md)

class DuplicatesUnusual(unittest.TestCase):
    def row(self, i, amount="1000", phone="+923000000001", d="2026-01-01"):
        return {"source_row":str(i),"customer_name":"Ali Raza","phone":phone,"email":"",
                "city":"Lahore","order_date":d,"amount_pkr":str(amount)}
    def test_100_orders_one_group(self):  # 8
        rows=[self.row(i+2,1000+i,d=f"2026-01-{(i%28)+1:02d}") for i in range(100)]
        got=find_duplicate_candidates(rows)
        self.assertEqual([(g["candidate_type"],g["row_count"]) for g in got],[("same_phone","100")])
    def test_zero_iqr_and_negative_fence_wording(self):  # 9
        flagged, summary = find_unusual_amounts([self.row(i+2,a) for i,a in enumerate([100]*7+[100000])])
        self.assertEqual([r["amount_pkr"] for r in flagged],["100000"])
        self.assertEqual(summary["status"],"evaluated_zero_iqr_fallback")

@unittest.skipIf(Workbook is None, "openpyxl not installed")
class ExcelFixes(unittest.TestCase):
    def save(self, tmp, wb):
        p=Path(tmp)/"in.xlsx"; wb.save(p); return p
    def test_unheaded_clean_data_preserved(self):  # 1
        with tempfile.TemporaryDirectory() as tmp:
            wb=Workbook(); wb.remove(wb.active); ws=sheet(wb,"Sales",rows=[SALE]); ws["H2"]="UNHEADED_CLEAN_DATA"
            clean_file(self.save(tmp,wb), Path(tmp)/"out")
            self.assertEqual(read_csv(Path(tmp)/"out/clean.csv")[0]["(blank column H)"],"UNHEADED_CLEAN_DATA")
    def test_hidden_and_bad_sheets(self):  # 5
        with tempfile.TemporaryDirectory() as tmp:
            wb=Workbook(); wb.remove(wb.active)
            sheet(wb,"Sales",rows=[SALE])
            old=sheet(wb,"OldHidden",rows=[SALE,SALE]); old.sheet_state="hidden"
            sheet(wb,"Broken",headers=["Name","Mobile","Phone","Date","Total"],rows=[])
            src=self.save(tmp,wb); audit=clean_file(src,Path(tmp)/"out")
            self.assertEqual(audit["sheet"],"Sales")
            self.assertEqual(audit["hidden_sheets_ignored"],["OldHidden"])
            self.assertTrue(audit["discovery_problems"])
            self.assertEqual(clean_file(src,Path(tmp)/"o2",sheet="OldHidden")["input_rows"],2)
    def test_footers_not_sales(self):  # 6, 14
        with tempfile.TemporaryDirectory() as tmp:
            wb=Workbook(); wb.remove(wb.active); ws=sheet(wb,"Sales",rows=[SALE])
            ws["A3"]="TOTAL"; ws["F3"]=12000; ws["A4"]="Thank you"; ws["A20"]="Prepared by accounts"
            audit=clean_file(self.save(tmp,wb),Path(tmp)/"out")
            self.assertEqual((audit["input_rows"],audit["clean_rows"],audit["rejected_rows"]),(1,1,0))
            self.assertEqual(audit["footer_rows_ignored"],3)
            self.assertEqual(audit["blank_rows_ignored"],0)

class Presentation(unittest.TestCase):
    def test_version_and_examples(self):
        with self.assertRaises(SystemExit) as cm: main(["--version"])
        self.assertEqual(cm.exception.code,0)
        with tempfile.TemporaryDirectory() as tmp:
            clean_file(ROOT/"data/messy_sales_sample.xlsx", tmp)
            for name in ["clean.csv","business_report.md"]:
                self.assertEqual((ROOT/"examples"/name).read_bytes(), (Path(tmp)/name).read_bytes(), name)

if __name__ == "__main__": unittest.main()
