
import streamlit as st
import pandas as pd
import plotly.express as px

from datetime import date, timedelta

from database.connection import SessionLocal
from database.models import Sale, Expense, Product

from modules.inventory_costing import (
    ensure_opening_layer,
    inventory_valuation
)


BUSINESS_ID = 1


def show_dashboard():

    st.title("Business Overview")
    st.caption("A live overview of sales, inventory and financial performance.")

    with SessionLocal() as db:

        sales = db.query(Sale).filter_by(
            business_id=BUSINESS_ID
        ).all()

        expenses = db.query(Expense).filter_by(
            business_id=BUSINESS_ID
        ).all()

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).all()

        st.subheader("Reporting Period")

        period = st.selectbox(
            "Choose reporting period",
            ["All Time", "This Month", "Last Month", "Custom Range"]
        )

        today = date.today()
        start_date = None
        end_date = None

        if period == "This Month":
            start_date = today.replace(day=1)
            end_date = today

        elif period == "Last Month":
            last_day = today.replace(day=1) - timedelta(days=1)
            start_date = last_day.replace(day=1)
            end_date = last_day

        elif period == "Custom Range":

            col1, col2 = st.columns(2)

            start_date = col1.date_input(
                "Start date",
                value=today.replace(day=1),
                key="dashboard_start"
            )

            end_date = col2.date_input(
                "End date",
                value=today,
                key="dashboard_end"
            )

            if start_date > end_date:
                st.error("Start date cannot be after end date.")
                return

        if start_date and end_date:

            selected_sales = [
                sale for sale in sales
                if start_date <= sale.sale_date.date() <= end_date
            ]

            selected_expenses = [
                expense for expense in expenses
                if start_date <= expense.expense_date <= end_date
            ]

        else:
            selected_sales = sales
            selected_expenses = expenses

        revenue = sum(
            float(sale.subtotal) for sale in selected_sales
        )

        vat = sum(
            float(sale.vat_amount) for sale in selected_sales
        )

        cogs = sum(
            float(item.cost_price) * item.quantity
            for sale in selected_sales
            for item in sale.items
        )

        expense_total = sum(
            float(expense.amount)
            for expense in selected_expenses
        )

        gross_profit = revenue - cogs
        operating_result = gross_profit - expense_total

        inventory_value = 0.0

        for product in products:
            ensure_opening_layer(db, product)
            _, value = inventory_valuation(db, product)
            inventory_value += float(value)

        db.commit()

        transactions = len(selected_sales)

        units_sold = sum(
            item.quantity
            for sale in selected_sales
            for item in sale.items
        )

        average_sale = (
            revenue / transactions if transactions else 0
        )

        st.divider()

        col1, col2, col3, col4 = st.columns(4)

        col1.metric("Net Revenue", f"€{revenue:,.2f}")
        col2.metric("Transactions", transactions)
        col3.metric("Units Sold", units_sold)
        col4.metric("Average Sale", f"€{average_sale:,.2f}")

        col1, col2, col3, col4 = st.columns(4)

        col1.metric("COGS", f"€{cogs:,.2f}")
        col2.metric("Gross Profit", f"€{gross_profit:,.2f}")
        col3.metric("Expenses", f"€{expense_total:,.2f}")
        col4.metric("Operating Result", f"€{operating_result:,.2f}")

        col1, col2 = st.columns(2)

        col1.metric("VAT Collected", f"€{vat:,.2f}")
        col2.metric("Inventory Value", f"€{inventory_value:,.2f}")

        st.divider()

        st.subheader("Revenue and Profit Overview")

        if selected_sales:

            chart_rows = []

            for sale in selected_sales:

                sale_cogs = sum(
                    float(item.cost_price) * item.quantity
                    for item in sale.items
                )

                chart_rows.append({
                    "Date": sale.sale_date.date(),
                    "Revenue": float(sale.subtotal),
                    "COGS": sale_cogs,
                    "Gross Profit": float(sale.subtotal) - sale_cogs
                })

            chart_data = pd.DataFrame(chart_rows)

            chart_data = (
                chart_data.groupby("Date", as_index=False)[
                    ["Revenue", "COGS", "Gross Profit"]
                ].sum()
            )

            figure = px.line(
                chart_data,
                x="Date",
                y=["Revenue", "COGS", "Gross Profit"],
                markers=True,
                title="Daily Revenue and Gross Profit"
            )

            st.plotly_chart(
                figure,
                use_container_width=True
            )

            st.subheader("Recent Transactions")

            recent_rows = []

            for sale in sorted(
                selected_sales,
                key=lambda item: item.sale_date,
                reverse=True
            )[:10]:

                recent_rows.append({
                    "Sale ID": sale.id,
                    "Date": sale.sale_date.strftime("%Y-%m-%d %H:%M"),
                    "Subtotal": float(sale.subtotal),
                    "VAT": float(sale.vat_amount),
                    "Total": float(sale.total)
                })

            st.dataframe(
                pd.DataFrame(recent_rows),
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No sales were recorded in this reporting period.")
