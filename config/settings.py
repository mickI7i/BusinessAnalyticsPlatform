"""Central application configuration.

Keep passwords and database credentials in .env, never here.
"""

BASE_CURRENCY = "EUR"
BASE_CURRENCY_SYMBOL = "€"

DASHBOARD_CHARTS = [
    "Revenue trend",
    "Monthly financial performance",
    "Revenue by category",
    "Top products",
    "Product profitability",
    "Expenses by category",
    "VAT collected",
    "Inventory value by category",
    "Stock levels",
    "Sales by weekday",
]

DASHBOARD_LAYOUTS = [
    "Horizontal carousel",
    "Two columns",
    "One column",
    "Compact",
]

DASHBOARD_CHART_COUNTS = [2, 4, 6, "All"]

DEFAULT_DASHBOARD_LAYOUT = "Horizontal carousel"
DEFAULT_DASHBOARD_CHART_COUNT = 4