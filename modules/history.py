import pandas as pd
import streamlit as st

from datetime import date

from database.connection import SessionLocal
from database.models import (
    Purchase,
    PurchaseItem,
    StockMovement,
    Product,
)

from modules.app_settings import BUSINESS_ID, format_money


def show_history():

    st.title("Business History")
    st.caption(
        "Review purchase records and every recorded inventory movement."
    )

    with SessionLocal() as db:

        purchases = (
            db.query(Purchase)
            .filter_by(business_id=BUSINESS_ID)
            .order_by(Purchase.purchase_date.desc())
            .all()
        )

        movements = (
            db.query(StockMovement)
            .filter_by(business_id=BUSINESS_ID)
            .order_by(StockMovement.created_at.desc())
            .all()
        )

        products = (
            db.query(Product)
            .filter_by(business_id=BUSINESS_ID)
            .order_by(Product.name)
            .all()
        )

        preferences = None

        try:
            from modules.app_settings import get_preferences
            preferences = get_preferences(db, BUSINESS_ID)
        except Exception:
            preferences = {}

        if not preferences:
            preferences = {"currency_symbol": "€"}

        tab_purchases, tab_movements = st.tabs([
            "Purchase History",
            "Stock Movement History",
        ])

        # --------------------------------------------------
        # PURCHASE HISTORY
        # --------------------------------------------------

        with tab_purchases:

            st.subheader("Purchase history")

            total_purchase_value = sum(
                float(p.total_cost or 0)
                for p in purchases
            )

            total_purchase_units = sum(
                int(item.quantity or 0)
                for purchase in purchases
                for item in purchase.items
            )

            col1, col2, col3 = st.columns(3)

            col1.metric("Total purchases", len(purchases))
            col2.metric(
                "Total purchase value",
                format_money(total_purchase_value, preferences),
            )
            col3.metric("Units purchased", total_purchase_units)

            st.divider()

            if not purchases:
                st.info("No purchase records have been saved yet.")

            else:

                suppliers = sorted({
                    purchase.supplier_name
                    for purchase in purchases
                    if purchase.supplier_name
                })

                filter1, filter2, filter3 = st.columns([2, 1, 1])

                search = filter1.text_input(
                    "Search purchases",
                    placeholder="Purchase ID, supplier, SKU or product",
                    key="history_purchase_search",
                )

                supplier_filter = filter2.selectbox(
                    "Supplier",
                    ["All suppliers"] + suppliers,
                    key="history_supplier_filter",
                )

                date_filter = filter3.selectbox(
                    "Date range",
                    [
                        "All time",
                        "This month",
                        "Last month",
                        "This year",
                        "Custom range",
                    ],
                    key="history_purchase_period",
                )

                today = date.today()
                start_date = None
                end_date = today

                if date_filter == "This month":
                    start_date = today.replace(day=1)

                elif date_filter == "Last month":
                    last_day = today.replace(day=1)
                    from datetime import timedelta
                    last_day = last_day - timedelta(days=1)
                    start_date = last_day.replace(day=1)
                    end_date = last_day

                elif date_filter == "This year":
                    start_date = date(today.year, 1, 1)

                elif date_filter == "Custom range":

                    c1, c2 = st.columns(2)

                    start_date = c1.date_input(
                        "From",
                        value=today.replace(day=1),
                        key="history_purchase_from",
                    )

                    end_date = c2.date_input(
                        "To",
                        value=today,
                        key="history_purchase_to",
                    )

                if start_date and start_date > end_date:
                    st.error("The start date cannot be after the end date.")
                    return

                filtered_purchases = []

                for purchase in purchases:

                    purchase_day = purchase.purchase_date.date()

                    if start_date and not (
                        start_date <= purchase_day <= end_date
                    ):
                        continue

                    if (
                        supplier_filter != "All suppliers"
                        and purchase.supplier_name != supplier_filter
                    ):
                        continue

                    if search.strip():

                        term = search.strip().casefold()

                        matches_id = (
                            term.isdigit()
                            and purchase.id == int(term)
                        )

                        matches_supplier = (
                            term in (purchase.supplier_name or "").casefold()
                        )

                        matches_product = any(
                            (
                                term in item.product.name.casefold()
                                or term in item.product.sku.casefold()
                            )
                            for item in purchase.items
                            if item.product
                        )

                        if not (
                            matches_id
                            or matches_supplier
                            or matches_product
                        ):
                            continue

                    filtered_purchases.append(purchase)

                st.caption(
                    f"{len(filtered_purchases)} matching purchase records"
                )

                purchase_rows = []

                for purchase in filtered_purchases:

                    purchase_rows.append({
                        "Purchase ID": purchase.id,
                        "Date": purchase.purchase_date.strftime(
                            "%Y-%m-%d %H:%M"
                        ),
                        "Supplier": purchase.supplier_name,
                        "Products": len(purchase.items),
                        "Units": sum(
                            int(item.quantity)
                            for item in purchase.items
                        ),
                        "Total Cost": float(purchase.total_cost or 0),
                        "Notes": purchase.notes or "",
                    })

                if purchase_rows:

                    purchase_df = pd.DataFrame(purchase_rows)

                    st.dataframe(
                        purchase_df,
                        use_container_width=True,
                        hide_index=True,
                    )

                    st.download_button(
                        "Export purchase history CSV",
                        data=purchase_df.to_csv(
                            index=False
                        ).encode("utf-8-sig"),
                        file_name="purchase_history.csv",
                        mime="text/csv",
                        key="export_purchase_history",
                    )

                    st.divider()
                    st.subheader("Purchase details")

                    selected_id = st.selectbox(
                        "Select a purchase",
                        [
                            purchase.id
                            for purchase in filtered_purchases
                        ],
                        format_func=lambda value: f"Purchase #{value}",
                        key="history_selected_purchase",
                    )

                    selected_purchase = next(
                        purchase
                        for purchase in filtered_purchases
                        if purchase.id == selected_id
                    )

                    col1, col2, col3 = st.columns(3)

                    col1.metric(
                        "Purchase ID",
                        f"#{selected_purchase.id}",
                    )

                    col2.metric(
                        "Supplier",
                        selected_purchase.supplier_name,
                    )

                    col3.metric(
                        "Total cost",
                        format_money(
                            selected_purchase.total_cost,
                            preferences,
                        ),
                    )

                    st.write(
                        "**Purchase date:**",
                        selected_purchase.purchase_date.strftime(
                            "%Y-%m-%d %H:%M"
                        ),
                    )

                    if selected_purchase.notes:
                        st.write("**Notes:**", selected_purchase.notes)

                    detail_rows = []

                    for item in selected_purchase.items:

                        product = item.product

                        detail_rows.append({
                            "SKU": product.sku if product else "Unknown",
                            "Product": (
                                product.name if product else "Unknown product"
                            ),
                            "Quantity": item.quantity,
                            "Unit Cost": float(item.unit_cost),
                            "Total Cost": float(item.total_cost),
                        })

                    st.dataframe(
                        pd.DataFrame(detail_rows),
                        use_container_width=True,
                        hide_index=True,
                    )

                else:
                    st.info("No purchases match the selected filters.")

        # --------------------------------------------------
        # STOCK MOVEMENT HISTORY
        # --------------------------------------------------

        with tab_movements:

            st.subheader("Stock movement history")

            total_in = sum(
                max(int(m.quantity_change), 0)
                for m in movements
            )

            total_out = sum(
                abs(min(int(m.quantity_change), 0))
                for m in movements
            )

            col1, col2, col3 = st.columns(3)

            col1.metric("Recorded movements", len(movements))
            col2.metric("Units received", total_in)
            col3.metric("Units removed", total_out)

            st.divider()

            if not movements:
                st.info("No stock movements have been recorded yet.")

            else:

                movement_types = sorted({
                    movement.movement_type
                    for movement in movements
                    if movement.movement_type
                })

                filter1, filter2, filter3 = st.columns([2, 1, 1])

                movement_search = filter1.text_input(
                    "Search movements",
                    placeholder="Product, SKU, movement ID or notes",
                    key="history_movement_search",
                )

                type_filter = filter2.selectbox(
                    "Movement type",
                    ["All types"] + movement_types,
                    key="history_movement_type",
                )

                product_options = {
                    f"{product.sku} - {product.name}": product.id
                    for product in products
                }

                selected_product = filter3.selectbox(
                    "Product",
                    ["All products"] + list(product_options.keys()),
                    key="history_movement_product",
                )

                c1, c2 = st.columns(2)

                movement_start = c1.date_input(
                    "Movement from",
                    value=date.today().replace(day=1),
                    key="history_movement_from",
                )

                movement_end = c2.date_input(
                    "Movement to",
                    value=date.today(),
                    key="history_movement_to",
                )

                if movement_start > movement_end:
                    st.error("The start date cannot be after the end date.")
                    return

                filtered_movements = []

                for movement in movements:

                    movement_day = movement.created_at.date()

                    if not (
                        movement_start
                        <= movement_day
                        <= movement_end
                    ):
                        continue

                    if (
                        type_filter != "All types"
                        and movement.movement_type != type_filter
                    ):
                        continue

                    if selected_product != "All products":

                        selected_product_id = product_options[
                            selected_product
                        ]

                        if movement.product_id != selected_product_id:
                            continue

                    if movement_search.strip():

                        term = movement_search.strip().casefold()

                        product = movement.product

                        product_name = (
                            product.name.casefold()
                            if product else ""
                        )

                        product_sku = (
                            product.sku.casefold()
                            if product else ""
                        )

                        notes = (movement.notes or "").casefold()

                        matches_id = (
                            term.isdigit()
                            and movement.id == int(term)
                        )

                        if not (
                            matches_id
                            or term in product_name
                            or term in product_sku
                            or term in notes
                        ):
                            continue

                    filtered_movements.append(movement)

                st.caption(
                    f"{len(filtered_movements)} matching stock movements"
                )

                movement_rows = []

                for movement in filtered_movements:

                    product = movement.product

                    movement_rows.append({
                        "Movement ID": movement.id,
                        "Date": movement.created_at.strftime(
                            "%Y-%m-%d %H:%M"
                        ),
                        "Product": (
                            product.name if product else "Unknown product"
                        ),
                        "SKU": product.sku if product else "",
                        "Type": movement.movement_type,
                        "Quantity Change": movement.quantity_change,
                        "Stock After": movement.quantity_after,
                        "Notes": movement.notes or "",
                    })

                if movement_rows:

                    movement_df = pd.DataFrame(movement_rows)

                    st.dataframe(
                        movement_df,
                        use_container_width=True,
                        hide_index=True,
                    )

                    st.download_button(
                        "Export stock movement CSV",
                        data=movement_df.to_csv(
                            index=False
                        ).encode("utf-8-sig"),
                        file_name="stock_movement_history.csv",
                        mime="text/csv",
                        key="export_stock_history",
                    )

                else:
                    st.info(
                        "No stock movements match the selected filters."
                    )