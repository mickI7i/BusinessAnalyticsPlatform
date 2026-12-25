# Windows developer setup

These steps target a **fresh, isolated development database**. For an existing database, skip creation, initialization, demo loading and repeat bootstrap. Follow the upgrade notes below. Use PowerShell from the repository root after cloning.

## 1. Obtain the release branch

Install [Git for Windows](https://git-scm.com/downloads/win) and [Python for Windows](https://www.python.org/downloads/windows/) with the launcher and pip. Use 64-bit Python 3.14 (tested with 3.14.6). Open a new terminal.

The handover branch was committed locally. Ask the maintainer for a Git source containing it, such as a shared repository path or Git bundle. A clone from the default public branch may lack the release. Replace the placeholder with that source. Keep credentials out of URLs.

```powershell
git --version
py -3.14 --version
git clone --branch feature/financial-inventory-integrity "REPOSITORY_URL_OR_PATH" BusinessAnalyticsPlatform-integration
Set-Location BusinessAnalyticsPlatform-integration
git branch --show-current
git log -1 --oneline
```

Expect `feature/financial-inventory-integrity`. Compare HEAD with the handover commit supplied by the maintainer. The [acceptance report](RELEASE_TEST_REPORT.md) identifies the application revision before the documentation commit.

## 2. Create the Python environment

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

If PowerShell blocks activation, skip that line. The explicit interpreter paths work without activation. Run the install once per new environment. Resolve missing pinned packages using the approved package index and matching Python version before proceeding.

## 3. Install SQL Server and create an empty database

1. Install a local SQL Server Database Engine for development using the [Microsoft setup wizard](https://learn.microsoft.com/en-us/sql/database-engine/install-windows/install-sql-server-from-the-installation-wizard-setup). Select Database Engine Services. A default instance simplifies local setup. Record the instance name if you choose a named instance.
2. Choose Windows Authentication. Assign an authorized Windows account to administer the development instance. Ensure the SQL Server service is running. Install [SQL Server Management Studio](https://learn.microsoft.com/en-us/ssms/install/install) and connect using Windows Authentication.
3. Install Microsoft's [ODBC Driver 18 for SQL Server](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server). The Python package `pyodbc` needs this system driver. Verify that the following list contains `ODBC Driver 18 for SQL Server`.

```powershell
.\.venv\Scripts\python.exe -c "import pyodbc; print(pyodbc.drivers())"
```

4. In SSMS, confirm that you are connected to the intended development instance. Run this statement once in a new query. If the name exists, stop and choose another unused name for both the statement and `.env`.

```sql
CREATE DATABASE [BusinessAnalyticsPlatformDev];
```

5. Use a Windows identity with permission to connect and create tables, constraints and indexes in the intended schema for setup. Ensure the runtime identity can read and write application tables in that same schema. Keep migration permissions separate from normal runtime permissions on shared deployments. The Python process uses the Windows account running it. Application users sign in separately.

## 4. Configure and verify the target

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Replace the placeholders. This example assumes a default local instance with a trusted certificate and the new database above.

```dotenv
DB_SERVER=localhost
DB_NAME=BusinessAnalyticsPlatformDev
DB_DRIVER=ODBC Driver 18 for SQL Server
DB_TRUST_LOCAL_CERTIFICATE=no
```

- `DB_SERVER` is required. A named instance might use `localhost\SQLEXPRESS`. Set `DB_NAME` explicitly to avoid the application default of `BusinessAnalyticsPlatform`.
- The connection uses `Trusted_Connection=yes`. No SQL password, owner account or membership code belongs in this file.
- For a self-signed certificate on a private local default instance only, `DB_TRUST_LOCAL_CERTIFICATE=yes` enables the local exception when `DB_SERVER` equals `localhost` ignoring case. For a named instance or remote host, configure a trusted server certificate matching the connection name.
- Existing process variables override `.env`. Restart the terminal after an offline test or remove its temporary override. Restart Streamlit after configuration changes.

Confirm the effective server and database privately before running any writes. The second command connects and reads the selected database name and visible tables.

```powershell
.\.venv\Scripts\python.exe -c "from database.connection import DB_SERVER, DB_NAME; print(DB_SERVER, DB_NAME)"
.\.venv\Scripts\python.exe -c "from database.connection import engine; from sqlalchemy import inspect; c=engine.connect(); print(c.exec_driver_sql('SELECT DB_NAME()').scalar(), inspect(c).get_table_names()); c.close()"
```

Expect your chosen development database and an empty list. Stop if the target differs or contains unexpected tables.

## 5. Initialize a new database

Run these in order. Stop on any error.

```powershell
.\.venv\Scripts\python.exe -m database.init_db
.\.venv\Scripts\python.exe -c "from database.connection import engine; from database.migrate_precision import migrate; print(migrate(engine))"
.\.venv\Scripts\python.exe -m database.migrate_identity apply
.\.venv\Scripts\python.exe -c "from database.connection import engine; from sqlalchemy import inspect; print(len(inspect(engine).get_table_names()))"
```

1. Initialization creates 11 business tables and reserves business ID 1 as `My Business`.
2. The precision migration checks both nullable monetary columns and adds them if missing. Current fresh schemas already include both, so expect `[]`.
3. Identity migration creates four authentication tables. Success can be silent. Reapplying checks the expected tables and column names.
4. Expect 15 tables in the fresh default schema. A count alone cannot verify column types or constraints.

### Existing database upgrades

Pause writers, verify a restorable backup and confirm the target and schema. Review [financial precision](FINANCIAL_PRECISION.md) first, then [identity migration](ACCESS_CONTROL.md). Use only the approved migration steps for that installation. Verify historical totals and inventory before reopening access. Stop on partial schemas or unexpected column definitions. Never initialize over a populated deployment to repair schema drift.

## 6. Bootstrap the initial owner

In a private interactive terminal, verify the authorized owner and run the following once for the fresh default business.

```powershell
.\.venv\Scripts\python.exe -m database.identity_admin bootstrap --business 1
```

Enter an unused owner email, verify the displayed business name and ID, then type `1` to confirm. Enter the password twice at the hidden prompts (15–256 characters, not entirely whitespace). Keep it out of scripts and shell history. Bootstrap refuses a business that already has a membership. **Register business** creates a separate business and owner. It cannot claim the initialized business.

## 7. Start and check the application

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Open the local URL printed by Streamlit. Sign in with the bootstrapped account. Check the business and Owner role in the sidebar, open Dashboard and Settings, then sign out. Stop the server with Ctrl+C.

### Optional demo records

Only in an empty disposable business, sign in as Owner and open **Settings → Demo Dataset → Load Demo Dataset**. This writes sample purchases, sales, products and expenses over 12 calendar months including the open month. The UI checks the loaded flag. The loader checks for existing products, purchases, sales and expenses. Skip this step for any existing dataset. Never clear existing records to enable the button.

## 8. Run regressions

Use a separate PowerShell window in the project root. The process override below lets the suite import connection configuration without targeting the development server.

```powershell
$env:DB_SERVER = "offline-test"
.\.venv\Scripts\python.exe -m unittest discover -v
```

Expect 82 tests and `OK` at this revision. Close the test window. The [SQL Server acceptance checks](RELEASE_TEST_REPORT.md) were a separate run using synthetic data.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Branch unavailable | Confirm the supplied Git source includes the local feature branch. |
| Python module missing | Check the explicit interpreter path, successful pinned install and `pip check`. |
| Missing server or unexpected database | Check the project-root filename is `.env`, not `.env.txt`. Check process overrides and rerun the target checks. |
| Driver missing or ODBC IM002 | Verify the driver list and exact `DB_DRIVER` spelling. |
| Connection timeout or login denied | Check the service, instance name, Windows account, database access and default schema in SSMS. |
| Certificate chain error | Review the local-only exception in step 4 or install the appropriate trusted certificate. |
| Missing table or invalid column | Confirm the target and migration sequence. Stop on an incomplete schema and compare it with the migration guides. |
| Owner bootstrap refused | Verify the business ID and whether it already has a membership. Use the existing authorized account for an assigned business. |
| Sign-in temporarily unavailable | Check the account and active membership. Allow the 15-minute throttle window to expire before retrying. |
