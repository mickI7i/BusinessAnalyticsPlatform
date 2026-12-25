"""Read-only reporting. Keep ledger amounts as Decimal through aggregation."""

from database import access
from collections import defaultdict
from decimal import Decimal

import pandas as pd
from sqlalchemy.orm import selectinload

from database.models import Expense, Product, Purchase, PurchaseItem, Sale, StockMovement

AMOUNTS = ["Revenue", "COGS", "Expenses", "Gross Profit", "Operating Result"]
TOTALS = AMOUNTS + ["Transactions", "Units"]


def month(value):
    return pd.Timestamp(value.year, value.month, 1)


def _empty_month():
    return {"Revenue": Decimal(0), "COGS": Decimal(0), "Expenses": Decimal(0),
            "Transactions": 0, "Units": 0, "Recorded": False}


def load_report(db, business_id):
    business_id = access.require("read", business_id)
    monthly = defaultdict(_empty_month)
    lines, costs = [], []
    sales = db.query(Sale).filter_by(business_id=business_id).options(selectinload(Sale.items))
    for sale in sales:
        stamp = month(sale.sale_date)
        row = monthly[stamp]
        row["Recorded"] = True
        row["Revenue"] += sale.subtotal
        row["Transactions"] += 1
        for item in sale.items:
            row["Units"] += item.quantity
            row["COGS"] += item.cogs
            lines.append((stamp, item.product_id, item.quantity, item.subtotal, item.cogs))
    for expense in db.query(Expense).filter_by(business_id=business_id):
        stamp = month(expense.expense_date)
        monthly[stamp]["Recorded"] = True
        monthly[stamp]["Expenses"] += expense.amount
        costs.append((stamp, expense.category, expense.amount))

    rows = []
    if monthly:
        for stamp in pd.date_range(min(monthly), max(monthly), freq="MS"):
            row = monthly[stamp]
            row["Gross Profit"] = row["Revenue"] - row["COGS"]
            row["Operating Result"] = row["Gross Profit"] - row["Expenses"]
            rows.append({"Month": stamp, **row})
    return (pd.DataFrame(rows),
            pd.DataFrame(lines, columns=["Month", "ID", "Units", "Revenue", "COGS"]),
            pd.DataFrame(costs, columns=["Month", "Category", "Expenses"]))


def load_monthly_data(db, business_id=None):
    return load_report(db, business_id)[0]


def catalog(db, business_id):
    business_id = access.require("read", business_id)
    products = db.query(Product).filter_by(business_id=business_id)
    return pd.DataFrame([
        (p.id, p.sku, p.name, p.category or "Other", p.stock_quantity, p.is_active)
        for p in products
    ], columns=["ID", "SKU", "Product", "Category", "Stock", "Active"])


def stock_changes(db, business_id):
    business_id = access.require("read", business_id)
    # Demo movement timestamps reflect insertion. Use invoice dates for purchases/sales.
    receipts = db.query(Purchase.purchase_date, PurchaseItem.product_id, PurchaseItem.quantity
                        ).join(PurchaseItem).filter(Purchase.business_id == business_id)
    purchases = [(month(date), pid, qty) for date, pid, qty in receipts]
    adjustments = []
    movement_totals = defaultdict(int)
    movements = db.query(StockMovement.created_at, StockMovement.product_id,
                         StockMovement.quantity_change, StockMovement.movement_type
                         ).filter(StockMovement.business_id == business_id)
    for date, pid, qty, kind in movements:
        if kind in ("Sale", "Purchase"):
            movement_totals[pid, kind] += qty
        else:
            adjustments.append((month(date), pid, qty))
    return purchases, adjustments, dict(movement_totals)


def turnover(products, changes, lines, start, end):
    """Unit turns over selected months, using mean opening and closing balances."""
    stock = products.loc[products["Active"].astype(bool)].copy()
    balances = dict(zip(stock["ID"], stock["Stock"]))
    sold = defaultdict(int)
    purchases, adjustments, posted = changes
    totals = defaultdict(int)
    for _, pid, qty in purchases:
        totals[pid, "Purchase"] += qty
    flows = purchases + adjustments
    for row in lines.itertuples():
        totals[row.ID, "Sale"] -= row.Units
        flows.append((row.Month, row.ID, -row.Units))
        if start <= row.Month <= end:
            sold[row.ID] += row.Units
    unmatched = {pid for pid in balances for kind in ("Sale", "Purchase")
                 if posted.get((pid, kind), 0) != totals[pid, kind]}
    opening, closing = balances.copy(), balances.copy()
    for stamp, pid, delta in flows:
        if pid in balances and stamp >= start:
            opening[pid] -= delta
            if stamp > end:
                closing[pid] -= delta
    stock["Opening"] = stock["ID"].map(opening)
    stock["Closing"] = stock["ID"].map(closing)
    stock["Units sold"] = [sold[i] for i in stock["ID"]]
    stock["Turns"] = [
        2 * sold[i] / (opening[i] + closing[i])
        if min(opening[i], closing[i]) >= 0 and opening[i] + closing[i] else None
        for i in stock["ID"]
    ]
    stock["Slow"] = (stock["Closing"] > 0) & (stock["Units sold"] < stock["Closing"] / 4)
    invalid = stock["ID"].isin(unmatched) | (stock["Opening"] < 0) | (stock["Closing"] < 0)
    stock["Slow"] = stock["Slow"].astype("boolean")
    stock.loc[invalid, ["Opening", "Closing", "Turns", "Slow"]] = pd.NA
    return stock.drop(columns=["ID", "Active", "Stock"])


def percent(value, base):
    return float(value * 100 / base) if base else None


def margins(frame):
    for name, key in [("Gross", "Gross Profit"), ("Operating", "Operating Result")]:
        if key in frame:
            frame[name + " margin %"] = [
                percent(value, base) for value, base in zip(frame[key], frame["Revenue"])
            ]
    return frame


def comparisons(history, yearly=False):
    if yearly:
        grouped = history.groupby(history["Month"].dt.year.rename("Year"))
        result = grouped[TOTALS].sum().reset_index()
        result["Months recorded"] = grouped["Recorded"].sum().to_numpy()
        valid = result["Months recorded"].eq(12)
    else:
        result = history.copy()
        valid = result["Recorded"]
    comparable = valid & valid.shift(fill_value=False)
    for key in ("Revenue", "Gross Profit", "Operating Result", "Expenses"):
        result[key + " growth %"] = [
            percent(value - prior, prior) if ok and prior > 0 else None
            for value, prior, ok in zip(result[key], result[key].shift(), comparable)
        ]
    return margins(result)


def profitability(lines, products, by):
    detail = lines.merge(products, on="ID")
    summary = detail.groupby(by, as_index=False)[["Revenue", "COGS", "Units"]].sum()
    summary["Gross Profit"] = summary["Revenue"] - summary["COGS"]
    return margins(summary).sort_values("Gross Profit", ascending=False)
