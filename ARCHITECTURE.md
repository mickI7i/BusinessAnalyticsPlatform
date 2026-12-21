# Application architecture

## Request and transaction flow

1. Streamlit reruns `app.py` on interaction. Without a session token it shows the account entry page. Otherwise `access.authenticated` resumes the session, installs a request-local principal and clears that context on exit.
2. The app loads the active business preferences. `modules/ui.py` builds role-aware navigation and `app.py` dispatches to the page. Each page also checks its required permission.
3. Business pages open `SessionLocal` from `database/connection.py`. This creates a scoped SQLAlchemy `TenantSession` backed by SQL Server via pyodbc and Windows Authentication. The process identity connects to SQL Server. Application credentials identify the person using Streamlit.
4. The caller owns the transaction. For example, a sale checks aggregate cart demand by product, flushes the invoice to obtain its ID, posts stock changes and saves the lines. A failed posting rolls back the transaction. After a successful business commit the process publishes a new data revision.

## Data model

[Business models](database/models.py) and [identity models](database/identity.py) use separate SQLAlchemy metadata. The business schema must exist before the identity migration.

| Tables | Relationship and invariant |
|---|---|
| `Businesses`, `BusinessSettings`, `InventorySettings` | A business can have one settings row of each kind. Business settings store preferences and demo state. Inventory settings select the costing method. |
| `Products`, `Expenses` | Both belong to a business. SKU is unique within a business. Expenses are independent of purchase receipts. |
| `Sales` → `SaleItems`, `Purchases` → `PurchaseItems` | Each header belongs to a business. Each line belongs to its header and references a product of the same business. |
| `StockMovements`, `InventoryCostLayers` | Each references a business and product. Movements record changes and resulting quantities. Layers track receipt quantities, unit costs and remaining balances. Purchase source references are checked against the business. |
| `AuthAccounts` → `AuthMemberships` ← `Businesses` | An account may join many businesses. One membership per account and business holds the role and active flag. |
| `AuthMemberships` → `AuthSessions` | Each session digest resolves to a membership with idle and absolute deadlines on the session. |
| `AuthThrottle` | Independent counters keyed by a digest of the normalized email track verification attempts. |

## Identity and business boundaries

[Authentication](database/auth.py) uses salted scrypt hashes and constant-time comparison. Verification reserves an attempt before hashing. Five attempts are available per email per 15-minute window. Successful login clears the counter. Streamlit keeps the raw token in server-side session state. SQL Server stores its digest. Resume checks account, membership and expiry, renewing the 30-minute idle deadline within an eight-hour lifetime. Sign-out revokes the session. Switching businesses replaces the token, preserves the absolute deadline and clears workflow state.

- **Viewer** can read Dashboard, History, Financial Reports and Advanced Analytics, including matching history CSV exports.
- **Manager** adds product, purchase, sale, expense, inventory, import and full dataset export operations.
- **Owner** adds business administration, settings, membership changes and demo loading.

[Access hooks](database/access.py) enforce business filters on ORM reads and validate ownership on writes. Line queries check both the parent document and product. Transaction, flush and commit checks revalidate authorization. Identity operations and maintenance use a separate privileged factory. Keep direct connections, raw SQL and `MaintenanceSession` out of business pages. The database login can act beyond the application filters. See [access controls](ACCESS_CONTROL.md) for revocation, account administration and deployment assumptions.

## Financial and inventory calculations

Compare the **same business and period**. Financial Reports covers all recorded sales and expenses. Dashboard can filter dates. Advanced Analytics aggregates selected calendar months in [analytics.py](modules/analytics.py).

| Measure | Calculation |
|---|---|
| Net revenue | Sum of posted invoice subtotals excluding VAT |
| VAT and invoice total | Round each net line × VAT rate ÷ 100 to cents, then sum line taxes and add to net subtotal |
| Cost of goods sold (COGS) | Sum `SaleItem.cogs`. Use stored `line_cost` including zero. When absent, multiply recorded unit cost by quantity. |
| Gross profit | Net revenue less COGS |
| Operating result | Gross profit less recorded expenses |

Use Decimal and half-up monetary rounding. A rounded historical unit cost may lose cents compared with the original consumption total. Preserve posted history. See [financial precision](FINANCIAL_PRECISION.md) for examples and upgrade rules.

[Stock posting](modules/inventory_costing.py) checks current stock under a SQL Server update lock. Receipts add layers. Issues reject insufficient stock. Adjustments record movement deltas. Compare stock with remaining units and movement history when investigating discrepancies.

- **FIFO and LIFO** consume oldest or newest available receipts in receipt-time and ID order. A previously weighted layer releases its carried value proportionally, including residual cents at depletion.
- **Weighted Average** charges the rounded fraction of opening value sold. It distributes remaining quantities and cents across layers, preserving the closing value and original receipt prices.
- **Dashboard stock estimate** multiplies current active quantities by listed product costs. **Inventory valuation** sums remaining layer values, using remaining quantity × original unit cost when carried value is absent. Missing opening units are estimated at listed cost in previews. Posting can create an estimated opening layer. Excess layer quantities require reconciliation.

## Caching and transfers

`access.tenant_cache` checks live membership before each lookup, including hits. Dashboard keys include session identity, business, dates and process data revision. The cache lasts up to 60 seconds with 32 entries. Business writes invalidate subsequent reads through the revision after commit. Rollbacks discard pending changes. Other processes and external SQL writes do not publish that revision. Analytics report and catalog caches have a 60-second lifetime and 16 entries each. Forecast caching uses history and step count along with session and business.

[Data transfer](modules/data_import.py) maps CSV or XLSX columns and validates rows. Mixed batches require explicit selection to skip rejected rows. Saving the selected batch is transactional. Product opening stock creates movements. Imported sales record history without reducing current stock. [Downloads](modules/downloads.py) revalidate access before sending data through the Streamlit connection.

## Statistical forecasts

[Forecasting](modules/forecasting.py) and [Advanced Analytics](modules/future_analytics.py) use the following process.

1. Take the uninterrupted run of recorded closed months ending last month. A sale or expense marks a month recorded. Drop history through the last gap. Require at least three closed months.
2. Forecast revenue, units, COGS and expenses independently. With three to six months use the last three months' mean. With more history compare last value, three-month mean, nonnegative linear trend and a repeating 12-month seasonal path when eligible. Minimize mean absolute error at lead two over up to six equal historical validation targets. Seasonal selection needs 19 months for the full comparison.
3. Bridge the open month and show 1, 3, 6 or 12 months starting next month. Recompute profit from the projected components. Scenario adjustments compound from the first displayed month. Growth scales revenue and COGS together, inflation scales expenses and units stay fixed.
4. Expanding-window backtests compare estimates with the last-month baseline by lead using mean absolute error and weighted absolute percentage error. For unadjusted projections with at least 12 errors at a lead, ranges use the 90th percentile of absolute errors. Overlapping trials provide no guaranteed coverage.
5. Product demand starts at the first observed sale and requires three months of history. Potential shortages compare stock with remaining expected demand this month plus the displayed horizon.

## Known limitations and handover priorities

- **Historical imports.** External invoice references are not persisted. A prior file can pass validation again. Keep a batch register and check invoice counts and totals before retrying.
- **Historical costs.** Unit-cost fallbacks and estimated opening layers cannot reconstruct missing original purchase or consumption records.
- **Forecast uncertainty.** Short histories, gaps and sparse activity weaken estimates. Check coverage, error counts and the baseline before acting on projected demand.
- **Localization.** Some Albanian views retain English headings, explanations or messages.
- **Deployment.** The [acceptance run](RELEASE_TEST_REPORT.md) covered controlled workflows. Production security and sustained concurrent load remain unverified. Plan HTTPS, WebSocket protection, restricted SQL identities, backups, external rate controls and concurrent posting tests. Validate cache freshness across workers before scaling out.
