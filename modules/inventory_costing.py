
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from database.models import (
    Product,
    InventoryCostLayer,
    InventorySettings,
)


FOUR_PLACES = Decimal("0.0001")
TWO_PLACES = Decimal("0.01")


def money(value):
    return Decimal(str(value)).quantize(
        TWO_PLACES,
        rounding=ROUND_HALF_UP
    )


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


def get_inventory_settings(db, business_id):
    settings = db.query(InventorySettings).filter_by(
        business_id=business_id
    ).first()

    if settings is None:
        settings = InventorySettings(
            business_id=business_id,
            costing_method="FIFO"
        )
        db.add(settings)
        db.flush()

    return settings


def get_cost_layers(db, product_id):
    return db.query(InventoryCostLayer).filter(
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

    layers = get_cost_layers(db, product.id)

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
    source_id=None
):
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
            received_at=datetime.now(),
            quantity_received=Decimal(quantity),
            quantity_remaining=Decimal(quantity),
            unit_cost=unit_cost,
            source_type=source_type,
            source_id=source_id
        )
    )

    db.flush()


def consume_stock(db, product, quantity, method=None):
    """
    FIFO: consume oldest layers first.
    LIFO: consume newest layers first.
    Weighted Average: use total remaining inventory value divided
    by total remaining quantity, then allocate quantity reductions
    proportionally across the original layers.

    The original layer costs are preserved.
    """

    quantity = int(quantity)

    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    if quantity > product.stock_quantity:
        raise ValueError(
            f"Not enough stock for {product.name}. "
            f"Available: {product.stock_quantity}."
        )

    settings = get_inventory_settings(db, product.business_id)
    method = method or settings.costing_method

    ensure_opening_layer(db, product)

    layers = get_cost_layers(db, product.id)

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

    total_inventory_value = sum(
        (
            Decimal(layer.quantity_remaining)
            * Decimal(layer.unit_cost)
            for layer in layers
        ),
        Decimal("0")
    )

    total_cost = Decimal("0")

    if method == "Weighted Average":

        average_cost = (
            total_inventory_value / total_layer_quantity
        )

        total_cost = average_cost * requested
        remaining_to_allocate = requested

        # Reduce each layer proportionally, preserving its original cost.
        for index, layer in enumerate(layers):

            layer_quantity = Decimal(layer.quantity_remaining)

            if index == len(layers) - 1:
                taken = remaining_to_allocate
            else:
                taken = (
                    layer_quantity
                    / total_layer_quantity
                    * requested
                ).quantize(
                    FOUR_PLACES,
                    rounding=ROUND_HALF_UP
                )

                taken = min(taken, remaining_to_allocate)

            taken = min(taken, layer_quantity)

            layer.quantity_remaining = precise_quantity(
                layer_quantity - taken
            )

            remaining_to_allocate -= taken

        if remaining_to_allocate > 0:
            raise ValueError(
                "Unable to allocate weighted-average stock consumption."
            )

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

            total_cost += taken * Decimal(layer.unit_cost)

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

    layers = get_cost_layers(db, product.id)

    quantity = sum(
        (Decimal(layer.quantity_remaining) for layer in layers),
        Decimal("0")
    )

    value = sum(
        (
            Decimal(layer.quantity_remaining)
            * Decimal(layer.unit_cost)
            for layer in layers
        ),
        Decimal("0")
    )

    return quantity, money(value)
