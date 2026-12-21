
from database import access
import streamlit as st
import pandas as pd

from decimal import Decimal

from database.connection import SessionLocal
from modules.history import render_history
from database.models import Product

from modules.inventory_costing import (
    money,
    post_stock,
    get_inventory_settings,
    set_costing_method,
    inventory_previews,
)


def show_inventory():
    access.require("operate")

    st.title("Inventory Management")
    st.caption("Manage stock, valuation methods and stock movements.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=access.require(),
            is_active=True
        ).order_by(Product.name).all()

        if not products:
            st.info("Add products before managing inventory.")
            return

        settings = get_inventory_settings(db, access.require(), create=False)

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
                    access.require(),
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

        previews = inventory_previews(db, access.require(), products)
        inventory_rows = []

        for product in products:
            quantity, value = product.stock_quantity, previews[product.id]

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
                min_value=0,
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
                    before = product.stock_quantity
                    post_stock(
                        db, access.require(), product, movement_type, quantity,
                        unit_cost=Decimal(str(unit_cost)), notes=notes.strip(),
                        method=settings.costing_method,
                    )
                    if product.stock_quantity == before:
                        st.info("No stock change was necessary.")
                    else:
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
        render_history(db, access.require(), "Movements", None, embedded=True)
