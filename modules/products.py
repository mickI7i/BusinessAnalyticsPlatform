
from database import access
from modules import ui
import streamlit as st
import pandas as pd
from decimal import Decimal

from database.connection import SessionLocal
from database.models import Product




def show_products(preferences=None):
    access.require("operate")

    sq = (preferences or {}).get("language") == "Albanian"
    symbol = (preferences or {}).get("currency_symbol", "€")
    ui.heading("Produktet" if sq else "Products",
               "Menaxhoni katalogun, çmimet dhe fitimin për njësi." if sq else
               "Manage your catalogue, prices and unit margins.")

    with SessionLocal() as db:

        with st.expander("Shto produkt" if sq else "Add a product", icon=":material/add_box:"), st.form("new_product_form"):

            left, right = st.columns(2)
            name = left.text_input("Emri i produktit" if sq else "Product name")
            sku = right.text_input("SKU / Kodi" if sq else "SKU / product code")

            category = st.selectbox(
                "Kategoria" if sq else "Category",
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
                f"Çmimi i kostos ({symbol})" if sq else f"Cost Price ({symbol})",
                min_value=0.0,
                value=10.0,
                step=1.0
            )

            selling_price = col2.number_input(
                f"Çmimi i shitjes ({symbol})" if sq else f"Selling Price ({symbol})",
                min_value=0.0,
                value=15.0,
                step=1.0
            )

            submitted = st.form_submit_button("Ruaj produktin" if sq else "Save Product", type="primary")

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

                        st.success("Product saved. Record a purchase to add stock.")

        st.divider()

        products = db.query(Product).filter_by(
            business_id=access.require(),
            is_active=True
        ).order_by(Product.id).all()

        st.subheader("Katalogu i produkteve" if sq else "Product catalogue")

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

            col1.metric("Numri i produkteve" if sq else "Total Products", len(df))

            col2.metric(
                "Çmimi mesatar i shitjes" if sq else "Average Selling Price",
                f"{symbol}{df['Selling Price'].mean():,.2f}"
            )

            col3.metric(
                "Fitimi mesatar për njësi" if sq else "Average Profit per Unit",
                f"{symbol}{df['Profit per Unit'].mean():,.2f}"
            )

            query = st.text_input("Kërko produktin ose kodin" if sq else "Search by name or SKU",
                                  icon=":material/search:")
            matches = df["Product"].str.contains(query, case=False, regex=False) | df["SKU"].str.contains(
                query, case=False, regex=False)
            if not matches.any():
                st.info("Nuk ka rezultate." if sq else "No matching products. Try a different name or SKU.")
            st.dataframe(
                df.loc[matches],
                column_config=ui.money_columns("Cost Price", "Selling Price", "Profit per Unit"),
                width="stretch",
                hide_index=True
            )

        else:
            st.info("No products saved yet. Add your first product above.")
