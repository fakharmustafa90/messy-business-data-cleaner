# Business report

- Input file: `messy_sales_sample.xlsx` (xlsx, sheet `Sales 2026`, heading row 4)
- Input rows: 15 (clean 12, rejected 3)
- **Total sales from clean rows: Rs 1,332,250.5**
- Clean order dates: 2026-03-12 to 2026-06-14

Sales figures use clean rows only. Rejected rows, possible duplicates and unusual amounts are listed under data quality; nothing was deleted or merged automatically, so a double-entered order a human has not removed yet is still counted here.

## Sales by month

| Month | Orders | Sales |
|---|---:|---:|
| 2026-03 | 3 | Rs 35,500 |
| 2026-04 | 2 | Rs 22,300.5 |
| 2026-05 | 4 | Rs 1,238,750 |
| 2026-06 | 3 | Rs 35,700 |

## Sales by city

| City | Orders | Sales |
|---|---:|---:|
| Lahore | 3 | Rs 1,220,500 |
| Karachi | 2 | Rs 25,500 |
| Multan | 1 | Rs 16,000 |
| Rawalpindi | 1 | Rs 14,250 |
| (blank) | 1 | Rs 13,500 |
| Islamabad | 1 | Rs 12,500.5 |
| Chiniot | 1 | Rs 11,000 |
| Faisalabad | 1 | Rs 9,800 |
| Quetta | 1 | Rs 9,200 |

## Repeat customers (by phone number)

One canonical phone number with two or more clean orders. A phone can be shared and a person can change numbers, so this is repeat business by phone, not proof of identity.

| Phone | Names seen | Orders | Sales | First | Last |
|---|---|---:|---:|---|---|
| +923000000001 | Ali Raza | 2 | Rs 20,500 | 2026-03-12 | 2026-03-20 |

## Inactive repeat customers

A repeat customer (one canonical phone number with at least two clean orders) whose last clean order is at least the chosen number of days before the as-of date. By default the threshold is 90 days and the as-of date is the latest clean order date in the combined data, not today. This is repeat business by phone, not proof of identity: a phone can be shared and a person can change numbers.

- Threshold: at least 90 days before as-of date 2026-06-14 (latest_clean_order_date)
- Inactive repeat customers: 0 (see `inactive_customers.csv`; sorted most inactive first, then highest total spent)

## Data quality problems

- Rejected rows: 3 (see `rejected.csv` for each row as read and its reasons; native Excel dates/numbers appear as ISO/plain text)
  - Reason occurrences (one row can have several reasons):
    - `invalid_date`: 1
    - `invalid_email`: 1
    - `invalid_phone`: 1
- Blank rows ignored: 1
- Footer/note rows below the table (preserved in the audit): 0
- Possible duplicate groups for human review: 1 (see `duplicates.csv`)
- Unusual amounts flagged for human review: 1 (see `unusual_amounts.csv`). Median sale Rs 12,250.25; 1.5*IQR fences Rs 4,156.25 to Rs 20,606.25. Fences are a statistics rule, not an ordinary price range. Unusual means different from the other sales in this file, not wrong and not fraud.
  - Bounds are 1.5*IQR fences, not an ordinary price range; a lower fence below zero simply means no non-negative sale can cross it.

## Reconciliation

- clean plus rejected equals input: True
- month totals equal total sales: True
- city totals equal total sales: True
- month orders equal clean rows: True
- city orders equal clean rows: True
