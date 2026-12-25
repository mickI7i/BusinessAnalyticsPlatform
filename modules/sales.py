
from database import access
from modules import ui
import streamlit as st
import pandas as pd

from decimal import Decimal
from datetime import datetime

from database.connection import SessionLocal
from modules.app_settings import get_preferences
from modules.history import render_history
from database.models import (
    Product,
    Sale,
    SaleItem,
)

from modules.inventory_costing import (
    money,
    post_stock,
    line_vat_amount,
    get_inventory_settings,
)


def show_sales(preferences=None):
    access.require("operate")

    sq = (preferences or {}).get("language") == "Albanian"
    symbol = (preferences or {}).get("currency_symbol", "€")
    ui.heading("Shitjet" if sq else "Sales",
               "Regjistroni shitje, kontrolloni stokun dhe shikoni transaksionet e mëparshme." if sq else
               "Build a sale, check available stock and review previous transactions.")

    with SessionLocal() as db:

        settings = get_inventory_settings(db, access.require(), create=False)

        st.caption(("Metoda e kostos" if sq else "Inventory costing") + f" · {settings.costing_method}")

        products = db.query(Product).filter_by(
            business_id=access.require(),
            is_active=True
        ).order_by(Product.name).all()

        product_map = {p.id: p for p in products}

        st.subheader("Shitje e re" if sq else "New sale")

        if not products:
            st.warning("Open Products to add your first item, then record a purchase to bring it into stock.")
        else:

            product_options = {
                f"{p.sku} - {p.name} (Stock: {p.stock_quantity})": p.id
                for p in products
            }

            if "sales_cart" not in st.session_state:
                st.session_state.sales_cart = []

            with st.container(border=True):
                col1, col2, col3 = st.columns([2.5, 1.2, 1])

                with col1:
                    selected_label = st.selectbox(
                        "Produkti" if sq else "Product",
                        list(product_options.keys()),
                        key="sales_product_select"
                    )

                selected_product_id = product_options[selected_label]
                selected_product = product_map[selected_product_id]

                with col2:
                    quantity = st.number_input(
                        "Sasia" if sq else "Quantity",
                        min_value=1,
                        value=1,
                        step=1,
                        key="sales_quantity"
                    )

                with col3:
                    if preferences is None:
                        preferences = get_preferences(db, access.require())
                    vat_options = [0, 8 , 18]

                    default_vat = int (
                        preferences.get("default_vat_rate", 18)
                    )
                    vat_rate = st.selectbox(
                        "Norma e TVSH-së (%)" if sq else "VAT Rate (%)",
                        vat_options,
                        index=vat_options.index(
                            default_vat if default_vat in vat_options else 18
                        ),
                        key="sales_vat"
                    )


                st.caption(
                    ("Çmimi për njësi" if sq else "Selling price per unit") +
                    f" · {symbol}{selected_product.selling_price:,.2f}"
                )

                if st.button("Shto produkt" if sq else "Add Product to Sale", icon=":material/add_shopping_cart:", type="primary"):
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

            if not st.session_state.sales_cart:
                st.caption("Shporta është bosh." if sq else "Your cart is empty. Add an item to review the total before posting.")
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

                    line_vat = line_vat_amount(line_subtotal, item["vat_rate"])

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
                    width="stretch",
                    hide_index=True
                )

                total = subtotal + vat_total

                col1, col2, col3 = st.columns(3)
                col1.metric("Subtotal", f"{symbol}{money(subtotal):,.2f}")
                col2.metric("VAT", f"{symbol}{money(vat_total):,.2f}")
                col3.metric("Total", f"{symbol}{money(total):,.2f}")

                col1, col2 = st.columns(2)

                if col1.button("Përfundo shitjen" if sq else "Complete Sale", type="primary"):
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
                            business_id=access.require(),
                            sale_date=datetime.now(),
                            subtotal=money(subtotal),
                            vat_amount=money(vat_total),
                            total=money(total)
                        )

                        db.add(sale)
                        db.flush()

                        for line_number, item in enumerate(st.session_state.sales_cart, 1):
                            product = product_map[item["product_id"]]
                            qty = item["quantity"]

                            line_cost, actual_unit_cost = post_stock(
                                db, access.require(), product, "Sale", qty,
                                method=settings.costing_method, source_id=sale.id,
                                line_number=line_number,
                            )

                            line_subtotal = (
                                Decimal(product.selling_price) * qty
                            )

                            line_vat = line_vat_amount(line_subtotal, item["vat_rate"])

                            line_total = line_subtotal + line_vat

                            db.add(
                                SaleItem(
                                    sale_id=sale.id,
                                    product_id=product.id,
                                    quantity=qty,
                                    unit_price=money(product.selling_price),
                                    cost_price=actual_unit_cost,
                                    line_cost=line_cost,
                                    vat_rate=Decimal(str(item["vat_rate"])),
                                    subtotal=money(line_subtotal),
                                    vat_amount=money(line_vat),
                                    total=money(line_total)
                                )
                            )

                        db.commit()

                        st.session_state.sales_cart = []

                        ui.confirmed(
                            f"Shitja nr. {sale.id} u ruajt." if sq else f"Sale #{sale.id} completed and saved."
                        )

                    except Exception as error:
                        db.rollback()
                        st.error(f"Sale was not saved: {error}")

                if col2.button("Pastro shportën" if sq else "Clear Sale"):
                    st.session_state.sales_cart = []
                    st.rerun()

        st.divider()
        render_history(db, access.require(), "Sales", preferences, embedded=True)
