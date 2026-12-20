# Financial precision and upgrade notes

## Deployment

Existing databases need an explicit migration before starting the updated application or running ORM-based tools against them. New databases created from the current models include both columns.

| Table | Nullable column | Meaning of NULL |
|---|---|---|
| SaleItems | line_cost NUMERIC(22,2) | No consumed total was captured. Use recorded unit cost times quantity. |
| InventoryCostLayers | remaining_value NUMERIC(22,2) | Value equals remaining quantity times original unit cost. |

After approval, pause writers, verify a restorable backup and confirm the target database. From the project root, use the following command only for the approved upgrade.

```powershell
.\.venv\Scripts\python.exe -c "from database.connection import engine; from database.migrate_precision import migrate; print(migrate(engine))"
```

The migration inspects both tables and adds missing columns in one transaction. Existing columns with incompatible types or nullability stop the migration. There are no defaults, updates or historical backfills. A second run should return an empty list. Check row counts, historical totals and inventory valuation before reopening writes. Restart app processes to clear old cached results.

Old inserts that omit the columns still work. Avoid mixing versions once new sales start. Older readers ignore authoritative totals and older writers cannot maintain carried values. For a code rollback before new writes, leave the nullable columns in place. After new writes, preserve the columns and stop writers for review before downgrading.

## Application policy

Monetary calculations use Decimal. Round monetary amounts to cents with ROUND_HALF_UP. Divide total net sales by transaction count before rounding the average. Display an empty average as zero. Chart rendering, percentages and statistical forecasts can use floating point after historical monetary aggregation.

### Sales VAT

Interactive sales, generated sales and grouped sales imports calculate VAT separately for each net line. Multiply the cent unit price by quantity, then multiply that subtotal by the percentage and divide by 100. Round VAT once per line. Add rounded VAT to the net line amount. Sum net lines and rounded taxes for the invoice. Their sum equals the sum of gross lines. Interactive rates remain 0%, 8% and 18%. Imports retain their existing allowed rate range.

For 5.00 at 0%, 1.05 at 8% and 1.02 at 18%, VAT is 0.00 + 0.08 + 0.18 = 0.26 and gross is 7.33. At 18% on 0.25, tax of 0.045 rounds to 0.05. This is an internal application decision. It provides no certification of Kosovo tax compliance. Reports retain posted historical invoice amounts.

### Cost of goods sold

Interactive and generated sales store the consumed monetary total alongside the rounded unit cost. Dashboard metrics and charts, Financial Reports, Advanced Analytics and Sales history use SaleItem.cogs. A stored zero is authoritative. Two units at 10 and one at 11 yield 31.00 even though the displayed unit cost is 10.33.

Historical rows and imported sales without inventory consumption use their recorded unit cost times quantity. The sales import records history without consuming stock. Its unit cost field cannot establish an exact historical consumption total. No historical VAT or cost adjustment is implied.

### Weighted Average

Start each sale with the product's current valuation rounded to cents. Charge the rounded fraction of opening value sold. Closing value equals opening value less that charge. Rounding after every sale can change the timing of individual cents compared with a single larger sale. Full depletion releases the entire remaining balance.

Allocate sold units by rounding cumulative proportional quantities to four places in receipt order and taking differences between boundaries. Allocate closing cents the same way across surviving receipts by their prior value shares. A receipt rounded down to zero units carries zero value. If all surviving shares are zero, use their remaining quantities as weights. Check both final boundaries before flushing.

Original receipt prices remain intact. After weighted allocation, use remaining_value for valuation because multiplying rounded quantities by receipt prices can differ by cents or more at extreme spreads. FIFO and LIFO still consume in receipt order or reverse receipt order. For a previously weighted receipt they release its carried value proportionally, including its final cents on depletion. Untouched receipts retain their original costing rules. Raw quantities have four decimal places and carried values have two. The dashboard catalog-cost estimate remains separate from inventory valuation.

## Verification

See the [financial checks](FINANCIAL_AUDIT.md) for regression and migration testing.
