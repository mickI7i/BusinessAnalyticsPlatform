
from database import access
from modules import ui
import streamlit as st

from datetime import datetime
from decimal import Decimal

from database.connection import SessionLocal
from modules.history import render_history
from database.models import (
    Product,
    Purchase,
    PurchaseItem,
)

from modules.inventory_costing import (
    money,
    post_stock,
)


def show_purchases(preferences=None):
    access.require("operate")

    sq = (preferences or {}).get("language") == "Albanian"
    symbol = (preferences or {}).get("currency_symbol", "€")
    ui.heading("Blerjet" if sq else "Purchases",
               "Regjistroni furnizimet dhe shikoni historikun e blerjeve." if sq else
               "Record deliveries from suppliers and review purchase history.")

    with SessionLocal() as db:

        products = db.query(Product).filter_by(
            business_id=access.require(),
            is_active=True
        ).order_by(Product.name).all()

        if not products:
            st.warning("Open Products to add your first item before recording a purchase.")
            return

        product_options = {
            f"{p.sku} - {p.name}": p.id for p in products
        }

        st.subheader("Blerje e re" if sq else "New purchase")

        with st.form("purchase_form"):

            left, right = st.columns(2)
            supplier = left.text_input("Furnizuesi" if sq else "Supplier name")

            selected_label = right.selectbox(
                "Produkti" if sq else "Product",
                list(product_options.keys())
            )

            product = next(
                p for p in products
                if p.id == product_options[selected_label]
            )

            col1, col2 = st.columns(2)

            quantity = col1.number_input(
                "Sasia e blerë" if sq else "Quantity purchased",
                min_value=1,
                value=1,
                step=1
            )

            unit_cost = col2.number_input(
                f"Kostoja e blerjes për njësi ({symbol})" if sq else f"Purchase Cost per Unit ({symbol})",
                min_value=0.0,
                value=float(product.cost_price),
                step=0.50,
                format="%.2f"
            )

            notes = st.text_input("Shënime (opsionale)" if sq else "Notes (optional)")

            submitted = st.form_submit_button(
                "Ruaj blerjen" if sq else "Save Purchase",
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
                            business_id=access.require(),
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

                        post_stock(
                            db, access.require(), product, "Purchase", quantity,
                            unit_cost=unit_cost_decimal, source_id=purchase.id,
                            notes=supplier.strip(),
                        )

                        db.commit()

                        ui.confirmed(
                            f"Blerja nr. {purchase.id} u ruajt. Sasia e shtuar në stok · {quantity}" if sq else
                            f"Purchase #{purchase.id} saved. "
                            f"{quantity} units added to stock."
                        )

                    except Exception as error:
                        db.rollback()
                        st.error(f"Purchase was not saved: {error}")

        st.divider()
        render_history(db, access.require(), "Purchases", preferences, embedded=True)
