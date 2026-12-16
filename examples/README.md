# Synthetic example outputs

`clean.csv` and `business_report.md` here were generated from the
synthetic workbook `data/messy_sales_sample.xlsx` (fake people, phone
numbers and emails only), so a visitor can see the output without running
anything. A test checks they still match a fresh run exactly.

Regenerate them from the repository root:

```bash
python -m messy_data_cleaner data/messy_sales_sample.xlsx --outdir /tmp/demo-xlsx
cp /tmp/demo-xlsx/clean.csv /tmp/demo-xlsx/business_report.md examples/
```

Never put real customer data in this folder, or anywhere in a repository.
