
from database import access
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP, localcontext

from database.models import (
    Product,
    InventoryCostLayer,
    InventorySettings,
    StockMovement,
    Sale,
    Purchase,
)


FOUR_PLACES = Decimal("0.0001")
TWO_PLACES = Decimal("0.01")


def money(value):
    return Decimal(str(value)).quantize(
        TWO_PLACES,
        rounding=ROUND_HALF_UP
    )


def line_vat_amount(subtotal, rate):
    return money(subtotal * Decimal(str(rate)) / 100)


def precise_cost(value):
    return Decimal(str(value)).quantize(
        FOUR_PLACES,
        rounding=ROUND_HALF_UP
    )


def precise_quantity(value):
    return Decimal(str(value)).quantize(
        FOUR_PLACES,
        rounding=ROUND_HALF_UP
    )


def get_inventory_settings(db, business_id, *, create=True):
    access.require("operate" if create else "read", business_id)
    settings = db.query(InventorySettings).filter_by(
        business_id=business_id
    ).first()

    if settings is None:
        settings = InventorySettings(
            business_id=business_id,
            costing_method="FIFO"
        )
        if create:
            db.add(settings)
            db.flush()

    return settings


def get_cost_layers(db, product_id, business_id=None):
    business_id = access.require("read", business_id)
    return db.query(InventoryCostLayer).filter(
        InventoryCostLayer.business_id == business_id,
        InventoryCostLayer.product_id == product_id,
        InventoryCostLayer.quantity_remaining > 0
    ).order_by(
        InventoryCostLayer.received_at,
        InventoryCostLayer.id
    ).all()


def ensure_opening_layer(db, product):
    """
    Create an estimated opening layer for existing stock that
    predates the cost-layer system.

    Its unit cost comes from Product.cost_price. It is not
    reconstructed historical purchase data.
    """
    access.require("operate", product.business_id)

    layers = get_cost_layers(db, product.id, product.business_id)

    layer_quantity = sum(
        (Decimal(layer.quantity_remaining) for layer in layers),
        Decimal("0")
    )

    missing_quantity = (
        Decimal(product.stock_quantity) - layer_quantity
    )

    if missing_quantity < 0:
        raise ValueError(
            f"Cost layers for {product.name} contain more units "
            "than the product's recorded stock. Reconciliation is needed."
        )

    if missing_quantity > 0:
        db.add(
            InventoryCostLayer(
                business_id=product.business_id,
                product_id=product.id,
                received_at=datetime.now(),
                quantity_received=precise_quantity(missing_quantity),
                quantity_remaining=precise_quantity(missing_quantity),
                unit_cost=precise_cost(product.cost_price),
                source_type="Opening",
                source_id=None
            )
        )
        db.flush()


def set_costing_method(db, business_id, method):
    business_id = access.require("operate", business_id)
    if method not in ("FIFO", "LIFO", "Weighted Average"):
        raise ValueError("Invalid inventory costing method.")

    settings = get_inventory_settings(db, business_id)
    settings.costing_method = method

    products = db.query(Product).filter_by(
        business_id=business_id
    ).all()

    for product in products:
        ensure_opening_layer(db, product)

    db.flush()


def receive_stock(
    db,
    product,
    quantity,
    unit_cost,
    source_type="Purchase",
    source_id=None,
    *,
    received_at=None
):
    access.require("operate", product.business_id)
    quantity = int(quantity)
    unit_cost = precise_cost(unit_cost)

    if quantity <= 0:
        raise ValueError("Received quantity must be greater than zero.")

    if unit_cost < 0:
        raise ValueError("Unit cost cannot be negative.")

    ensure_opening_layer(db, product)

    product.stock_quantity += quantity

    db.add(
        InventoryCostLayer(
            business_id=product.business_id,
            product_id=product.id,
            received_at=received_at if received_at is not None else datetime.now(),
            quantity_received=Decimal(quantity),
            quantity_remaining=Decimal(quantity),
            unit_cost=unit_cost,
            source_type=source_type,
            source_id=source_id
        )
    )

    db.flush()


def layer_value(layer):
    if layer.remaining_value is not None:
        return layer.remaining_value
    return layer.quantity_remaining * layer.unit_cost


def _weighted_sale(layers, quantity, requested, opening):
    """Round cumulative shares so the final boundary absorbs all residuals."""
    cost = money(opening * requested / quantity)
    closing = opening - cost
    cumulative = allocated = Decimal(0)
    survivors = []
    for layer in layers:
        cumulative += layer.quantity_remaining
        boundary = precise_quantity(cumulative * requested / quantity)
        taken = boundary - allocated
        allocated = boundary
        value = layer_value(layer)
        layer.quantity_remaining -= taken
        if layer.quantity_remaining < 0 or taken < 0:
            raise ValueError("Invalid weighted quantity allocation.")
        layer.remaining_value = Decimal(0)
        if layer.quantity_remaining:
            survivors.append((layer, value))

    # Preserve relative value shares among surviving receipts. If all valued
    # receipts rounded out, distribute the last residual by surviving quantity.
    weight = sum(value for _, value in survivors)
    if survivors and not weight:
        survivors = [(layer, layer.quantity_remaining) for layer, _ in survivors]
        weight = sum(value for _, value in survivors)
    cumulative = assigned = Decimal(0)
    for layer, value in survivors:
        cumulative += value
        boundary = money(closing * cumulative / weight)
        layer.remaining_value = boundary - assigned
        assigned = boundary
    if allocated != requested or assigned != closing:
        raise ValueError("Weighted allocation did not conserve quantity and value.")
    return cost


def consume_stock(db, product, quantity, method=None):
    """
    FIFO: consume oldest layers first.
    LIFO: consume newest layers first.
    Weighted Average: use total remaining inventory value divided
    by total remaining quantity, then allocate quantity reductions
    proportionally across the original layers.

    The original layer costs are preserved.
    """
    access.require("operate", product.business_id)

    quantity = int(quantity)

    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    if quantity > product.stock_quantity:
        raise ValueError(
            f"Not enough stock for {product.name}. "
            f"Available: {product.stock_quantity}."
        )

    method = method or get_inventory_settings(db, product.business_id).costing_method

    ensure_opening_layer(db, product)

    layers = get_cost_layers(db, product.id, product.business_id)

    total_layer_quantity = sum(
        (Decimal(layer.quantity_remaining) for layer in layers),
        Decimal("0")
    )

    requested = Decimal(quantity)

    if total_layer_quantity < requested:
        raise ValueError(
            f"Cost-layer quantity for {product.name} does not match "
            "available stock. Reconcile inventory before selling."
        )

    total_cost = Decimal("0")

    if method == "Weighted Average":
        opening = money(sum(layer_value(layer) for layer in layers))
        # Products of two NUMERIC(22,2) balances can exceed the default
        # Decimal precision before division by the total weight.
        with localcontext() as context:
            context.prec = 52
            total_cost = _weighted_sale(layers, total_layer_quantity, requested, opening)

    else:

        if method == "LIFO":
            layers = sorted(
                layers,
                key=lambda layer: (layer.received_at, layer.id),
                reverse=True
            )
        elif method == "FIFO":
            layers = sorted(
                layers,
                key=lambda layer: (layer.received_at, layer.id)
            )
        else:
            raise ValueError("Unknown inventory costing method.")

        remaining = requested

        for layer in layers:

            if remaining <= 0:
                break

            available = Decimal(layer.quantity_remaining)
            taken = min(available, remaining)

            if layer.remaining_value is None:
                total_cost += taken * Decimal(layer.unit_cost)
            else:
                # A previous weighted sale assigned this receipt a cent balance.
                share = money(layer.remaining_value * taken / available)
                total_cost += share
                layer.remaining_value -= share

            layer.quantity_remaining = precise_quantity(
                available - taken
            )

            remaining -= taken

        if remaining != 0:
            raise ValueError("Unable to consume the requested stock layers.")

    product.stock_quantity -= quantity

    total_cost = money(total_cost)
    unit_cost = money(total_cost / requested)

    db.flush()

    return total_cost, unit_cost


def inventory_valuation(db, product):
    ensure_opening_layer(db, product)
    layers = get_cost_layers(db, product.id, product.business_id)
    return sum((layer.quantity_remaining for layer in layers), Decimal(0)), money(
        sum(layer_value(layer) for layer in layers)
    )


def inventory_previews(db, business_id, products):
    """Estimate missing opening layers without mutating inventory on a page view."""
    business_id = access.require("read", business_id)
    totals = {}
    layer = InventoryCostLayer
    rows = db.query(
        layer.product_id, layer.quantity_remaining, layer.unit_cost, layer.remaining_value
    ).join(Product, Product.id == layer.product_id).filter(
        layer.business_id == business_id, Product.business_id == business_id,
        Product.is_active, layer.quantity_remaining > 0,
    )
    for row in rows:
        quantity, value = totals.get(row.product_id, (0, 0))
        totals[row.product_id] = quantity + row.quantity_remaining, value + layer_value(row)

    previews = {}
    for product in products:
        if product.business_id != business_id:
            raise ValueError("Invalid product for this business.")
        quantity, value = totals.get(product.id, (0, 0))
        missing = product.stock_quantity - quantity
        if missing < 0:
            raise ValueError(f"Cost layers exceed stock for {product.name}. Reconcile inventory.")
        previews[product.id] = money(value + missing * product.cost_price)
    return previews


# A versioned prefix keeps existing movement types and historical notes intact.
AUDIT_PREFIX = "Stock v1 | "


def post_stock(db, business_id, product, kind, quantity, *, unit_cost=None,
               source_id=None, notes=None, method=None, line_number=1):
    """Post one real stock change. The caller owns the transaction and rollback."""
    if product.business_id != business_id or product.id is None:
        raise ValueError("Invalid product for this business.")
    business_id = access.require("operate", business_id)
    if quantity != int(quantity) or quantity < 0:
        raise ValueError("Expected a non-negative whole quantity.")
    # Serialize changes on SQL Server. Reject stale forms instead of overwriting stock.
    current = db.query(Product.stock_quantity).filter_by(
        business_id=business_id, id=product.id, is_active=True
    ).with_hint(Product, "WITH (UPDLOCK)", dialect_name="mssql").scalar()
    if current is None or current != product.stock_quantity:
        raise ValueError("Stock changed or product unavailable. Refresh and retry.")

    if kind == "Set Stock Level":
        delta = int(quantity) - current
    elif kind in ("Sale", "Stock Out"):
        delta = -int(quantity)
    elif kind in ("Purchase", "Import", "Stock In"):
        delta = int(quantity)
    else:
        raise ValueError("Unknown stock operation.")
    if not delta:
        return None

    if kind in ("Sale", "Purchase"):
        source = Sale if kind == "Sale" else Purchase
        if not source_id or not db.query(source.id).filter_by(
            business_id=business_id, id=source_id
        ).scalar():
            raise ValueError("Invalid transaction reference for this business.")
        # The product lock above serializes duplicate checks for the same line.
        # A cart may legitimately contain the same product at two VAT rates.
        reference = f"{kind} #{source_id} (line {line_number})"
        duplicate = db.query(StockMovement.id).filter_by(
            business_id=business_id, product_id=product.id, movement_type=kind,
        ).filter(StockMovement.notes.startswith(AUDIT_PREFIX + reference)).first()
        if duplicate:
            raise ValueError("This stock movement has already been posted.")
        notes = reference + (f" from {notes}" if notes else "")
    description = AUDIT_PREFIX + (notes or "").strip()
    if len(description) > 250:
        raise ValueError("Movement description exceeds 250 characters.")

    result = None
    if delta > 0:
        receive_stock(db, product, delta, unit_cost,
                      source_type=kind if kind in ("Purchase", "Import") else "Adjustment",
                      source_id=source_id)
    else:
        result = consume_stock(db, product, -delta, method)

    db.add(StockMovement(
        business_id=business_id, product_id=product.id, movement_type=kind,
        quantity_change=delta, quantity_after=product.stock_quantity, notes=description,
    ))
    db.flush()
    return result
