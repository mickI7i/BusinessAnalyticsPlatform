
import streamlit as st
import pandas as pd

from datetime import datetime
from decimal import Decimal

from database.connection import SessionLocal
from database.models import (
    Product,
    Purchase,
    PurchaseItem,
    StockMovement,
)

from modules.inventory_costing import (
    money,
    receive_stock,
)


BUSINESS_ID = 1


def show_purchases():

    st.title("Purchases & Suppliers")
    st.caption("Record supplier purchases and automatically update inventory.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).order_by(Product.name).all()

        if not products:
            st.warning("Add products before recording purchases.")
            return

        product_options = {
            f"{p.sku} - {p.name}": p.id for p in products
        }

        st.subheader("Record a Purchase")

        with st.form("purchase_form"):

            supplier = st.text_input("Supplier Name")

            selected_label = st.selectbox(
                "Product",
                list(product_options.keys())
            )

            product = next(
                p for p in products
                if p.id == product_options[selected_label]
            )

            col1, col2 = st.columns(2)

            quantity = col1.number_input(
                "Quantity Purchased",
                min_value=1,
                value=1,
                step=1
            )

            unit_cost = col2.number_input(
                "Purchase Cost per Unit (€)",
                min_value=0.0,
                value=float(product.cost_price),
                step=0.50,
                format="%.2f"
            )

            notes = st.text_input("Notes (optional)")

            submitted = st.form_submit_button(
                "Save Purchase",
                type="primary"
            )

            if submitted:

                if not supplier.strip():
                    st.error("Enter the supplier name.")
                else:
                    try:
                        quantity = int(quantity)
                        unit_cost_decimal = Decimal(str(unit_cost))
                        total_cost = money(
                            unit_cost_decimal * quantity
                        )

                        purchase = Purchase(
                            business_id=BUSINESS_ID,
                            supplier_name=supplier.strip(),
                            purchase_date=datetime.now(),
                            total_cost=total_cost,
                            notes=notes.strip() or None
                        )

                        db.add(purchase)
                        db.flush()

                        db.add(
                            PurchaseItem(
                                purchase_id=purchase.id,
                                product_id=product.id,
                                quantity=quantity,
                                unit_cost=unit_cost_decimal,
                                total_cost=total_cost
                            )
                        )

                        receive_stock(
                            db,
                            product,
                            quantity,
                            unit_cost_decimal,
                            source_type="Purchase",
                            source_id=purchase.id
                        )

                        db.add(
                            StockMovement(
                                business_id=BUSINESS_ID,
                                product_id=product.id,
                                movement_type="Purchase",
                                quantity_change=quantity,
                                quantity_after=product.stock_quantity,
                                notes=f"Purchase #{purchase.id} from {supplier.strip()}"
                            )
                        )

                        db.commit()

                        st.success(
                            f"Purchase #{purchase.id} saved. "
                            f"{quantity} units added to stock."
                        )
                        st.rerun()

                    except Exception as error:
                        db.rollback()
                        st.error(f"Purchase was not saved: {error}")

        st.divider()

        st.subheader("Purchase History")

        purchases = db.query(Purchase).filter_by(
            business_id=BUSINESS_ID
        ).order_by(
            Purchase.purchase_date.desc()
        ).all()

        if purchases:

            rows = []

            for purchase in purchases:
                rows.append({
                    "Purchase ID": purchase.id,
                    "Date": purchase.purchase_date.strftime("%Y-%m-%d %H:%M"),
                    "Supplier": purchase.supplier_name,
                    "Products": len(purchase.items),
                    "Units": sum(i.quantity for i in purchase.items),
                    "Total Cost": float(purchase.total_cost),
                    "Notes": purchase.notes
                })

            st.dataframe(
                pd.DataFrame(rows),
                use_container_width=True,
                hide_index=True
            )

            selected_id = st.selectbox(
                "View purchase details",
                [p.id for p in purchases],
                format_func=lambda value: f"Purchase #{value}"
            )

            selected = next(
                p for p in purchases if p.id == selected_id
            )

            with st.expander(f"Purchase #{selected.id} details"):
                st.write(f"**Supplier:** {selected.supplier_name}")

                details = [
                    {
                        "Product": item.product.name,
                        "Quantity": item.quantity,
                        "Unit Cost": float(item.unit_cost),
                        "Total": float(item.total_cost)
                    }
                    for item in selected.items
                ]

                st.dataframe(
                    pd.DataFrame(details),
                    use_container_width=True,
                    hide_index=True
                )

        else:
            st.info("No purchases have been recorded yet.")
