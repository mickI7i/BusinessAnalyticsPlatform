
import streamlit as st
import pandas as pd
import plotly.express as px

from datetime import date, timedelta

from database.connection import SessionLocal
from database.models import Sale, Expense, Product


BUSINESS_ID = 1


def show_dashboard():

    st.title("Business Overview")
    st.caption("Monitor your sales, revenue and business performance.")

    with SessionLocal() as db:

        all_sales = db.query(Sale).filter_by(
            business_id=BUSINESS_ID
        ).all()

        all_expenses = db.query(Expense).filter_by(
            business_id=BUSINESS_ID
        ).all()

        products = db.query(Product).filter_by(
            business_id=BUSINESS_ID,
            is_active=True
        ).all()

        st.subheader("Reporting Period")

        period = st.selectbox(
            "Choose period",
            ["All Time", "This Month", "Last Month", "Custom Range"]
        )

        start_date = None
        end_date = None

        today = date.today()

        if period == "This Month":
            start_date = today.replace(day=1)
            end_date = today

        elif period == "Last Month":
            last_day_previous_month = today.replace(day=1) - timedelta(days=1)
            start_date = last_day_previous_month.replace(day=1)
            end_date = last_day_previous_month

        elif period == "Custom Range":

            col1, col2 = st.columns(2)

            start_date = col1.date_input(
                "Start date",
                value=today.replace(day=1)
            )

            end_date = col2.date_input(
                "End date",
                value=today
            )

            if start_date > end_date:
                st.error("Start date cannot be after end date.")
                return

        if start_date and end_date:

            selected_sales = [
                s for s in all_sales
                if start_date <= s.sale_date.date() <= end_date
            ]

            selected_expenses = [
                e for e in all_expenses
                if start_date <= e.expense_date <= end_date
            ]

        else:
            selected_sales = all_sales
            selected_expenses = all_expenses

        net_revenue = sum(
            float(s.subtotal) for s in selected_sales
        )

        total_expenses = sum(
            float(e.amount) for e in selected_expenses
        )

        transactions = len(selected_sales)

        units_sold = sum(
            item.quantity
            for sale in selected_sales
            for item in sale.items
        )

        average_sale = (
            net_revenue / transactions
            if transactions else 0
        )

        inventory_value = sum(
            float(p.cost_price) * p.stock_quantity
            for p in products
        )

        st.divider()

        col1, col2, col3, col4 = st.columns(4)

        col1.metric("Net Revenue", f"€{net_revenue:,.2f}")
        col2.metric("Transactions", transactions)
        col3.metric("Units Sold", units_sold)
        col4.metric("Average Sale", f"€{average_sale:,.2f}")

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Expenses",
            f"€{total_expenses:,.2f}"
        )

        col2.metric(
            "Inventory Value",
            f"€{inventory_value:,.2f}"
        )

        col3.metric(
            "Revenue After Expenses",
            f"€{net_revenue - total_expenses:,.2f}"
        )

        st.divider()

        st.subheader("Revenue Overview")

        if selected_sales:

            chart_data = pd.DataFrame([
                {
                    "Date": s.sale_date.date(),
                    "Revenue": float(s.subtotal)
                }
                for s in selected_sales
            ])

            chart_data = (
                chart_data.groupby("Date", as_index=False)["Revenue"]
                .sum()
                .sort_values("Date")
            )

            figure = px.line(
                chart_data,
                x="Date",
                y="Revenue",
                markers=True,
                title="Daily Net Revenue"
            )

            st.plotly_chart(
                figure,
                use_container_width=True
            )

            st.subheader("Recent Transactions")

            recent_data = []

            for s in sorted(
                selected_sales,
                key=lambda x: x.sale_date,
                reverse=True
            )[:10]:

                recent_data.append({
                    "Sale ID": s.id,
                    "Date": s.sale_date.strftime("%Y-%m-%d %H:%M"),
                    "Net Sales": float(s.subtotal),
                    "VAT": float(s.vat_amount),
                    "Total": float(s.total)
                })

            st.dataframe(
                pd.DataFrame(recent_data),
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info(
                "No sales recorded for this reporting period. "
                "Add a sale in the Sales module to see your analytics."
            )
