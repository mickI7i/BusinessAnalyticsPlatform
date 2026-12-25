# Release acceptance report

**Recommendation — Accept for controlled release.** All 13 scenarios passed on revision `0877fd324bd5ce0ee8a7a4e4018ef996d2e1c750` on `feature/financial-inventory-integrity`. No release-blocking defect was reproduced. Operators should reconcile historical sales batches before retrying an upload.

## Environment and boundaries

The integration workspace's dedicated virtual environment used the installed SQL Server and Windows authentication. A unique database name overrode the application default for the test processes. All workflow records, accounts and credentials were synthetic. The test database was dropped and its absence verified after testing. No existing business database, owner credentials or demo records were changed.

Streamlit AppTest exercised the actual product, purchase and sale forms and report pages. The remaining checks used application services and fresh SQL sessions, except for the two real Chrome downloads and the separate offline regression run. Amounts below are in euros.

## Acceptance results

| ID | Preconditions | Expected result | Actual result | Status |
|---|---|---|---|---|
| AT-01 | Empty SQL Server database with DDL permission | Documented initialization creates the default business. Current migrations can run safely. | Ran `database.init_db`. Precision migration returned an empty list. Identity migration succeeded twice. Found 15 tables and business 1. | Pass |
| AT-02 | Default business without an owner | Bootstrap assigns the first Owner. Logout invalidates access. | Ran the CLI entry point with simulated prompts, signed in as Owner of business 1, logged out and verified session rejection. | Pass |
| AT-03 | Registered synthetic businesses and accounts | Owner can grant roles. Manager can operate. Viewer can read history only within the selected business. | Owner granted Manager and Viewer. Manager posted transactions. Viewer read the 212.40 invoice. Viewer write and full export were denied. Both roles were denied membership administration. | Pass |
| AT-04 | Separate business with its own product and no sales | Reads, writes and cached reports respect business selection. | Foreign product absent, cross-business insert and unauthorized switch denied. Switching replaced the session. Repeated Viewer revenue was 180.00, then 0.00 in the other business. Requests for the inactive business were denied. | Pass |
| AT-05 | Manager with empty catalog | Product persists at zero stock. Two receipts of five at 10 and 20 add ten units. | Reopened product with correct SKU and selling price 30.00. Purchases totaled 50.00 and 100.00. Two layers each held five at the expected costs. | Pass |
| AT-06 | Ten units in two layers, FIFO | Sell six at 30 plus 18% VAT. Expect 180 net, 32.40 VAT, 212.40 total, 70 COGS and four left. | Invoice and line cost matched. History returned one sale, two purchases and stock changes of +5, +5 and −6. | Pass |
| AT-07 | Separate products each holding five at 10 and five at 20 | Issue six. FIFO, LIFO and Weighted Average should consume 70, 110 and 90. | Costs matched. Remaining values were 80, 40 and 60 respectively, preserving 150 per product. | Pass |
| AT-08 | Four left after each issue | Set stock to three and reject removal of four. Reject a sale of five against four. | All three adjustments persisted. Excess issues left quantities and movement counts unchanged. Rejected sale left one invoice, four units and three movements. | Pass |
| AT-09 | Single posted sale and 13 expense, before imports | Dashboard, Financial Reports and Advanced Analytics agree for the same period. | All displayed revenue 180, COGS 70, gross profit 110, expenses 13 and operating result 97. Dashboard and Finance both displayed VAT 32.40. | Pass |
| AT-10 | CSV and XLSX files for products, expenses and historical sales | Accept valid files. Flag negative costs, negative expenses, foreign SKUs, repeated rows and existing products or expenses. | All six valid batches saved. Both formats flagged the invalid and duplicate cases. Historical sales left opening stock at eight each. See L1 for repeat uploads. | Pass |
| AT-11 | Validated two-product workbook. A second session claims the second SKU before save. | Database uniqueness failure rolls back the whole batch. | First product absent after failure. Layer and movement counts unchanged. Only the independently committed product remained from the conflict. | Pass |
| AT-12 | Posted and imported records plus separate browser fixture | Export totals reconcile. Chrome saves readable CSV and XLSX files. | Three sales totaled 212.40, 28.32 and 28.32 individually, combined COGS 90. Expenses totaled 63. Movement sum matched stock. Both downloaded product files reopened with the expected single SKU, name, seven units and 18.50 price. | Pass |
| AT-13 | Dedicated interpreter with offline test configuration | Complete existing suite passes. | `.venv\Scripts\python.exe -m unittest discover -v` ran 82 tests in 31.660 seconds with zero failures or errors. | Pass |

## Defects, severity and limitations

- **Confirmed defects** — None newly identified. No application changes or new defect regressions were needed.
- **L1 · Moderate operational risk, non-blocking** — Revalidating a saved historical sales batch produced no duplicate warning in either format. The import screen documents that external invoice references are not retained. A repeated upload can double-count sales. Keep a batch register and compare invoice counts and totals before retrying. The repeat was validated without posting it again.
- **Coverage** — Fresh initialization used an installed SQL Server and existing dependencies. Legacy upgrades, a clean-machine installation, sustained concurrent load and production security were outside this run. The bootstrap prompts were simulated. Import tests used the file readers, validation and persistence services. Browser verification covered product downloads in headless Chrome only. No full visual audit was repeated.
