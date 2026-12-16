# Messy Business Data Cleaner

A working Python command-line tool that turns a messy Pakistani small-business
customer/sales CSV into clean, usable data — with every bad row and possible
duplicate reported instead of silently deleted.

Version 1 is deliberately narrow: **customer/sales CSV files only**. It uses
only the Python standard library, so it runs anywhere Python 3.10+ runs.

## The problem

Small businesses keep customer and sales data in spreadsheets, but the same
customer appears several times, phone numbers and dates use different
formats, amounts are written as text, and some rows are simply wrong. That
file cannot safely be used for reports, marketing, a CRM, or machine learning.

## Before and after

From the synthetic demo file in `data/messy_sales_sample.csv` (fake people and
fake numbers only):

```text
 ali raza ,0300-0000001,ALI.RAZA@Example.COM,LHR,12/03/2026,"Rs 12,000/-",synthetic demo row
```

becomes, in `clean.csv`:

```text
2,Ali Raza,+923000000001,ali.raza@example.com,Lahore,2026-03-12,12000
```

The leading `2` is the source line number, so any cleaned or rejected row can
be found in the original file.

## Run it

```bash
python3 -m messy_data_cleaner data/messy_sales_sample.csv --outdir output
```

Actual demo result:

```text
Input rows: 18
Clean rows: 10  -> output/clean.csv
Rejected rows: 8  -> output/rejected.csv
Duplicate candidate pairs: 3  -> output/duplicates.csv
Audit: output/audit.md and output/audit.json
```

Or install it as a command:

```bash
pip install .
messy-data-cleaner your_file.csv --outdir output
```

## Outputs

| File | Contents |
|---|---|
| `clean.csv` | Standardized rows, ready for analysis, a dashboard, CRM import, or ML |
| `rejected.csv` | Original bad rows with exact reasons such as `invalid_phone` or `missing_amount` |
| `duplicates.csv` | Possible duplicate pairs for human review, with match reasons |
| `audit.md` / `audit.json` | Column mapping, counts, rejection reasons, and fields changed |

Every input row is accounted for in exactly one of `clean.csv` or
`rejected.csv`. Duplicates are never deleted automatically: in sales data,
the same phone number is often a genuine repeat customer.

## What it cleans

- **Columns:** documented heading aliases, for example `Mobile`, `Phone`, or
  `Contact Number` for phone; `Total`, `Amount`, or `Price` for amount. Name,
  phone, date, and amount are required; email and city are optional. A missing
  required column is a clear error naming what was accepted.
- **Pakistani mobiles:** `0300-0000001`, `+92 300 0000001`, `923000000001`,
  `00923000000001`, and the bare ten-digit form all become `+923000000001`.
  Landlines and short numbers are rejected, not guessed at. This is a
  structural check only; it does not verify an operator issued the number.
- **Dates:** numeric dates are always **day-first**, the Pakistani convention:
  `12/03/2026` is 2026-03-12. ISO and named-month dates are accepted as
  written. `04/13/2026` is rejected rather than silently flipped to US order,
  so do not feed this tool a file known to use month-first dates.
  Four-digit years only.
- **PKR amounts:** `Rs 12,000/-`, `PKR 8500`, South Asian grouping
  `1,25,000`, decimals, `75 thousand`, `1.5 lakh`, and `2 crore`. Negative
  and unparseable amounts are rejected; zero is allowed.
- **Names, emails, cities:** whitespace and case are standardized, malformed
  emails are rejected, and a small documented alias table maps `LHR` to
  Lahore, `KHI` to Karachi, and similar. Unknown cities are preserved.
- **Duplicate candidates:** same canonical phone, same email, very similar
  name in the same city, and same phone + date + amount (possible
  double-entered order).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

13 tests cover phone forms, the day-first date policy, PKR amounts including
lakh/crore, city and email rules, column aliases, missing required columns,
duplicate reasons, and full row accounting on the demo file.

## Design decisions

- **No silent data loss.** Bad data is quarantined with reasons; duplicate
  candidates are reported, never merged automatically.
- **Explicit policies over guessing.** The day-first date policy is stated in
  the CLI help, this README, and every audit report.
- **Standard library only.** No pandas or scikit-learn is needed to clean a CSV
  correctly, and fewer dependencies means the tool actually runs.
- **Rules first, ML later.** Version 1 contains no machine learning and does
  not claim to. Deterministic cleaning is the right tool for phone numbers
  and dates.

## Limitations

- CSV only, one customer/sales schema; no Excel, PDF, or arbitrary tables.
- Pakistani mobile numbers only; landlines are rejected.
- One row is rejected if any required field, or a present email, is invalid.
- The city alias table is small, and fuzzy duplicate detection compares all
  pairs of clean rows, so very large files will be slow.
- Title-casing names is a display convention, not a claim about how a person
  spells their own name.
- The demo data is synthetic. Real files will contain mess this version has
  not seen; the audit and rejected files exist so that mess is visible.

## Phase 2 roadmap

Machine learning where it genuinely helps, with evaluation:

1. A duplicate-matching model trained and tested on labelled record pairs,
   compared against the version-1 rules instead of replacing them blindly.
2. Unusual-amount detection that flags orders for review, measured by how
   many flags a human confirms.
3. Excel input and blocking so duplicate detection scales beyond all-pairs.
