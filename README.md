# BusinessAnalyticsPlatform

BusinessAnalyticsPlatform connects day-to-day sales, purchasing and stock control with financial reporting and demand planning. Teams can manage several businesses from one Streamlit installation. Each signed-in user works in one business at a time.

## What users can do

| Pages | Workflow |
|---|---|
| Products, Purchases, Inventory | Maintain a catalog, receive stock, adjust quantities, set alerts and value stock using FIFO, LIFO or Weighted Average. |
| Sales, History | Post invoices with per-line VAT, inspect transaction details and export filtered history. |
| Dashboard, Financial Reports | Filter metrics, configure charts, record expenses and review revenue, cost of goods sold and operating results. |
| Advanced Analytics | Compare recorded months, inspect product demand and explore forecast scenarios. |
| Data Import, Settings | Validate CSV or Excel files, export records and manage business preferences and memberships. |

Owners administer the business. Managers handle operations. Viewers can read reports and export matching history. See the [access matrix](ACCESS_CONTROL.md) for exact permissions.

## Windows development setup

Use Git, PowerShell, 64-bit Python 3.14 with pip and venv (tested on 3.14.6), SQL Server with Windows Authentication, Microsoft ODBC Driver 18 for SQL Server and a SQL administration client. The app uses Streamlit, SQLAlchemy, pyodbc, python-dotenv, pandas, NumPy, Plotly and openpyxl. [requirements.txt](requirements.txt) pins the Python packages.

**Start with [SETUP.md](SETUP.md)** for cloning, SQL Server installation and an empty development database. From the repository root, create the environment once and copy the template only if you have no local configuration.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Fill in the server and database in `.env`. For a new database, follow [initialization and owner setup](SETUP.md#5-initialize-a-new-database) before launching. Startup does not create tables. For an existing installation, review [precision upgrades](FINANCIAL_PRECISION.md) and [identity setup](ACCESS_CONTROL.md) before starting. Preserve the existing owner and history.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Run the offline suite from a separate PowerShell window. Close that window afterwards to discard the temporary server override.

```powershell
$env:DB_SERVER = "offline-test"
.\.venv\Scripts\python.exe -m unittest discover -v
```

## Repository map

| Path | Responsibility |
|---|---|
| `app.py`, `.streamlit/config.toml` | Streamlit entry point, authenticated routing and theme |
| `config/settings.py` | Currency and dashboard defaults |
| `database/` | SQL connection, business and identity models, access policy, migrations and owner CLI |
| `modules/` | Pages, UI helpers, stock posting, reporting, forecasting, imports and exports |
| `tests/` | Python unittest suites, isolated fixtures and Streamlit AppTest checks |
| `.env.example` | Placeholder configuration for a local `.env` |

## Release handover

The [release test report](RELEASE_TEST_REPORT.md) records 13 passing acceptance scenarios and 82 passing regressions. It recommends controlled release. Read [architecture and limitations](ARCHITECTURE.md) before changing authorization, costing or forecasting. In particular, reconcile historical sales batches before retrying an import.

Use the [financial checks](FINANCIAL_AUDIT.md) when validating reports or migrating data. [Legacy demo reconciliation](INVENTORY_RECONCILIATION.md) applies only to qualifying original demo histories. Keep credentials, membership codes, data files, screenshots and backups outside Git.
