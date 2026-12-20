
import streamlit as st
import pandas as pd

from datetime import date
from decimal import Decimal

from database.connection import SessionLocal
from database.models import Product, StockMovement

from modules.inventory_costing import (
    money,
    get_inventory_settings,
    set_costing_method,
    ensure_opening_layer,
    inventory_valuation,
    receive_stock,
    consume_stock,
)


BUSINESS_ID = 1


def show_inventory():

    st.title("Inventory Management")
    st.caption("Manage stock, valuation methods and stock movements.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).order_by(Product.name).all()

        if not products:
            st.info("Add products before managing inventory.")
            return

        settings = get_inventory_settings(db, BUSINESS_ID)

        for product in products:
            ensure_opening_layer(db, product)

        db.flush()
        db.commit()

        st.subheader("Inventory Costing Method")

        methods = ["FIFO", "LIFO", "Weighted Average"]

        selected_method = st.selectbox(
            "Choose how inventory costs are calculated",
            methods,
            index=methods.index(settings.costing_method)
        )

        if st.button("Save Costing Method"):
            try:
                set_costing_method(
                    db,
                    BUSINESS_ID,
                    selected_method
                )
                db.commit()
                st.success(
                    f"Costing method saved: {selected_method}"
                )
                st.rerun()
            except Exception as error:
                db.rollback()
                st.error(f"Could not update costing method: {error}")

        st.caption(
            "Changing the method affects future stock consumption. "
            "It does not rewrite the cost of completed historical sales."
        )

        st.divider()

        inventory_rows = []

        for product in products:
            quantity, value = inventory_valuation(db, product)

            inventory_rows.append({
                "ID": product.id,
                "SKU": product.sku,
                "Product": product.name,
                "Category": product.category,
                "Stock": product.stock_quantity,
                "Low Stock At": product.low_stock_threshold,
                "Average / Listed Cost": (
                    money(value / quantity) if quantity else money(0)
                ),
                "Inventory Value": value
            })

        inventory = pd.DataFrame(inventory_rows)

        total_units = int(inventory["Stock"].sum())
        total_value = inventory["Inventory Value"].sum()
        low_count = sum(
            p.stock_quantity <= p.low_stock_threshold
            for p in products
        )

        col1, col2, col3 = st.columns(3)
        col1.metric("Active Products", len(products))
        col2.metric("Units in Stock", total_units)
        col3.metric("Inventory Value", f"€{total_value:,.2f}")

        if low_count:
            st.warning(f"{low_count} product(s) are at or below their low-stock threshold.")
        else:
            st.success("All products are above their low-stock thresholds.")

        st.divider()

        st.subheader("Low-Stock Products")

        low_rows = [
            {
                "SKU": p.sku,
                "Product": p.name,
                "Current Stock": p.stock_quantity,
                "Threshold": p.low_stock_threshold
            }
            for p in products
            if p.stock_quantity <= p.low_stock_threshold
        ]

        if low_rows:
            st.dataframe(
                pd.DataFrame(low_rows),
                use_container_width=True,
                hide_index=True
            )
        else:
            st.info("No products currently need restocking.")

        st.divider()

        st.subheader("Configure Low-Stock Threshold")

        product_options = {
            f"{p.sku} - {p.name}": p.id for p in products
        }

        with st.form("threshold_form"):

            threshold_label = st.selectbox(
                "Product",
                list(product_options.keys())
            )

            threshold_product = next(
                p for p in products
                if p.id == product_options[threshold_label]
            )

            new_threshold = st.number_input(
                "Alert when stock is at or below",
                min_value=0,
                max_value=1000000,
                value=int(threshold_product.low_stock_threshold),
                step=1
            )

            save_threshold = st.form_submit_button("Save Threshold")

            if save_threshold:
                threshold_product.low_stock_threshold = int(new_threshold)
                db.commit()
                st.success("Low-stock threshold updated.")
                st.rerun()

        st.divider()

        st.subheader("Manual Stock Adjustment")

        with st.form("stock_adjustment_form"):

            selected_label = st.selectbox(
                "Product",
                list(product_options.keys()),
                key="adjust_product"
            )

            product = next(
                p for p in products
                if p.id == product_options[selected_label]
            )

            movement_type = st.selectbox(
                "Adjustment Type",
                ["Stock In", "Stock Out", "Set Stock Level"]
            )

            quantity = st.number_input(
                "Quantity",
                min_value=0 if movement_type == "Set Stock Level" else 1,
                value=1,
                step=1
            )

            unit_cost = st.number_input(
                "Unit cost for new stock (€)",
                min_value=0.0,
                value=float(product.cost_price),
                step=0.50,
                format="%.2f",
                help="Used when adding stock. Existing stock keeps its existing cost layers."
            )

            notes = st.text_input("Reason / Notes")

            save_adjustment = st.form_submit_button("Save Stock Adjustment")

            if save_adjustment:

                try:
                    old_stock = product.stock_quantity

                    if movement_type == "Stock In":
                        difference = int(quantity)

                    elif movement_type == "Stock Out":
                        difference = -int(quantity)

                    else:
                        difference = int(quantity) - old_stock

                    if difference == 0:
                        st.info("No stock change was necessary.")

                    elif difference > 0:
                        receive_stock(
                            db,
                            product,
                            difference,
                            Decimal(str(unit_cost)),
                            source_type="Adjustment"
                        )

                    else:
                        consume_stock(
                            db,
                            product,
                            abs(difference),
                            settings.costing_method
                        )

                    if difference != 0:
                        db.add(
                            StockMovement(
                                business_id=BUSINESS_ID,
                                product_id=product.id,
                                movement_type=movement_type,
                                quantity_change=difference,
                                quantity_after=product.stock_quantity,
                                notes=notes.strip() or "Manual stock adjustment"
                            )
                        )

                        db.commit()
                        st.success("Stock adjustment saved.")
                        st.rerun()

                except Exception as error:
                    db.rollback()
                    st.error(f"Stock adjustment failed: {error}")

        st.divider()

        st.subheader("Current Inventory")

        st.dataframe(
            inventory.drop(columns=["ID"]),
            use_container_width=True,
            hide_index=True
        )

        st.divider()

        st.subheader("Stock Movement History")

        movements = db.query(StockMovement).filter_by(
            business_id=BUSINESS_ID
        ).order_by(
            StockMovement.created_at.desc()
        ).all()

        if movements:

            movement_types = sorted({
                m.movement_type for m in movements
            })

            filter_col1, filter_col2 = st.columns(2)

            selected_type = filter_col1.selectbox(
                "Movement type",
                ["All"] + movement_types
            )

            movement_search = filter_col2.text_input(
                "Search product or SKU"
            )

            movement_rows = []

            for movement in movements:

                if (
                    selected_type != "All"
                    and movement.movement_type != selected_type
                ):
                    continue

                product = movement.product

                if movement_search.strip():
                    term = movement_search.casefold()

                    if (
                        term not in product.name.casefold()
                        and term not in product.sku.casefold()
                    ):
                        continue

                movement_rows.append({
                    "Date": movement.created_at.strftime("%Y-%m-%d %H:%M"),
                    "SKU": product.sku,
                    "Product": product.name,
                    "Movement": movement.movement_type,
                    "Change": movement.quantity_change,
                    "Stock After": movement.quantity_after,
                    "Notes": movement.notes
                })

            st.dataframe(
                pd.DataFrame(movement_rows),
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No stock movements have been recorded.")
