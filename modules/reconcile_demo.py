"""Read-only CLI for the original single-business demo history."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
import json

from database.connection import MaintenanceSession
from database.models import (
    BusinessSettings, InventoryCostLayer, Product, Purchase, PurchaseItem,
    Sale, SaleItem, StockMovement,
)
from modules.inventory_costing import money


@dataclass(frozen=True)
class Layer:
    product_id: int
    layer_id: int
    purchase_id: int
    received_at: datetime
    received: Decimal
    unit_cost: Decimal
    current: Decimal
    proposed: Decimal


@dataclass(frozen=True)
class Plan:
    layers: tuple[Layer, ...]
    date_cost_differences: int
    invoice_count: int
    movement_count: int
    sales: tuple
    movements: tuple

    @property
    def review_id(self):
        """Bind approval to the reviewed quantities, dates, costs and source history."""
        data = json.dumps(asdict(self), default=str, sort_keys=True)
        return sha256(data.encode()).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def replay(layers, sales, *, by_date):
    """FIFO in demo posting order or independently sorted business-date order."""
    remaining = {x.id: x.quantity_received for x in layers}
    lots = defaultdict(list)
    for x in layers:
        lots[x.product_id].append(x)
    differences = 0
    for when, sale_id, line_id, pid, qty, unit_cost in sales:
        left = qty
        cost = Decimal(0)
        for lot in lots[pid]:
            if when < lot.received_at:
                break
            taken = min(left, remaining[lot.id])
            cost += taken * lot.unit_cost
            remaining[lot.id] -= taken
            left -= taken
            if not left:
                break
        require(not left, f"Sale {sale_id}, line {line_id} needs stock before receipt")
        if money(cost / qty) != unit_cost:
            require(by_date, f"Sale {sale_id}, line {line_id} conflicts with demo FIFO cost")
            differences += 1
    return remaining, differences


def reconstruct(db):
    """Fail closed outside the generator's zero-opening, purchase-only receipt model."""
    marker = db.query(BusinessSettings).filter_by(business_id=1).one_or_none()
    require(marker and marker.demo_data_loaded, "Missing demo marker for business 1")

    def records(model):
        rows = db.query(model).order_by(model.id).all()
        require(rows and all(x.business_id == 1 for x in rows),
                f"Missing or mixed-business {model.__tablename__} history")
        return rows

    products = {x.id: x.stock_quantity for x in records(Product)}
    purchases = {x.id: x for x in records(Purchase)}
    invoices = {x.id: x for x in records(Sale)}
    layers = sorted(records(InventoryCostLayer), key=lambda x: (x.received_at, x.id))
    movements = records(StockMovement)
    receipts = {x.source_id: x for x in layers}
    require(len(receipts) == len(layers) and receipts.keys() == purchases.keys(),
            "Expected exactly one identifiable layer per demo purchase")
    purchase_items = db.query(PurchaseItem).order_by(PurchaseItem.id).all()
    require(len(purchase_items) == len(purchases)
            and {x.purchase_id for x in purchase_items} == purchases.keys(),
            "Missing or ambiguous demo purchase lines")

    # The demo stores the transaction ID in movement notes, not a foreign key.
    expected = {}
    for item in purchase_items:
        p = purchases[item.purchase_id]
        lot = receipts[p.id]
        require(p.notes == "Generated demo purchase" and lot.source_type == "Purchase"
                and lot.product_id == item.product_id and item.product_id in products
                and lot.received_at == p.purchase_date
                and lot.quantity_received == item.quantity > 0
                and lot.unit_cost == item.unit_cost >= 0 and money(item.unit_cost) == item.unit_cost
                and p.total_cost == item.total_cost == item.quantity * item.unit_cost
                and 0 <= lot.quantity_remaining <= lot.quantity_received,
                f"Unverified receipt or cost for purchase {p.id}")
        expected["Purchase", f"Demo purchase #{p.id}", item.product_id] = (item.quantity, p.id)

    sales = []
    for item in db.query(SaleItem).order_by(SaleItem.sale_id, SaleItem.id):
        key = ("Sale", f"Demo sale #{item.sale_id}", item.product_id)
        require(item.sale_id in invoices and item.product_id in products
                and item.quantity > 0 and key not in expected,
                f"Missing or ambiguous source for sale item {item.id}")
        expected[key] = (-item.quantity, item.sale_id)
        sales.append((invoices[item.sale_id].sale_date, item.sale_id, item.id,
                      item.product_id, item.quantity, item.cost_price))
    require({x[1] for x in sales} == invoices.keys(), "Missing demo sale lines")

    balances = Counter()
    last_sale = 0
    last_receipt = {}
    for m in movements:
        key = (m.movement_type, m.notes, m.product_id)
        require(key in expected, f"Unknown or duplicate movement {m.id}")
        delta, source = expected.pop(key)
        if delta < 0:
            require(source >= last_sale, f"Sale posting order conflicts at movement {m.id}")
            last_sale = source
        else:
            receipt = receipts[source]
            order = (receipt.received_at, receipt.id)
            require(m.product_id not in last_receipt or order > last_receipt[m.product_id],
                    f"Receipt posting order conflicts at movement {m.id}")
            last_receipt[m.product_id] = order
        balances[m.product_id] += delta
        require(delta == m.quantity_change and balances[m.product_id] == m.quantity_after >= 0,
                f"Broken movement balance at {m.id}")
    require(not expected and dict(balances) == products, "Incomplete movements or stock mismatch")

    posted, _ = replay(layers, sales, by_date=False)
    chronological, differences = replay(layers, sorted(sales), by_date=True)
    require(posted == chronological, "FIFO orders disagree on closing layers")
    rows = tuple(Layer(x.product_id, x.id, x.source_id, x.received_at,
                       x.quantity_received, x.unit_cost, x.quantity_remaining, posted[x.id])
                 for x in sorted(layers, key=lambda x: (x.product_id, x.received_at, x.id)))
    for pid, group in groupby(rows, key=lambda x: x.product_id):
        require(sum(x.proposed for x in group) == products[pid],
                f"Closing quantity mismatch for product {pid}")
    require(all(x.current == x.received for x in rows)
            or all(x.current == x.proposed for x in rows),
            "Partial changes detected. This is not the original demo defect")
    ledger = tuple((m.id, m.product_id, m.movement_type, m.notes, m.quantity_change,
                    m.quantity_after) for m in movements)
    return Plan(rows, differences, len(invoices), len(movements), tuple(sales), ledger)


def preview(engine):
    with MaintenanceSession(bind=engine.execution_options(isolation_level="SERIALIZABLE")) as db:
        return reconstruct(db)


def apply_reviewed(engine, approved_review_id):
    """Only call after approval of the exact preview. No command-line write mode."""
    with MaintenanceSession(bind=engine.execution_options(isolation_level="SERIALIZABLE")) as db:
        with db.begin():
            plan = reconstruct(db)
            require(plan.review_id == approved_review_id, "History changed since review")
            for x in plan.layers:
                if x.current != x.proposed:
                    db.get(InventoryCostLayer, x.layer_id).quantity_remaining = x.proposed
            db.flush()
            db.expire_all()
            verified = reconstruct(db)
            expected = tuple(replace(x, current=x.proposed) for x in plan.layers)
            require(verified == replace(plan, layers=expected), "Post-update validation failed")
    return verified


def summary(plan):
    print(f"Review ID: {plan.review_id}")
    print(f"{plan.invoice_count} sales, {len(plan.sales)} lines, {plan.movement_count} movements")
    print(f"Date-order cost differences: {plan.date_cost_differences} lines")
    print("Product  Changed  Current  Proposed  Current EUR  Proposed EUR")
    for pid, group in groupby(plan.layers, key=lambda x: x.product_id):
        rows = list(group)
        print(f"{pid:7} {sum(x.current != x.proposed for x in rows):8}"
              f" {sum(x.current for x in rows):8.0f} {sum(x.proposed for x in rows):9.0f}"
              f" {sum(x.unit_cost*x.current for x in rows):12.2f}"
              f" {sum(x.unit_cost*x.proposed for x in rows):13.2f}")


if __name__ == "__main__":
    from database.connection import engine, DB_SERVER, DB_NAME
    require(DB_SERVER == "localhost" and DB_NAME == "BusinessAnalyticsPlatform",
            "Expected local BusinessAnalyticsPlatform")
    try:
        summary(preview(engine))
    except ValueError as error:
        raise SystemExit(f"Reconciliation blocked: {error}")
