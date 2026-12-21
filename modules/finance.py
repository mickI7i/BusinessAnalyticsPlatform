
from database import access
from modules import ui
import streamlit as st
import pandas as pd
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import selectinload
from database.connection import SessionLocal
from database.models import Sale, Expense, SaleItem




def show_financial_reports(preferences=None):
    access.require("read")

    sq = (preferences or {}).get("language") == "Albanian"
    ui.heading("Raportet financiare" if sq else "Financial reports",
               "Të gjitha shitjet, tatimet, shpenzimet dhe rezultatet e regjistruara." if sq else
               "All recorded sales, tax, expenses and results.")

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

        symbol = (preferences or {}).get("currency_symbol", "€")
        st.subheader("Përmbledhje financiare" if sq else "Financial overview")
        with st.container(key="primary_stats"):
            columns = st.columns(4)
            for col, (label, amount, tone, icon) in zip(columns, [
                ("Shitjet pa TVSH" if sq else "Net Sales (excluding VAT)", net_sales, "revenue", "payments"),
                ("Fitimi bruto" if sq else "Gross Profit", gross_profit, "profit", "show_chart"),
                ("Shpenzimet" if sq else "Total Expenses", total_expenses, "cost", "receipt_long"),
                ("Rezultati operativ" if sq else "Operating Result", operating_result, "profit", "account_balance_wallet")
            ]):
                ui.metric(col, label, f"{symbol}{amount:,.2f}", "loss" if amount < 0 else tone, icon)
        with st.container(key="secondary_stats"):
            sales_col, tax_col, cost_col = st.columns(3)
            sales_col.metric("Shitjet me TVSH" if sq else "Sales (including VAT)", f"{symbol}{total_sales:,.2f}")
            tax_col.metric("TVSH e arkëtuar" if sq else "VAT Collected", f"{symbol}{vat_collected:,.2f}")
            cost_col.metric("Kostoja e shitjeve" if sq else "Cost of Goods Sold", f"{symbol}{cost_of_goods:,.2f}")

        st.caption(
            "Operating result = net sales minus cost of goods sold "
            "minus recorded expenses. This is a simplified operating "
            "calculation, not a complete statutory profit statement."
        )

        if access.allowed("operate"):
            with st.expander("Shto shpenzim" if sq else "Record a business expense",
                             icon=":material/add_circle:"), st.form("new_expense_form"):

                description = st.text_input("Përshkrimi i shpenzimit" if sq else "Expense description")

                col1, col2 = st.columns(2)

                amount = col1.number_input(
                    f"Shuma ({symbol})" if sq else f"Amount ({symbol})",
                    min_value=0.01,
                    value=10.0,
                    step=1.0
                )

                category = col2.selectbox(
                    "Kategoria" if sq else "Expense category",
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
                    "Data e shpenzimit" if sq else "Expense date",
                    value=date.today()
                )

                submitted = st.form_submit_button("Ruaj shpenzimin" if sq else "Save Expense", type="primary")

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

                        ui.confirmed("Shpenzimi u regjistrua." if sq else "Expense recorded.")

        st.divider()

        sales_tab, expenses_tab = st.tabs(["Shitjet", "Shpenzimet"] if sq else ["Sales records", "Expense records"])
        with sales_tab:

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
                    column_config=ui.money_columns("Subtotal", "VAT", "Total"),
                    width="stretch",
                    hide_index=True
                )

            else:
                st.info("No sales have been recorded.")

        with expenses_tab:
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
                    column_config=ui.money_columns("Amount"),
                    width="stretch",
                    hide_index=True
                )

            else:
                st.info("No expenses have been recorded.")
