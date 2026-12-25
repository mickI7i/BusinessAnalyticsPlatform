"""Read-only transaction history shared by navigation and operational screens."""
from database import access
from modules import ui
import csv
import io
from datetime import date, datetime, time, timedelta
from modules.downloads import download

import streamlit as st
from sqlalchemy import case, func, or_
from sqlalchemy.orm import contains_eager, selectinload

from database.connection import SessionLocal
from database.models import Product, Purchase, PurchaseItem, Sale, SaleItem, StockMovement
from modules.app_settings import format_money
from modules.inventory_costing import AUDIT_PREFIX

KINDS = {
    "Sales": (Sale, Sale.sale_date, SaleItem),
    "Purchases": (Purchase, Purchase.purchase_date, PurchaseItem),
    "Movements": (StockMovement, StockMovement.created_at, None),
}
PAGE_SIZE = 25


def records(db, business_id, kind, *, search="", start=None, end=None,
            supplier=None, movement_type=None, product_id=None):
    """Match whole transactions. Always scope product lookups, including eager loads."""
    business_id = access.require("read", business_id)
    model, stamp, item = KINDS[kind]
    query = db.query(model).populate_existing().filter(model.business_id == business_id)
    owned = Product.business_id == business_id
    if item is None:
        query = query.join(model.product).filter(owned).options(contains_eager(model.product))
        if movement_type:
            query = query.filter(model.movement_type == movement_type)
        if product_id is not None:
            query = query.filter(model.product_id == product_id)
    else:
        query = query.options(selectinload(
            model.items.and_(item.product.has(owned))
        ).joinedload(item.product.and_(owned)))
        if model is Purchase and supplier:
            query = query.filter(Purchase.supplier_name == supplier)

    if start and end and start > end:
        raise ValueError("The start date cannot be after the end date.")
    if start:
        query = query.filter(stamp >= datetime.combine(start, time.min))
    if end and end != date.max:
        query = query.filter(stamp < datetime.combine(end + timedelta(days=1), time.min))

    term = search.strip()
    if term:
        def matches(column):
            return func.lower(column).contains(term.lower(), autoescape=True)

        product_match = or_(matches(Product.name), matches(Product.sku))
        if item is None:
            conditions = [product_match, matches(model.notes)]
        else:
            conditions = [model.items.any(item.product.has(owned & product_match))]
            if model is Purchase:
                conditions.extend([matches(model.supplier_name), matches(model.notes)])
        number = term.removeprefix("#")
        if number.isdecimal() and len(number) <= 10 and int(number) <= 2147483647:
            if term.startswith("#"):
                conditions = []
            conditions.append(model.id == int(number))
        query = query.filter(or_(*conditions))
    return query.order_by(stamp.desc(), model.id.desc())


def summary_row(record):
    if isinstance(record, StockMovement):
        notes = record.notes or ""
        tagged = notes.startswith(AUDIT_PREFIX)
        before = record.quantity_after - record.quantity_change
        return {
            "Movement ID": record.id, "Timestamp": record.created_at,
            "Type": record.movement_type, "SKU": record.product.sku,
            "Product": record.product.name, "Before": before if before >= 0 else None,
            "Change": record.quantity_change, "After": record.quantity_after,
            "Notes": notes.removeprefix(AUDIT_PREFIX),
            "Tracking": "Stock v1" if tagged else "Unmarked",
        }

    items = sorted(record.items, key=lambda line: line.id)
    products = {
        "Products": ", ".join(f"{i.product.sku} - {i.product.name}" for i in items),
        "Units": sum(i.quantity for i in items),
    }
    if isinstance(record, Sale):
        return {
            "Sale ID": record.id, "Timestamp": record.sale_date, **products,
            "Subtotal": record.subtotal, "VAT": record.vat_amount, "Total": record.total,
            "COGS": sum(i.cogs for i in items) if items else None,
        }
    return {
        "Purchase ID": record.id, "Timestamp": record.purchase_date,
        "Supplier": record.supplier_name, **products, "Total cost": record.total_cost,
        "Notes": record.notes or "",
    }


def line_row(item):
    row = {"Line ID": item.id, "SKU": item.product.sku, "Product": item.product.name,
           "Quantity": item.quantity}
    if isinstance(item, SaleItem):
        return {**row, "Unit price": item.unit_price, "Unit cost": item.cost_price,
                "VAT %": item.vat_rate, "Subtotal": item.subtotal, "VAT": item.vat_amount,
                "Total": item.total, "COGS": item.cogs,
                "Cost basis": "Line cost" if item.line_cost is not None else "Unit cost x qty"}
    return {**row, "Unit cost": item.unit_cost, "Total cost": item.total_cost}


def _csv_value(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export_csv(business_id, kind, **filters):
    """Deferred download uses its own session. Bound the number of ORM objects."""
    business_id = access.require("read", business_id)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    with SessionLocal() as db:
        query = records(db, business_id, kind, **filters)
        model, stamp, _ = KINDS[kind]
        page = query
        while True:
            batch = page.limit(400).all()
            for record in batch:
                row = summary_row(record)
                if not output.tell():
                    writer.writerow(row.keys())
                writer.writerow(map(_csv_value, row.values()))
            if len(batch) < 400:
                break
            # A newer posting must not shift a previously exported row into the next batch.
            last = batch[-1]
            timestamp = getattr(last, stamp.key)
            page = query.filter(or_(
                stamp < timestamp, (stamp == timestamp) & (model.id < last.id)
            ))
    return output.getvalue().encode("utf-8-sig")


def metrics(query, kind, preferences):
    totals = query.order_by(None)
    if kind == "Movements":
        delta = StockMovement.quantity_change
        count, received, removed = totals.with_entities(
            func.count(StockMovement.id), func.sum(case((delta > 0, delta), else_=0)),
            func.sum(case((delta < 0, -delta), else_=0)),
        ).one()
        return {"Movements": count, "Units in": received or 0, "Units out": removed or 0}
    if kind == "Purchases":
        count, cost = totals.with_entities(func.count(Purchase.id), func.sum(Purchase.total_cost)).one()
        units = totals.join(Purchase.items).join(PurchaseItem.product).filter(
            Product.business_id == Purchase.business_id
        ).with_entities(func.sum(PurchaseItem.quantity)).scalar()
        return {"Purchases": count, "Total cost": format_money(cost or 0, preferences),
                "Units purchased": units or 0}
    count, vat, gross = totals.with_entities(
        func.count(Sale.id), func.sum(Sale.vat_amount), func.sum(Sale.total)
    ).one()
    return {"Sales": count, "VAT": format_money(vat or 0, preferences),
            "Total": format_money(gross or 0, preferences)}


def render_history(db, business_id, kind, preferences, *, embedded=False):
    sq = (preferences or {}).get("language") == "Albanian"
    key = f"history_{business_id}_{kind}_{embedded}"
    if embedded:
        st.subheader({"Sales": "Sales History", "Purchases": "Purchase History",
                      "Movements": "Stock Movement History"}[kind])
    left, middle, right = st.columns([2, 1, 1])
    search = left.text_input("Kërko" if sq else "Search", icon=":material/search:",
                             placeholder="SKU, produkt, #ID, furnizues" if sq else "SKU, product, #ID, supplier or notes",
                             key=key + "_term")
    start = middle.date_input("Nga" if sq else "From", value=None, key=key + "_from")
    end = right.date_input("Deri" if sq else "To", value=None, key=key + "_to")
    if start and end and start > end:
        st.error("The start date cannot be after the end date.")
        return
    filters = dict(search=search, start=start, end=end)
    if kind == "Movements":
        types = db.query(StockMovement.movement_type).filter_by(
            business_id=business_id
        ).distinct().order_by(StockMovement.movement_type)
        a, b = st.columns(2)
        filters["movement_type"] = a.selectbox(
            "Movement type", [v for (v,) in types], index=None,
            placeholder="All types", key=key + "_type",
        )
        products = {pid: f"{sku} - {name}" for pid, sku, name in
                    db.query(Product.id, Product.sku, Product.name).filter_by(
                        business_id=business_id).order_by(Product.sku)}
        filters["product_id"] = b.selectbox(
            "Product", list(products), format_func=products.get, index=None,
            placeholder="All products", key=key + "_product",
        )
    elif kind == "Purchases":
        suppliers = db.query(Purchase.supplier_name).filter_by(
            business_id=business_id
        ).distinct().order_by(Purchase.supplier_name)
        filters["supplier"] = st.selectbox(
            "Supplier", [v for (v,) in suppliers], index=None,
            placeholder="All suppliers", key=key + "_supplier",
        )

    query = records(db, business_id, kind, **filters)
    stats = metrics(query, kind, preferences or {})
    for column, (label, value) in zip(st.columns(len(stats)), stats.items()):
        column.metric(label, value)
    count = stats[kind]
    if not count:
        st.info("Nuk ka rezultate. Ndryshoni filtrat." if sq else "No records match. Try clearing the dates or search term.")
        return

    pages = (count + PAGE_SIZE - 1) // PAGE_SIZE
    page = 1
    if pages > 1:
        page = st.number_input(f"Page of {pages}", 1, pages, 1, key=key + "_page", width=170)
    batch = query.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    st.dataframe([summary_row(record) for record in batch], hide_index=True, width="stretch",
                 column_config=ui.money_columns("Subtotal", "VAT", "Total", "COGS", "Total cost"))
    if st.button("Përgatit CSV" if sq else "Prepare matching records (CSV)", icon=":material/download:", key=key + "_csv"):
        download("Download CSV", export_csv(business_id, kind, **filters),
                 f"{kind.lower()}_history.csv")
    if kind == "Movements":
        st.caption("Before is derived from the recorded balance and change. Stock v1 marks "
                   "new application postings. Unmarked rows retain their original notes.")
        return

    st.caption("Matching transactions include all lines. Product names and SKUs reflect the current catalog.")
    for record in batch:
        if kind == "Sales":
            label = f"Sale #{record.id} | {record.sale_date} | {record.total:,.2f}"
        else:
            label = f"Purchase #{record.id} | {record.purchase_date} | {record.total_cost:,.2f}"
        with st.expander(label):
            if kind == "Purchases":
                st.text(record.supplier_name)
                if record.notes:
                    st.text(record.notes)
            if record.items:
                st.dataframe([line_row(i) for i in sorted(record.items, key=lambda i: i.id)],
                             hide_index=True, width="stretch")
            else:
                st.info("No product lines available.")


def show_history(preferences=None, business_id=None):
    business_id = access.require("read", business_id)
    sq = (preferences or {}).get("language") == "Albanian"
    ui.heading("Historiku i transaksioneve" if sq else "Transaction history",
               "Kërkoni shitje, blerje dhe lëvizje të stokut. Lini datat bosh për të gjithë periudhën." if sq else
               "Find sales, purchases and stock changes. Leave dates blank to search all time.")
    labels = {"Sales": "Shitjet", "Purchases": "Blerjet", "Movements": "Lëvizjet e stokut"}
    kind = st.radio("Lloji i transaksionit" if sq else "Transaction type", list(KINDS),
                    format_func=lambda item: labels[item] if sq else item,
                    horizontal=True, key="history_kind")
    with SessionLocal() as db:
        render_history(db, business_id, kind, preferences)
