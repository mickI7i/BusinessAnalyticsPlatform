import random

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

from database.models import (
    Product,
    Sale,
    SaleItem,
    Expense,
    Purchase,
    PurchaseItem,
    StockMovement,
    InventoryCostLayer,
    BusinessSettings
)


BUSINESS_ID = 1


def money(value):
    return Decimal(str(value)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP
    )


def month_start(year, month):
    return date(year, month, 1)


def previous_months(count=12):

    today = date.today()
    current_index = today.year * 12 + today.month - 1

    months = []

    for offset in reversed(range(count)):
        index = current_index - offset
        year = index // 12
        month = index % 12 + 1

        months.append(month_start(year, month))

    return months


def load_demo_dataset(db, business_id=BUSINESS_ID):

    existing_products = db.query(Product).filter_by(
        business_id=business_id
    ).count()

    existing_sales = db.query(Sale).filter_by(
        business_id=business_id
    ).count()

    existing_purchases = db.query(Purchase).filter_by(
        business_id=business_id
    ).count()

    existing_expenses = db.query(Expense).filter_by(
        business_id=business_id
    ).count()

    if (
        existing_products
        or existing_sales
        or existing_purchases
        or existing_expenses
    ):
        raise ValueError(
            "Demo data was not loaded because this business already "
            "contains records. This protects your existing data."
        )

    rng = random.Random(20261219)

    product_definitions = [
        ("ELEC-001", "Wireless Mouse", "Electronics", 8.50, 19.99),
        ("ELEC-002", "Mechanical Keyboard", "Electronics", 28.00, 59.99),
        ("ELEC-003", "USB-C Hub", "Electronics", 14.00, 29.99),
        ("ELEC-004", "Wireless Headphones", "Electronics", 24.00, 49.99),
        ("ACC-001", "Laptop Stand", "Accessories", 12.00, 27.99),
        ("ACC-002", "Phone Charger", "Accessories", 5.50, 14.99),
        ("ACC-003", "Laptop Sleeve", "Accessories", 9.00, 21.99),
        ("FUR-001", "Office Chair", "Furniture", 65.00, 129.99),
        ("FUR-002", "Desk Lamp", "Furniture", 18.00, 39.99),
        ("FUR-003", "Monitor Stand", "Furniture", 22.00, 44.99)
    ]

    products = []

    for sku, name, category, cost, price in product_definitions:

        product = Product(
            business_id=business_id,
            sku=sku,
            name=name,
            category=category,
            cost_price=money(cost),
            selling_price=money(price),
            stock_quantity=0,
            low_stock_threshold=5,
            is_active=True
        )

        db.add(product)
        products.append(product)

    db.flush()

    # Each product has its own FIFO cost-layer queue.
    layers = {
        product.id: [] for product in products
    }

    suppliers = [
        "TechSource Distribution",
        "Global Wholesale Ltd",
        "Office Supply Partners",
        "Digital Trade Group"
    ]

    expense_categories = [
        ("Rent", 650, 850),
        ("Utilities", 80, 160),
        ("Marketing", 100, 250),
        ("Transport", 40, 120),
        ("Salaries", 900, 1200)
    ]

    months = previous_months(12)

    purchase_count = 0
    sale_count = 0
    expense_count = 0

    for month in months:

        # -------------------------------------------------
        # PURCHASES: restock every product at the beginning
        # of each month.
        # -------------------------------------------------

        for product in products:

            base_cost = Decimal(product.cost_price)

            variation = Decimal(
                str(rng.uniform(0.96, 1.08))
            )

            unit_cost = money(base_cost * variation)

            quantity = rng.randint(35, 75)

            purchase_date = datetime(
                month.year,
                month.month,
                1,
                9,
                0
            )

            purchase_total = money(
                unit_cost * quantity
            )

            supplier = rng.choice(suppliers)

            purchase = Purchase(
                business_id=business_id,
                supplier_name=supplier,
                purchase_date=purchase_date,
                total_cost=purchase_total,
                notes="Generated demo purchase"
            )

            db.add(purchase)
            db.flush()

            db.add(
                PurchaseItem(
                    purchase_id=purchase.id,
                    product_id=product.id,
                    quantity=quantity,
                    unit_cost=unit_cost,
                    total_cost=purchase_total
                )
            )

            product.stock_quantity += quantity

            layers[product.id].append({
                "remaining": quantity,
                "unit_cost": unit_cost
            })

            db.add(
                InventoryCostLayer(
                    business_id=business_id,
                    product_id=product.id,
                    received_at=purchase_date,
                    quantity_received=Decimal(quantity),
                    quantity_remaining=Decimal(quantity),
                    unit_cost=unit_cost,
                    source_type="Purchase",
                    source_id=purchase.id
                )
            )

            db.add(
                StockMovement(
                    business_id=business_id,
                    product_id=product.id,
                    movement_type="Purchase",
                    quantity_change=quantity,
                    quantity_after=product.stock_quantity,
                    notes=f"Demo purchase #{purchase.id}"
                )
            )

            purchase_count += 1

        # -------------------------------------------------
        # SALES: generate 22 to 28 transactions per month.
        # -------------------------------------------------

        number_of_sales = rng.randint(22, 28)

        for sale_number in range(number_of_sales):
            today = date.today()

            day_limit = 27 

            if month.year == today.year and month.month == today.month:
                day_limit = max(3, min(27, today.day))

            day = rng.randint(3, day_limit)


            sale_date = datetime(
                month.year,
                month.month,
                day,
                rng.randint(9, 19),
                rng.randint(0, 59)
            )

            sale_subtotal = Decimal("0")
            sale_vat = Decimal("0")
            sale_total = Decimal("0")

            sale_lines = []

            chosen_products = rng.sample(
                products,
                rng.randint(1, 3)
            )

            for product in chosen_products:

                available = product.stock_quantity

                if available <= 0:
                    continue

                quantity = min(
                    available,
                    rng.randint(1, 4)
                )

                remaining_to_consume = quantity
                total_cost = Decimal("0")

                # Consume FIFO layers for historical COGS.
                for layer in layers[product.id]:

                    if remaining_to_consume <= 0:
                        break

                    available_layer = layer["remaining"]

                    if available_layer <= 0:
                        continue

                    taken = min(
                        available_layer,
                        remaining_to_consume
                    )

                    total_cost += (
                        Decimal(taken)
                        * Decimal(layer["unit_cost"])
                    )

                    layer["remaining"] -= taken
                    remaining_to_consume -= taken

                if remaining_to_consume:
                    continue

                product.stock_quantity -= quantity

                actual_unit_cost = money(
                    total_cost / Decimal(quantity)
                )

                subtotal = money(
                    Decimal(product.selling_price) * quantity
                )

                vat_rate = rng.choice([8, 18])

                vat_amount = money(
                    subtotal
                    * Decimal(vat_rate)
                    / Decimal("100")
                )

                line_total = subtotal + vat_amount

                sale_subtotal += subtotal
                sale_vat += vat_amount
                sale_total += line_total

                sale_lines.append({
                    "product": product,
                    "quantity": quantity,
                    "unit_cost": actual_unit_cost,
                    "subtotal": subtotal,
                    "vat_rate": vat_rate,
                    "vat_amount": vat_amount,
                    "total": line_total
                })

            if not sale_lines:
                continue

            sale = Sale(
                business_id=business_id,
                sale_date=sale_date,
                subtotal=money(sale_subtotal),
                vat_amount=money(sale_vat),
                total=money(sale_total)
            )

            db.add(sale)
            db.flush()

            for line in sale_lines:

                product = line["product"]

                db.add(
                    SaleItem(
                        sale_id=sale.id,
                        product_id=product.id,
                        quantity=line["quantity"],
                        unit_price=money(product.selling_price),
                        cost_price=line["unit_cost"],
                        vat_rate=Decimal(line["vat_rate"]),
                        subtotal=line["subtotal"],
                        vat_amount=line["vat_amount"],
                        total=line["total"]
                    )
                )

                db.add(
                    StockMovement(
                        business_id=business_id,
                        product_id=product.id,
                        movement_type="Sale",
                        quantity_change=-line["quantity"],
                        quantity_after=product.stock_quantity,
                        notes=f"Demo sale #{sale.id}"
                    )
                )

            sale_count += 1

        # -------------------------------------------------
        # EXPENSES
        # -------------------------------------------------

        for category, minimum, maximum in expense_categories:

            amount = money(
                rng.uniform(minimum, maximum)
            )

            expense_day = rng.randint(2, 25)

            db.add(
                Expense(
                    business_id=business_id,
                    description=f"{category} - {month.strftime('%B %Y')}",
                    category=category,
                    amount=amount,
                    expense_date=date(
                        month.year,
                        month.month,
                        expense_day
                    )
                )
            )

            expense_count += 1

    settings_row = db.query(BusinessSettings).filter_by(
        business_id=business_id
    ).first()

    if settings_row is not None:
        settings_row.demo_data_loaded = True

    db.commit()

    return {
        "products": len(products),
        "purchases": purchase_count,
        "sales": sale_count,
        "expenses": expense_count
    }