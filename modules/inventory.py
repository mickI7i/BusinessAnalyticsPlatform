
from database import access
from modules import ui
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


def show_inventory(preferences=None):
    access.require("operate")

    sq = (preferences or {}).get("language") == "Albanian"
    symbol = (preferences or {}).get("currency_symbol", "€")
    ui.heading("Inventari" if sq else "Inventory",
               "Kontrolloni stokun, caktoni pragjet dhe regjistroni ndryshimet." if sq else
               "Review stock, set alerts and record adjustments.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=access.require(),
            is_active=True
        ).order_by(Product.name).all()

        if not products:
            st.info("Add products before managing inventory.")
            return

        settings = get_inventory_settings(db, access.require(), create=False)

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
        col1.metric("Produkte aktive" if sq else "Active Products", len(products))
        col2.metric("Njësi në stok" if sq else "Units in Stock", total_units)
        col3.metric("Vlera e inventarit" if sq else "Inventory Value", f"{symbol}{total_value:,.2f}")

        if low_count:
            ui.low_stock_notice(low_count, sq)
        else:
            st.success("All products are above their low-stock thresholds.")

        levels, adjustments, thresholds, costing = st.tabs(
            ["Stoku", "Rregullime", "Pragjet", "Kostoja"] if sq else
            ["Current stock", "Adjust stock", "Stock alerts", "Costing method"])
        with levels:
            st.dataframe(
                inventory.drop(columns=["ID"]),
                column_config=ui.money_columns("Average / Listed Cost", "Inventory Value"),
                width="stretch",
                hide_index=True
            )

        with costing:
            methods = ["FIFO", "LIFO", "Weighted Average"]

            selected_method = st.selectbox(
                "Zgjidhni metodën e llogaritjes së kostos" if sq else "Choose how inventory costs are calculated",
                methods,
                index=methods.index(settings.costing_method)
            )

            if st.button("Ruaj metodën" if sq else "Save Costing Method", type="primary"):
                try:
                    set_costing_method(
                        db,
                        access.require(),
                        selected_method
                    )
                    db.commit()
                    ui.confirmed(
                        f"Costing method saved: {selected_method}"
                    )
                except Exception as error:
                    db.rollback()
                    st.error(f"Could not update costing method: {error}")

            st.caption(
                "Changing the method affects future stock consumption. "
                "It does not rewrite the cost of completed historical sales."
            )

        with thresholds:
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
                    width="stretch",
                    hide_index=True
                )
            else:
                st.info("No products currently need restocking.")

            product_options = {
                f"{p.sku} - {p.name}": p.id for p in products
            }

            with st.form("threshold_form"):

                threshold_label = st.selectbox(
                    "Produkti" if sq else "Product",
                    list(product_options.keys())
                )

                threshold_product = next(
                    p for p in products
                    if p.id == product_options[threshold_label]
                )

                new_threshold = st.number_input(
                    "Pragu i njoftimit për stok të ulët" if sq else "Alert when stock is at or below",
                    min_value=0,
                    max_value=1000000,
                    value=int(threshold_product.low_stock_threshold),
                    step=1
                )

                save_threshold = st.form_submit_button("Ruaj pragun" if sq else "Save Threshold", type="primary")

                if save_threshold:
                    threshold_product.low_stock_threshold = int(new_threshold)
                    db.commit()
                    ui.confirmed("Pragu u ruajt." if sq else "Low-stock threshold updated.")

        with adjustments:
            with st.form("stock_adjustment_form"):

                selected_label = st.selectbox(
                    "Produkti" if sq else "Product",
                    list(product_options.keys()),
                    key="adjust_product"
                )

                product = next(
                    p for p in products
                    if p.id == product_options[selected_label]
                )

                left, right = st.columns(2)
                movement_type = left.selectbox(
                    "Lloji i ndryshimit" if sq else "Adjustment Type",
                    ["Stock In", "Stock Out", "Set Stock Level"]
                )

                quantity = right.number_input(
                    "Sasia" if sq else "Quantity",
                    min_value=0,
                    value=1,
                    step=1
                )

                unit_cost = st.number_input(
                    f"Kostoja për njësi të re ({symbol})" if sq else f"Unit cost for new stock ({symbol})",
                    min_value=0.0,
                    value=float(product.cost_price),
                    step=0.50,
                    format="%.2f",
                    help="Used when adding stock. Existing stock keeps its existing cost layers."
                )

                notes = st.text_input("Arsyeja / Shënime" if sq else "Reason / Notes")

                save_adjustment = st.form_submit_button("Ruaj ndryshimin" if sq else "Save Stock Adjustment", type="primary")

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
                            ui.confirmed("Stoku u përditësua." if sq else "Stock adjustment saved.")

                    except Exception as error:
                        db.rollback()
                        st.error(f"Stock adjustment failed: {error}")

        st.divider()
        render_history(db, access.require(), "Movements", preferences, embedded=True)
