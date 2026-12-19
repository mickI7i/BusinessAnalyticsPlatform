
"""Modern business dashboard with saved chart preferences."""
from __future__ import annotations

from datetime import date, timedelta
from html import escape

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st
import streamlit.components.v1 as components

from database.connection import SessionLocal
from database.models import Sale, Expense, Product
from modules.app_settings import get_preferences, save_preferences

BUSINESS_ID = 1

CHART_OPTIONS = [
    "Revenue trend",
    "Monthly profit",
    "Top products",
    "Revenue by category",
    "Expenses by category",
    "Sales by weekday",
    "VAT breakdown",
    "Inventory levels",
]


def _number(value):
    return float(value or 0)


def _money(value):
    return f"€{value:,.2f}"


def _make_charts(sales, expenses, products):
    monthly = {}
    product_totals = {}
    category_totals = {}
    vat_totals = {}
    weekday_totals = {
        day: 0.0 for day in [
            "Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday"
        ]
    }

    for sale in sales:
        month = sale.sale_date.strftime("%Y-%m")

        bucket = monthly.setdefault(
            month,
            {"Revenue": 0.0, "COGS": 0.0, "Gross Profit": 0.0}
        )

        revenue = _number(sale.subtotal)
        cogs = 0.0

        weekday_totals[sale.sale_date.strftime("%A")] += revenue

        for item in sale.items:
            item_cogs = _number(item.cost_price) * int(item.quantity)
            cogs += item_cogs

            product_name = (
                item.product.name
                if item.product else f"Product {item.product_id}"
            )

            product_totals.setdefault(
                product_name,
                {"Product": product_name, "Revenue": 0.0, "Units": 0}
            )

            product_totals[product_name]["Revenue"] += _number(item.subtotal)
            product_totals[product_name]["Units"] += int(item.quantity)

            category = (
                item.product.category
                if item.product and item.product.category
                else "Uncategorised"
            )

            category_totals[category] = (
                category_totals.get(category, 0.0)
                + _number(item.subtotal)
            )

            vat_rate = f"{_number(item.vat_rate):g}%"
            vat_totals[vat_rate] = (
                vat_totals.get(vat_rate, 0.0)
                + _number(item.vat_amount)
            )

        bucket["Revenue"] += revenue
        bucket["COGS"] += cogs
        bucket["Gross Profit"] += revenue - cogs

    monthly_df = pd.DataFrame([
        {"Month": month, **values}
        for month, values in sorted(monthly.items())
    ])

    products_df = pd.DataFrame(list(product_totals.values()))

    categories_df = pd.DataFrame([
        {"Category": key, "Revenue": value}
        for key, value in category_totals.items()
    ])

    vat_df = pd.DataFrame([
        {"VAT rate": key, "VAT collected": value}
        for key, value in vat_totals.items()
    ])

    weekdays_df = pd.DataFrame([
        {"Weekday": key, "Revenue": value}
        for key, value in weekday_totals.items()
    ])

    expense_totals = {}

    for expense in expenses:
        category = expense.category or "Other"
        expense_totals[category] = (
            expense_totals.get(category, 0.0)
            + _number(expense.amount)
        )

    expenses_df = pd.DataFrame([
        {"Category": key, "Expenses": value}
        for key, value in expense_totals.items()
    ])

    inventory_df = pd.DataFrame([
        {
            "Product": product.name,
            "Stock": int(product.stock_quantity),
            "Status": (
                "Low stock"
                if int(product.stock_quantity)
                <= int(product.low_stock_threshold or 0)
                else "Healthy"
            ),
        }
        for product in products
    ])

    charts = {}

    if not monthly_df.empty:
        revenue_chart = px.area(
            monthly_df,
            x="Month",
            y="Revenue",
            markers=True,
            title="Revenue over time",
            template="plotly_white",
        )

        revenue_chart.update_traces(
            line=dict(width=3),
            fill="tozeroy",
        )

        charts["Revenue trend"] = revenue_chart

        charts["Monthly profit"] = px.bar(
            monthly_df,
            x="Month",
            y=["Revenue", "COGS", "Gross Profit"],
            barmode="group",
            title="Monthly financial performance",
            template="plotly_white",
        )

    if not products_df.empty:
        charts["Top products"] = px.bar(
            products_df.nlargest(10, "Revenue").sort_values("Revenue"),
            x="Revenue",
            y="Product",
            orientation="h",
            title="Top products by revenue",
            hover_data=["Units"],
            template="plotly_white",
        )

    if not categories_df.empty:
        charts["Revenue by category"] = px.pie(
            categories_df,
            names="Category",
            values="Revenue",
            hole=0.55,
            title="Revenue by category",
            template="plotly_white",
        )

    if not expenses_df.empty:
        charts["Expenses by category"] = px.pie(
            expenses_df,
            names="Category",
            values="Expenses",
            hole=0.55,
            title="Expenses by category",
            template="plotly_white",
        )

    if sales:
        charts["Sales by weekday"] = px.bar(
            weekdays_df,
            x="Weekday",
            y="Revenue",
            title="Sales by weekday",
            category_orders={
                "Weekday": list(weekday_totals.keys())
            },
            template="plotly_white",
        )

    if not vat_df.empty:
        charts["VAT breakdown"] = px.bar(
            vat_df,
            x="VAT rate",
            y="VAT collected",
            title="VAT collected by rate",
            template="plotly_white",
        )

    if not inventory_df.empty:
        charts["Inventory levels"] = px.bar(
            inventory_df.sort_values("Stock"),
            x="Stock",
            y="Product",
            orientation="h",
            color="Status",
            title="Current inventory levels",
            template="plotly_white",
        )

    for figure in charts.values():
        figure.update_layout(
            height=350,
            margin=dict(l=15, r=15, t=55, b=20),
            font=dict(family="Arial, sans-serif", size=12),
            legend_title_text="",
            hoverlabel=dict(
                bgcolor="white",
                font_size=13,
            ),
        )

    return charts


def _render_carousel(charts):
    if not charts:
        st.info("There are no charts available for this period.")
        return

    fragments = []

    for index, (name, figure) in enumerate(charts.items()):
        chart_html = pio.to_html(
            figure,
            full_html=False,
            include_plotlyjs="cdn" if index == 0 else False,
            config={
                "displayModeBar": True,
                "responsive": True,
            },
        )

        fragments.append(
            '<section class="chart-card">'
            '<div class="chart-label">'
            + escape(name)
            + "</div>"
            + chart_html
            + "</section>"
        )

    page = """
    <!doctype html>
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        * {
            box-sizing: border-box;
        }

        body {
            margin: 0;
            font-family: Arial, sans-serif;
            background: transparent;
        }

        .rail {
            display: flex;
            gap: 16px;
            overflow-x: auto;
            overflow-y: hidden;
            padding: 8px 4px 18px;
            scroll-snap-type: x mandatory;
            scrollbar-width: thin;
            -webkit-overflow-scrolling: touch;
        }

        .chart-card {
            flex: 0 0 min(520px, 86vw);
            min-width: 360px;
            scroll-snap-align: start;
            border: 1px solid rgba(128,128,128,.22);
            border-radius: 16px;
            padding: 12px;
            background: rgba(128,128,128,.035);
            box-shadow: 0 3px 14px rgba(0,0,0,.035);
        }

        .chart-label {
            font-size: 13px;
            font-weight: 700;
            padding: 2px 6px 8px;
        }

        .rail::-webkit-scrollbar {
            height: 8px;
        }

        .rail::-webkit-scrollbar-thumb {
            background: rgba(128,128,128,.45);
            border-radius: 8px;
        }

        @media(max-width: 600px) {
            .chart-card {
                min-width: 88vw;
            }
        }
    </style>
    </head>
    <body>
        <div class="rail">
    """ + "".join(fragments) + """
        </div>
    </body>
    </html>
    """

    components.html(page, height=430, scrolling=False)


def show_dashboard():
    with SessionLocal() as db:
        preferences = get_preferences(db, BUSINESS_ID)

        st.title("Business Overview")
        st.caption(
            "Monitor sales, profitability, expenses and inventory "
            "from one place."
        )

        today = date.today()

        period_options = [
            "All time",
            "This month",
            "Last month",
            "Last 3 months",
            "Last 6 months",
            "This year",
            "Custom range",
        ]

        period = st.selectbox(
            "Reporting period",
            period_options,
            key="dashboard_period",
        )

        start_date = None
        end_date = today

        if period == "This month":
            start_date = today.replace(day=1)

        elif period == "Last month":
            last_day = today.replace(day=1) - timedelta(days=1)
            start_date = last_day.replace(day=1)
            end_date = last_day

        elif period == "Last 3 months":
            start_date = (
                today.replace(day=1) - timedelta(days=90)
            )

        elif period == "Last 6 months":
            start_date = (
                today.replace(day=1) - timedelta(days=180)
            )

        elif period == "This year":
            start_date = date(today.year, 1, 1)

        elif period == "Custom range":
            col1, col2 = st.columns(2)

            start_date = col1.date_input(
                "From",
                value=today.replace(day=1),
                key="dashboard_from",
            )

            end_date = col2.date_input(
                "To",
                value=today,
                key="dashboard_to",
            )

            if start_date > end_date:
                st.error("The start date cannot be after the end date.")
                return

        sales = (
            db.query(Sale)
            .filter(Sale.business_id == BUSINESS_ID)
            .all()
        )

        expenses = (
            db.query(Expense)
            .filter(Expense.business_id == BUSINESS_ID)
            .all()
        )

        products = (
            db.query(Product)
            .filter(
                Product.business_id == BUSINESS_ID,
                Product.is_active ==True,
            )
            .all()
        )

        if start_date:
            sales = [
                sale for sale in sales
                if start_date <= sale.sale_date.date() <= end_date
            ]

            expenses = [
                expense for expense in expenses
                if start_date <= expense.expense_date <= end_date
            ]

        revenue = sum(
            _number(sale.subtotal)
            for sale in sales
        )

        vat = sum(
            _number(sale.vat_amount)
            for sale in sales
        )

        transactions = len(sales)

        units = sum(
            int(item.quantity)
            for sale in sales
            for item in sale.items
        )

        cogs = sum(
            _number(item.cost_price) * int(item.quantity)
            for sale in sales
            for item in sale.items
        )

        gross_profit = revenue - cogs

        expense_total = sum(
            _number(expense.amount)
            for expense in expenses
        )

        operating_result = gross_profit - expense_total

        average_sale = (
            revenue / transactions
            if transactions else 0
        )

        inventory_value = sum(
            _number(product.cost_price)
            * int(product.stock_quantity)
            for product in products
        )

        st.divider()

        st.subheader("Sales performance")

        k1, k2, k3, k4 = st.columns(4)

        k1.metric("Net revenue", _money(revenue))
        k2.metric("Transactions", f"{transactions:,}")
        k3.metric("Units sold", f"{units:,}")
        k4.metric("Average sale", _money(average_sale))

        st.subheader("Financial performance")

        k1, k2, k3, k4 = st.columns(4)

        k1.metric("COGS", _money(cogs))
        k2.metric("Gross profit", _money(gross_profit))
        k3.metric("Expenses", _money(expense_total))
        k4.metric("Operating result", _money(operating_result))

        k1, k2 = st.columns(2)

        k1.metric("VAT collected", _money(vat))
        k2.metric("Inventory value (cost estimate)", _money(inventory_value))

        st.divider()

        st.subheader("Dashboard charts")

        chart_map = _make_charts(
            sales,
            expenses,
            products,
        )

        saved_charts = preferences.get(
            "dashboard_charts",
            CHART_OPTIONS,
        )

        if not isinstance(saved_charts, list):
            saved_charts = CHART_OPTIONS

        selected_charts = st.multiselect(
            "Choose the charts you want to see",
            CHART_OPTIONS,
            default=[
                chart for chart in saved_charts
                if chart in CHART_OPTIONS
            ],
            key="dashboard_chart_selection",
        )

        layout_options = [
            "Horizontal carousel",
            "Two columns",
            "One column",
            "Compact",
        ]

        current_layout = preferences.get(
            "dashboard_layout",
            "Horizontal carousel",
        )

        if current_layout not in layout_options:
            current_layout = "Horizontal carousel"

        current_count = preferences.get(
            "dashboard_chart_count",
            4,
        )

        count_options = [2, 4, 6, "All"]

        if current_count not in count_options:
            current_count = 4

        control1, control2 = st.columns(2)

        layout = control1.selectbox(
            "Chart layout",
            layout_options,
            index=layout_options.index(current_layout),
            key="dashboard_layout_selection",
        )

        chart_count = control2.selectbox(
            "Number of charts",
            count_options,
            index=count_options.index(current_count),
            format_func=lambda value: (
                "All selected charts"
                if value == "All"
                else str(value)
            ),
            key="dashboard_count_selection",
        )

        if st.button(
            "Save dashboard appearance",
            type="primary",
            key="save_dashboard_appearance",
        ):
            updated = dict(preferences)

            updated.update({
                "dashboard_charts": selected_charts,
                "dashboard_layout": layout,
                "dashboard_chart_count": chart_count,
            })

            save_preferences(db, updated, BUSINESS_ID)
            db.commit()

            st.success("Dashboard preferences saved.")
            st.rerun()

        selected_charts = [
            name for name in selected_charts
            if name in chart_map
        ]

        if chart_count != "All":
            selected_charts = selected_charts[:int(chart_count)]

        chosen = {
            name: chart_map[name]
            for name in selected_charts
        }

        if layout == "Horizontal carousel":
            _render_carousel(chosen)

        elif layout == "One column":
            for name, figure in chosen.items():
                st.plotly_chart(
                    figure,
                    use_container_width=True,
                    key=f"dashboard_{name}",
                )

        elif layout == "Compact":
            for name, figure in chosen.items():
                figure.update_layout(height=260)

                st.plotly_chart(
                    figure,
                    use_container_width=True,
                    key=f"dashboard_{name}",
                )

        else:
            chart_items = list(chosen.items())

            for index in range(0, len(chart_items), 2):
                columns = st.columns(2)

                for column, (name, figure) in zip(
                    columns,
                    chart_items[index:index + 2],
                ):
                    with column:
                        st.plotly_chart(
                            figure,
                            use_container_width=True,
                            key=f"dashboard_{name}",
                        )

        st.divider()

        st.subheader("Recent transactions")

        recent = sorted(
            sales,
            key=lambda sale: sale.sale_date,
            reverse=True,
        )[:10]

        if recent:
            recent_df = pd.DataFrame([
                {
                    "Sale ID": sale.id,
                    "Date": sale.sale_date.strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                    "Subtotal": _number(sale.subtotal),
                    "VAT": _number(sale.vat_amount),
                    "Total": _number(sale.total),
                }
                for sale in recent
            ])

            st.dataframe(
                recent_df,
                use_container_width=True,
                hide_index=True,
            )

        else:
            st.info(
                "No sales have been recorded for the selected period."
            )

        low_stock = [
            product for product in products
            if int(product.stock_quantity)
            <= int(product.low_stock_threshold or 0)
        ]

        if low_stock:
            st.warning(
                f"{len(low_stock)} product(s) are at or below "
                "their low-stock threshold."
            )

            st.dataframe(
                pd.DataFrame([
                    {
                        "SKU": product.sku,
                        "Product": product.name,
                        "Stock": product.stock_quantity,
                        "Threshold": product.low_stock_threshold,
                    }
                    for product in low_stock
                ]),
                use_container_width=True,
                hide_index=True,
            )
