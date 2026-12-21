
from database import access
import streamlit as st
import pandas as pd
from decimal import Decimal

from database.connection import SessionLocal
from database.models import Product




def show_products():
    access.require("operate")

    st.title("Product Management")
    st.caption("Manage products, categories and pricing.")

    with SessionLocal() as db:

        st.subheader("Add a New Product")

        with st.form("new_product_form"):

            name = st.text_input("Product Name")
            sku = st.text_input("SKU / Product Code")

            category = st.selectbox(
                "Category",
                [
                    "Electronics",
                    "Accessories",
                    "Furniture",
                    "Clothing",
                    "Food",
                    "Other"
                ]
            )

            col1, col2 = st.columns(2)

            cost_price = col1.number_input(
                "Cost Price (€)",
                min_value=0.0,
                value=10.0,
                step=1.0
            )

            selling_price = col2.number_input(
                "Selling Price (€)",
                min_value=0.0,
                value=15.0,
                step=1.0
            )

            submitted = st.form_submit_button("Save Product")

            if submitted:

                if not name.strip() or not sku.strip():
                    st.error("Product name and SKU are required.")

                else:
                    existing = db.query(Product).filter_by(
                        business_id=access.require(),
                        sku=sku.strip()
                    ).first()

                    if existing:
                        st.error("This SKU already exists.")

                    else:
                        product = Product(
                            business_id=access.require(),
                            name=name.strip(),
                            sku=sku.strip(),
                            category=category,
                            cost_price=Decimal(str(cost_price)),
                            selling_price=Decimal(str(selling_price)),
                            stock_quantity=0,
                            low_stock_threshold=5
                        )

                        db.add(product)
                        db.commit()

                        st.success("Product saved to SQL Server!")

        st.divider()

        products = db.query(Product).filter_by(
            business_id=access.require(),
            is_active=True
        ).order_by(Product.id).all()

        st.subheader("Product Catalogue")

        if products:

            data = []

            for p in products:
                data.append({
                    "ID": p.id,
                    "SKU": p.sku,
                    "Product": p.name,
                    "Category": p.category,
                    "Cost Price": float(p.cost_price),
                    "Selling Price": float(p.selling_price),
                    "Profit per Unit": float(
                        p.selling_price - p.cost_price
                    ),
                    "Stock": p.stock_quantity
                })

            df = pd.DataFrame(data)

            col1, col2, col3 = st.columns(3)

            col1.metric("Total Products", len(df))

            col2.metric(
                "Average Selling Price",
                f"€{df['Selling Price'].mean():,.2f}"
            )

            col3.metric(
                "Average Profit per Unit",
                f"€{df['Profit per Unit'].mean():,.2f}"
            )

            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No products saved yet. Add your first product above.")
