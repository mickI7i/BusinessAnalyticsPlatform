
import streamlit as st
import pandas as pd

from database.connection import SessionLocal
from database.models import Product, StockMovement


BUSINESS_ID = 1


def show_inventory():

    st.title("Inventory Management")
    st.caption("Monitor stock levels and record stock movements.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).order_by(Product.name).all()

        if not products:
            st.info("Add products before managing inventory.")
            return

        inventory_data = []

        for p in products:
            inventory_data.append({
                "SKU": p.sku,
                "Product": p.name,
                "Category": p.category,
                "Stock": p.stock_quantity,
                "Cost Price": float(p.cost_price),
                "Stock Value": float(p.cost_price) * p.stock_quantity
            })

        inventory = pd.DataFrame(inventory_data)

        st.subheader("Stock Overview")

        col1, col2, col3 = st.columns(3)

        col1.metric("Products", len(inventory))

        col2.metric(
            "Total Units",
            int(inventory["Stock"].sum())
        )

        col3.metric(
            "Inventory Value",
            f"€{inventory['Stock Value'].sum():,.2f}"
        )

        st.divider()

        st.subheader("Update Stock")

        product_options = {
            f"{p.sku} - {p.name}": p.id
            for p in products
        }

        with st.form("stock_update_form"):

            selected = st.selectbox(
                "Select Product",
                list(product_options.keys())
            )

            movement_type = st.selectbox(
                "Movement Type",
                ["Stock In", "Stock Out", "Set Stock Level"]
            )

            quantity = st.number_input(
                "Quantity",
                min_value=0 if movement_type == "Set Stock Level" else 1,
                value=1,
                step=1
            )

            notes = st.text_input("Notes (optional)")

            submitted = st.form_submit_button("Save Stock Change")

            if submitted:

                product_id = product_options[selected]

                product = db.query(Product).filter_by(
                    id=product_id,
                    business_id=BUSINESS_ID
                ).first()

                old_stock = product.stock_quantity

                if movement_type == "Stock In":
                    new_stock = old_stock + quantity

                elif movement_type == "Stock Out":
                    new_stock = old_stock - quantity

                else:
                    new_stock = quantity

                if new_stock < 0:
                    st.error("Not enough stock available.")

                elif new_stock == old_stock:
                    st.info("The stock quantity has not changed.")

                else:
                    difference = new_stock - old_stock

                    product.stock_quantity = new_stock

                    movement = StockMovement(
                        business_id=BUSINESS_ID,
                        product_id=product.id,
                        movement_type=movement_type,
                        quantity_change=difference,
                        quantity_after=new_stock,
                        notes=notes.strip() or None
                    )

                    db.add(movement)
                    db.commit()

                    st.success("Stock change saved to SQL Server!")
                    st.rerun()

        st.divider()

        st.subheader("Current Inventory")

        st.dataframe(
            inventory,
            use_container_width=True,
            hide_index=True
        )

        st.divider()

        st.subheader("Low Stock Products")

        low_stock = inventory[
            inventory["Stock"] <= 5
        ]

        if low_stock.empty:
            st.success("No products currently have low stock.")

        else:
            st.warning("Some products have low stock.")

            st.dataframe(
                low_stock[["SKU", "Product", "Stock"]],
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

            movement_data = []

            for m in movements:
                movement_data.append({
                    "Date": m.created_at.strftime("%Y-%m-%d %H:%M"),
                    "SKU": m.product.sku,
                    "Product": m.product.name,
                    "Movement": m.movement_type,
                    "Change": m.quantity_change,
                    "New Stock": m.quantity_after,
                    "Notes": m.notes
                })

            st.dataframe(
                pd.DataFrame(movement_data),
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No stock movements have been recorded.")
