
import streamlit as st
import pandas as pd

from decimal import Decimal
from datetime import datetime, date, time
from modules.app_settings import get_preferences

from database.connection import SessionLocal
from database.models import (
    Product,
    Sale,
    SaleItem,
    StockMovement,
)

from modules.inventory_costing import (
    money,
    consume_stock,
    get_inventory_settings,
)


BUSINESS_ID = 1


def show_sales():

    st.title("Sales Management")
    st.caption("Create transactions and review your sales history.")

    with SessionLocal() as db:

        settings = get_inventory_settings(db, BUSINESS_ID)

        st.info(
            f"Inventory costing method currently in use: "
            f"**{settings.costing_method}**"
        )

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).order_by(Product.name).all()

        product_map = {p.id: p for p in products}

        st.subheader("Create a Sale")

        if not products:
            st.warning("Add products before recording a sale.")
        else:

            product_options = {
                f"{p.sku} - {p.name} (Stock: {p.stock_quantity})": p.id
                for p in products
            }

            if "sales_cart" not in st.session_state:
                st.session_state.sales_cart = []

            col1, col2, col3 = st.columns([3, 1, 1])

            with col1:
                selected_label = st.selectbox(
                    "Product",
                    list(product_options.keys()),
                    key="sales_product_select"
                )

            selected_product_id = product_options[selected_label]
            selected_product = product_map[selected_product_id]

            with col2:
                quantity = st.number_input(
                    "Quantity",
                    min_value=1,
                    value=1,
                    step=1,
                    key="sales_quantity"
                )

            with col3:
                preferences = get_preferences(db, BUSINESS_ID)
                vat_options = [0, 8 , 18]

                default_vat = int (
                    preferences.get("default_vat_rate", 18)
                )
                vat_rate = st.selectbox(
                    "VAT Rate (%)",
                    vat_options,
                    index=vat_options.index(
                        default_vat if default_vat in vat_options else 18
                    ),
                    key="sales_vat"
                )
              

            st.caption(
                f"Selling price: €{selected_product.selling_price:,.2f} "
                f"per unit."
            )

            if st.button("Add Product to Sale", type="secondary"):
                existing = next(
                    (
                        item for item in st.session_state.sales_cart
                        if item["product_id"] == selected_product_id
                        and item["vat_rate"] == vat_rate
                    ),
                    None
                )

                if existing:
                    existing["quantity"] += int(quantity)
                else:
                    st.session_state.sales_cart.append({
                        "product_id": selected_product_id,
                        "quantity": int(quantity),
                        "vat_rate": int(vat_rate)
                    })

                st.rerun()

            if st.session_state.sales_cart:

                st.markdown("#### Current Sale")

                cart_rows = []

                subtotal = Decimal("0")
                vat_total = Decimal("0")

                for item in st.session_state.sales_cart:
                    product = product_map.get(item["product_id"])

                    if product is None:
                        continue

                    line_subtotal = (
                        Decimal(product.selling_price)
                        * item["quantity"]
                    )

                    line_vat = (
                        line_subtotal
                        * Decimal(item["vat_rate"])
                        / Decimal("100")
                    )

                    subtotal += line_subtotal
                    vat_total += line_vat

                    cart_rows.append({
                        "SKU": product.sku,
                        "Product": product.name,
                        "Quantity": item["quantity"],
                        "Unit Price": float(product.selling_price),
                        "VAT %": item["vat_rate"],
                        "Subtotal": float(line_subtotal),
                        "VAT Amount": float(line_vat)
                    })

                st.dataframe(
                    pd.DataFrame(cart_rows),
                    use_container_width=True,
                    hide_index=True
                )

                total = subtotal + vat_total

                col1, col2, col3 = st.columns(3)
                col1.metric("Subtotal", f"€{money(subtotal):,.2f}")
                col2.metric("VAT", f"€{money(vat_total):,.2f}")
                col3.metric("Total", f"€{money(total):,.2f}")

                col1, col2 = st.columns(2)

                if col1.button("Complete Sale", type="primary"):
                    try:
                        # Check total required quantity per product first.
                        required = {}

                        for item in st.session_state.sales_cart:
                            pid = item["product_id"]
                            required[pid] = (
                                required.get(pid, 0) + item["quantity"]
                            )

                        for pid, required_quantity in required.items():
                            product = product_map[pid]

                            if product.stock_quantity < required_quantity:
                                raise ValueError(
                                    f"Not enough stock for {product.name}. "
                                    f"Available: {product.stock_quantity}; "
                                    f"required: {required_quantity}."
                                )

                        sale = Sale(
                            business_id=BUSINESS_ID,
                            sale_date=datetime.now(),
                            subtotal=money(subtotal),
                            vat_amount=money(vat_total),
                            total=money(total)
                        )

                        db.add(sale)
                        db.flush()

                        for item in st.session_state.sales_cart:
                            product = product_map[item["product_id"]]
                            qty = item["quantity"]

                            _, actual_unit_cost = consume_stock(
                                db,
                                product,
                                qty,
                                settings.costing_method
                            )

                            line_subtotal = (
                                Decimal(product.selling_price) * qty
                            )

                            line_vat = (
                                line_subtotal
                                * Decimal(item["vat_rate"])
                                / Decimal("100")
                            )

                            line_total = line_subtotal + line_vat

                            db.add(
                                SaleItem(
                                    sale_id=sale.id,
                                    product_id=product.id,
                                    quantity=qty,
                                    unit_price=money(product.selling_price),
                                    cost_price=actual_unit_cost,
                                    vat_rate=Decimal(str(item["vat_rate"])),
                                    subtotal=money(line_subtotal),
                                    vat_amount=money(line_vat),
                                    total=money(line_total)
                                )
                            )

                            db.add(
                                StockMovement(
                                    business_id=BUSINESS_ID,
                                    product_id=product.id,
                                    movement_type="Sale",
                                    quantity_change=-qty,
                                    quantity_after=product.stock_quantity,
                                    notes=f"Sale #{sale.id}"
                                )
                            )

                        db.commit()

                        st.session_state.sales_cart = []

                        st.success(
                            f"Sale #{sale.id} completed and saved."
                        )
                        st.rerun()

                    except Exception as error:
                        db.rollback()
                        st.error(f"Sale was not saved: {error}")

                if col2.button("Clear Sale"):
                    st.session_state.sales_cart = []
                    st.rerun()

        st.divider()

        st.subheader("Sales History")

        all_sales = db.query(Sale).filter_by(
            business_id=BUSINESS_ID
        ).order_by(Sale.sale_date.desc()).all()

        search_col, date_col1, date_col2 = st.columns([2, 1, 1])

        search_text = search_col.text_input(
            "Search by sale ID or product"
        )

        start_date = date_col1.date_input(
            "From",
            value=date.today().replace(day=1),
            key="sales_filter_from"
        )

        end_date = date_col2.date_input(
            "To",
            value=date.today(),
            key="sales_filter_to"
        )

        if start_date > end_date:
            st.error("The start date cannot be after the end date.")
            return

        filtered_sales = []

        for sale in all_sales:

            sale_day = sale.sale_date.date()

            if not (start_date <= sale_day <= end_date):
                continue

            if search_text.strip():

                term = search_text.strip().casefold()

                matches_id = term.isdigit() and sale.id == int(term)

                matches_product = any(
                    term in item.product.name.casefold()
                    or term in item.product.sku.casefold()
                    for item in sale.items
                )

                if not matches_id and not matches_product:
                    continue

            filtered_sales.append(sale)

        st.caption(f"{len(filtered_sales)} matching transactions")

        if filtered_sales:

            rows = []

            for sale in filtered_sales:
                rows.append({
                    "Sale ID": sale.id,
                    "Date": sale.sale_date.strftime("%Y-%m-%d %H:%M"),
                    "Items": len(sale.items),
                    "Units": sum(i.quantity for i in sale.items),
                    "Subtotal": float(sale.subtotal),
                    "VAT": float(sale.vat_amount),
                    "Total": float(sale.total),
                    "COGS": sum(
                        float(i.cost_price) * i.quantity
                        for i in sale.items
                    )
                })

            st.dataframe(
                pd.DataFrame(rows),
                use_container_width=True,
                hide_index=True
            )

            sale_ids = [sale.id for sale in filtered_sales]

            selected_sale_id = st.selectbox(
                "View transaction details",
                sale_ids,
                format_func=lambda value: f"Sale #{value}"
            )

            selected_sale = next(
                sale for sale in filtered_sales
                if sale.id == selected_sale_id
            )

            with st.expander(
                f"Details for Sale #{selected_sale.id}",
                expanded=True
            ):

                st.write(
                    f"**Date:** "
                    f"{selected_sale.sale_date.strftime('%Y-%m-%d %H:%M')}"
                )

                detail_rows = []

                for item in selected_sale.items:
                    detail_rows.append({
                        "Product": item.product.name,
                        "SKU": item.product.sku,
                        "Quantity": item.quantity,
                        "Unit Price": float(item.unit_price),
                        "Unit Cost": float(item.cost_price),
                        "VAT %": float(item.vat_rate),
                        "Subtotal": float(item.subtotal),
                        "VAT": float(item.vat_amount),
                        "Total": float(item.total)
                    })

                st.dataframe(
                    pd.DataFrame(detail_rows),
                    use_container_width=True,
                    hide_index=True
                )

                st.write(
                    f"**Sale total:** €{selected_sale.total:,.2f}"
                )

        else:
            st.info("No transactions match these filters.")
