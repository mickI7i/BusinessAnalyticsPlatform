
import streamlit as st
import pandas as pd
from decimal import Decimal
from datetime import datetime

from database.connection import SessionLocal
from database.models import (
    Product,
    Sale,
    SaleItem,
    StockMovement
)


BUSINESS_ID = 1


def show_sales():

    st.title("Sales Management")
    st.caption("Record sales and monitor transactions.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).order_by(Product.name).all()

        st.subheader("Record a New Sale")

        if not products:
            st.warning(
                "You need to add products in Products before recording a sale."
            )

        else:

            product_options = {
                f"{p.sku} - {p.name}": p.id
                for p in products
            }

            with st.form("new_sale_form"):

                selected = st.selectbox(
                    "Product",
                    list(product_options.keys())
                )

                product_id = product_options[selected]

                product = next(
                    p for p in products if p.id == product_id
                )

                st.caption(
                    f"Available stock: {product.stock_quantity} | "
                    f"Selling price: €{product.selling_price:,.2f}"
                )

                col1, col2 = st.columns(2)

                quantity = col1.number_input(
                    "Quantity",
                    min_value=1,
                    value=1,
                    step=1
                )

                vat_rate = col2.selectbox(
                    "VAT Rate (%)",
                    [0, 8, 18],
                    index=2
                )

                submitted = st.form_submit_button("Save Sale")

                if submitted:

                    if quantity > product.stock_quantity:
                        st.error("Not enough stock available.")

                    else:
                        subtotal = (
                            product.selling_price * quantity
                        )

                        vat_amount = (
                            subtotal * Decimal(str(vat_rate)) / 100
                        )

                        total = subtotal + vat_amount

                        sale = Sale(
                            business_id=BUSINESS_ID,
                            sale_date=datetime.now(),
                            subtotal=subtotal,
                            vat_amount=vat_amount,
                            total=total
                        )

                        db.add(sale)
                        db.flush()

                        item = SaleItem(
                            sale_id=sale.id,
                            product_id=product.id,
                            quantity=quantity,
                            unit_price=product.selling_price,
                            cost_price=product.cost_price,
                            vat_rate=Decimal(str(vat_rate)),
                            subtotal=subtotal,
                            vat_amount=vat_amount,
                            total=total
                        )

                        db.add(item)

                        # Reduce stock after a successful sale
                        product.stock_quantity -= quantity

                        movement = StockMovement(
                            business_id=BUSINESS_ID,
                            product_id=product.id,
                            movement_type="Sale",
                            quantity_change=-quantity,
                            quantity_after=product.stock_quantity,
                            notes=f"Sale #{sale.id}"
                        )

                        db.add(movement)
                        db.commit()

                        st.success(
                            f"Sale #{sale.id} saved successfully!"
                        )

                        st.rerun()

        st.divider()

        st.subheader("Transaction History")

        sales = db.query(Sale).filter_by(
            business_id=BUSINESS_ID
        ).order_by(Sale.sale_date.desc()).all()

        if sales:

            records = []

            for sale in sales:
                for item in sale.items:
                    records.append({
                        "Sale ID": sale.id,
                        "Date": sale.sale_date.strftime("%Y-%m-%d %H:%M"),
                        "Product": item.product.name,
                        "Quantity": item.quantity,
                        "Unit Price": float(item.unit_price),
                        "VAT": float(item.vat_rate),
                        "Subtotal": float(item.subtotal),
                        "VAT Amount": float(item.vat_amount),
                        "Total": float(item.total)
                    })

            df = pd.DataFrame(records)

            col1, col2, col3 = st.columns(3)

            col1.metric("Transactions", len(sales))

            col2.metric(
                "Net Sales",
                f"€{sum(float(s.subtotal) for s in sales):,.2f}"
            )

            col3.metric(
                "Total Revenue",
                f"€{sum(float(s.total) for s in sales):,.2f}"
            )

            st.dataframe(
                df,
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No sales have been recorded yet.")
