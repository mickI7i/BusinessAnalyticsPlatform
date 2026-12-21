
from database import access
import streamlit as st
import pandas as pd
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import selectinload
from database.connection import SessionLocal
from database.models import Sale, Expense, SaleItem




def show_financial_reports():
    access.require("read")

    st.title("Financial Reports")
    st.caption("Monitor revenue, VAT, expenses and profitability.")

    with SessionLocal() as db:

        sales = db.query(Sale).options(selectinload(Sale.items)).filter_by(
            business_id=access.require()
        ).all()

        expenses = db.query(Expense).filter_by(
            business_id=access.require()
        ).order_by(Expense.expense_date.desc()).all()

        net_sales = sum(
            (s.subtotal for s in sales),
            Decimal("0.00")
        )

        vat_collected = sum(
            (s.vat_amount for s in sales),
            Decimal("0.00")
        )

        total_sales = sum(
            (s.total for s in sales),
            Decimal("0.00")
        )

        total_expenses = sum(
            (e.amount for e in expenses),
            Decimal("0.00")
        )

        cost_of_goods = sum(
            (
                item.cogs
                for sale in sales
                for item in sale.items
            ),
            Decimal("0.00")
        )

        gross_profit = net_sales - cost_of_goods

        operating_result = gross_profit - total_expenses

        st.subheader("Financial Overview")

        col1, col2 = st.columns(2)

        col1.metric(
            "Net Sales (excluding VAT)",
            f"€{net_sales:,.2f}"
        )

        col2.metric(
            "Sales (including VAT)",
            f"€{total_sales:,.2f}"
        )

        col3, col4 = st.columns(2)

        col3.metric(
            "VAT Collected",
            f"€{vat_collected:,.2f}"
        )

        col4.metric(
            "Total Expenses",
            f"€{total_expenses:,.2f}"
        )

        st.divider()

        st.subheader("Profitability")

        col1, col2 = st.columns(2)

        col1.metric(
            "Cost of Goods Sold",
            f"€{cost_of_goods:,.2f}"
        )

        col2.metric(
            "Gross Profit",
            f"€{gross_profit:,.2f}"
        )

        st.metric(
            "Operating Result",
            f"€{operating_result:,.2f}"
        )

        st.caption(
            "Operating result = net sales minus cost of goods sold "
            "minus recorded expenses. This is a simplified operating "
            "calculation, not a complete statutory profit statement."
        )

        st.divider()

        if access.allowed("operate"):
            st.subheader("Record a Business Expense")

            with st.form("new_expense_form"):

                description = st.text_input("Expense Description")

                col1, col2 = st.columns(2)

                amount = col1.number_input(
                    "Amount (€)",
                    min_value=0.01,
                    value=10.0,
                    step=1.0
                )

                category = col2.selectbox(
                    "Expense Category",
                    [
                        "Rent",
                        "Utilities",
                        "Salaries",
                        "Marketing",
                        "Transport",
                        "Equipment",
                        "Other"
                    ]
                )

                expense_date = st.date_input(
                    "Expense Date",
                    value=date.today()
                )

                submitted = st.form_submit_button("Save Expense")

                if submitted:

                    if not description.strip():
                        st.error("Please enter an expense description.")

                    else:
                        expense = Expense(
                            business_id=access.require(),
                            description=description.strip(),
                            category=category,
                            amount=Decimal(str(amount)),
                            expense_date=expense_date
                        )

                        db.add(expense)
                        db.commit()

                        st.success("Expense saved to SQL Server!")
                        st.rerun()

        st.divider()

        st.subheader("Sales Records")

        if sales:

            sales_data = []

            for s in sorted(
                sales,
                key=lambda x: x.sale_date,
                reverse=True
            ):
                sales_data.append({
                    "Sale ID": s.id,
                    "Date": s.sale_date.strftime("%Y-%m-%d %H:%M"),
                    "Subtotal": float(s.subtotal),
                    "VAT": float(s.vat_amount),
                    "Total": float(s.total)
                })

            st.dataframe(
                pd.DataFrame(sales_data),
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No sales have been recorded.")

        st.divider()

        st.subheader("Expense Records")

        if expenses:

            expense_data = [
                {
                    "Description": e.description,
                    "Category": e.category,
                    "Amount": float(e.amount),
                    "Date": e.expense_date
                }
                for e in expenses
            ]

            st.dataframe(
                pd.DataFrame(expense_data),
                use_container_width=True,
                hide_index=True
            )

        else:
            st.info("No expenses have been recorded.")
