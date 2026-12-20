# Financial verification

Run `python -m unittest discover -v` from the project root with the application dependencies installed. The regression tests use synthetic data and in-memory SQLite. Keep any SQL Server deployment tests in a separate, disposable database.

## Reporting checks

- Compare the same business and date range. Sum net revenue, stored invoice tax, gross sales and expenses independently. Use all dates for the Financial Reports overview.
- Sum consumed line cost where available. For older lines multiply the recorded unit cost by quantity. A stored zero is a valid cost.
- Compare revenue less cost of goods sold with gross profit. Subtract expenses for the operating result. Check monthly Dashboard and Advanced Analytics totals as well as all-time results.
- Check half-cent averages and mixed-rate invoices against the [rounding policy](FINANCIAL_PRECISION.md). Keep posted historical VAT intact.
- Compare physical units with movements and remaining layer quantities per product. Compare valuation against the carrying values of those layers. The Dashboard catalog estimate uses current product costs.
- Exercise FIFO, LIFO and Weighted Average through partial and complete depletion. Check the dashboard cache after a commit, a rollback and a repeated read.

## Upgrade checks

On an isolated copy, compare schema, row counts, foreign keys, original field values and financial totals before and after the [precision migration](FINANCIAL_PRECISION.md). Verify that historical rows retain NULL in the new fields and that repeating the migration returns an empty list. Test new inventory-backed sales separately. Keep backups, exports and deployment reports outside version control.
