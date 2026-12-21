
# BusinessAnalyticsPlatform

A configurable business management and analytics platform developed
using Python, Streamlit and Microsoft SQL Server.

**Existing databases require an approved [financial precision migration](FINANCIAL_PRECISION.md) before running this version.** Startup never creates tables. Review the [identity migration and owner assignment](ACCESS_CONTROL.md) before deployment.

## Project Overview

BusinessAnalyticsPlatform helps businesses manage and analyse their
commercial and financial activities through a centralised application.

It is designed to support different business types, including retail,
wholesale, telecommunications and digital subscription services.

## Main Features

- Product management
- Sales and transaction recording
- VAT calculations
- Inventory and stock movement tracking
- Financial reports
- Future sales and profit forecasting
- CSV and Excel data import and export
- Business registration, membership roles and isolated reporting

## Technology Stack

- Python
- Streamlit
- Microsoft SQL Server
- SQLAlchemy
- PyODBC
- Pandas
- NumPy
- Plotly
- OpenPyXL

## Project Structure

```text
BusinessAnalyticsPlatform/
│
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
│
├── database/
│   ├── connection.py
│   ├── models.py
│   └── init_db.py
│
├── modules/
│   ├── dashboard.py
│   ├── sales.py
│   ├── products.py
│   ├── inventory.py
│   ├── finance.py
│   └── future_analytics.py
│
├── analytics/
├── imports/
└── assets/
```

## Installation

1. Clone the repository.
2. Create a Python virtual environment.
3. Install dependencies:

```bash
pip install -r requirements.txt
```

4. Install Microsoft SQL Server and the appropriate ODBC Driver.
5. Create a database named `BusinessAnalyticsPlatform`.
6. Create a local `.env` file containing your database connection settings.
7. Initialise the database:

```bash
python -m database.init_db
```

8. Follow the approved [identity setup procedure](ACCESS_CONTROL.md) for accounts and memberships.
9. Start the application.

```bash
streamlit run app.py
```

## Database Configuration

The `.env` file is local and must never be committed.

Example:

```dotenv
DB_SERVER=YOUR_SQL_SERVER_INSTANCE
DB_NAME=BusinessAnalyticsPlatform
DB_DRIVER=ODBC Driver 18 for SQL Server
```

Each developer should configure their own local SQL Server connection.

## Verification

Run `python -m unittest discover -v` from the repository root in the project environment.
See the [financial checks](FINANCIAL_AUDIT.md) and the
[legacy demo reconciliation guide](INVENTORY_RECONCILIATION.md).
The reconciliation procedure applies only to a verified original demo history.

## Team Collaboration

The project uses GitHub for version control and team collaboration.

Contributors should work on separate feature branches and submit
pull requests before changes are merged into the main branch.

## Academic Project

Developed as a university project.
