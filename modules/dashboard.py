
"""Modern business dashboard with saved chart preferences."""
from __future__ import annotations

from database import access
from decimal import Decimal
from datetime import date, datetime, timedelta
from modules import ui

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy.orm import selectinload

from database.connection import SessionLocal, data_revision
from database.models import Sale, SaleItem, Expense, Product
from modules.inventory_costing import money
from modules.app_settings import get_preferences, save_preferences, tr, format_money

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
    return value if isinstance(value, Decimal) else Decimal(str(value or 0))


def _money(value):
    return f"€{money(value):,.2f}"


def _chart_data(sales, expenses, products):
    monthly = {}
    product_totals = {}
    category_totals = {}
    vat_totals = {}
    weekday_totals = {
        day: 0 for day in [
            "Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday"
        ]
    }

    for sale in sales:
        month = sale.sale_date.strftime("%Y-%m")

        bucket = monthly.setdefault(
            month,
            {"Revenue": 0, "COGS": 0, "Gross Profit": 0}
        )

        revenue = _number(sale.subtotal)
        cogs = 0

        weekday_totals[sale.sale_date.strftime("%A")] += revenue

        for item in sale.items:
            item_cogs = item.cogs
            cogs += item_cogs

            product_name = (
                item.product.name
                if item.product else f"Product {item.product_id}"
            )

            product_totals.setdefault(
                product_name,
                {"Product": product_name, "Revenue": 0, "Units": 0}
            )

            product_totals[product_name]["Revenue"] += _number(item.subtotal)
            product_totals[product_name]["Units"] += int(item.quantity)

            category = (
                item.product.category
                if item.product and item.product.category
                else "Uncategorised"
            )

            category_totals[category] = (
                category_totals.get(category, 0)
                + _number(item.subtotal)
            )

            vat_rate = f"{_number(item.vat_rate).normalize():f}%"
            vat_totals[vat_rate] = (
                vat_totals.get(vat_rate, 0)
                + _number(item.vat_amount)
            )

        bucket["Revenue"] += revenue
        bucket["COGS"] += cogs
        bucket["Gross Profit"] += revenue - cogs

    def chart_frame(rows):
        # Convert final aggregates once for Plotly and pandas numeric operations.
        return pd.DataFrame.from_records(rows, coerce_float=True)

    monthly_df = chart_frame([
        {"Month": month, **values}
        for month, values in sorted(monthly.items())
    ])

    products_df = chart_frame(list(product_totals.values()))

    categories_df = chart_frame([
        {"Category": key, "Revenue": value}
        for key, value in category_totals.items()
    ])

    vat_df = chart_frame([
        {"VAT rate": key, "VAT collected": value}
        for key, value in vat_totals.items()
    ])

    weekdays_df = chart_frame([
        {"Weekday": key, "Revenue": value}
        for key, value in weekday_totals.items()
    ])

    expense_totals = {}

    for expense in expenses:
        category = expense.category or "Other"
        expense_totals[category] = (
            expense_totals.get(category, 0)
            + _number(expense.amount)
        )

    expenses_df = chart_frame([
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

    return {
        "Revenue trend": monthly_df,
        "Monthly profit": monthly_df,
        "Top products": products_df,
        "Revenue by category": categories_df,
        "Expenses by category": expenses_df,
        "Sales by weekday": weekdays_df if sales else pd.DataFrame(),
        "VAT breakdown": vat_df,
        "Inventory levels": inventory_df,
    }


def _make_charts(frames, selected, count):
    # Skip unavailable charts before limiting, retaining the user's order.
    names = [name for name in selected if name in frames and not frames[name].empty]
    if count != "All":
        names = names[:int(count)]

    charts = {}

    if "Revenue trend" in names:
        revenue_chart = px.area(
            frames["Revenue trend"],
            x="Month",
            y="Revenue",
            markers=True,
            title="Revenue over time",
        )

        revenue_chart.update_traces(
            line=dict(width=3),
            fill="tozeroy",
        )

        charts["Revenue trend"] = revenue_chart

    if "Monthly profit" in names:
        charts["Monthly profit"] = px.bar(
            frames["Monthly profit"],
            x="Month",
            y=["Revenue", "COGS", "Gross Profit"],
            barmode="group",
            title="Monthly financial performance",
        )

    if "Top products" in names:
        charts["Top products"] = px.bar(
            frames["Top products"].nlargest(10, "Revenue").sort_values("Revenue"),
            x="Revenue",
            y="Product",
            orientation="h",
            title="Top products by revenue",
            hover_data=["Units"],
        )

    if "Revenue by category" in names:
        charts["Revenue by category"] = px.pie(
            frames["Revenue by category"],
            names="Category",
            values="Revenue",
            hole=0.55,
            title="Revenue by category",
        )

    if "Expenses by category" in names:
        charts["Expenses by category"] = px.pie(
            frames["Expenses by category"],
            names="Category",
            values="Expenses",
            hole=0.55,
            title="Expenses by category",
        )

    if "Sales by weekday" in names:
        charts["Sales by weekday"] = px.bar(
            frames["Sales by weekday"],
            x="Weekday",
            y="Revenue",
            title="Sales by weekday",
            category_orders={
                "Weekday": frames["Sales by weekday"]["Weekday"].tolist()
            },
        )

    if "VAT breakdown" in names:
        charts["VAT breakdown"] = px.bar(
            frames["VAT breakdown"],
            x="VAT rate",
            y="VAT collected",
            title="VAT collected by rate",
        )

    if "Inventory levels" in names:
        charts["Inventory levels"] = px.bar(
            frames["Inventory levels"].sort_values("Stock"),
            x="Stock",
            y="Product",
            orientation="h",
            color="Status",
            title="Current inventory levels",
        )

    for figure in charts.values():
        ui.chart_style(figure, 265)
        figure.update_xaxes(title_text=None)
        figure.update_yaxes(title_text=None)
    return {name: charts[name] for name in names}


def _render_charts(charts, layout, sq):
    items = list(charts.items())
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Grafikët" if sq else "Performance", anchor=False, width="stretch")
        if layout == "Horizontal carousel" and len(items) > 2:
            pages = (len(items) + 1) // 2
            page = st.session_state.get("chart_page", 0) % pages
            if st.button("Mbrapa" if sq else "Previous", icon=":material/chevron_left:"):
                page = (page - 1) % pages
            with st.container(width="content"):
                counter = st.empty()
            if st.button("Para" if sq else "Next", icon=":material/chevron_right:", icon_position="right"):
                page = (page + 1) % pages
            counter.caption(f"{page + 1} / {pages}")
            st.session_state["chart_page"] = page
            items = items[page * 2:page * 2 + 2]

    if not items:
        st.info("Zgjidhni grafikë me të dhëna për këtë periudhë." if sq else
                "No charts to show. Choose charts in Customize or try another reporting period.")
        return
    per_row = 2 if layout in ("Horizontal carousel", "Two columns") else 1
    for index in range(0, len(items), per_row):
        row = items[index:index + per_row]
        with st.container(key=f"carousel_{index}" if layout == "Horizontal carousel" else None):
            columns = st.columns(len(row))
        for column, (name, figure) in zip(columns, row):
            with column:
                if layout == "One column":
                    figure.update_layout(height=360)
                elif layout == "Compact":
                    figure.update_layout(height=215)
                ui.plot(figure, key=f"dashboard_{name}", title=CHART_SQ[name] if sq else None)


CHART_SQ = dict(zip(CHART_OPTIONS, [
    "Ecuria e të ardhurave", "Fitimi mujor", "Produktet kryesore",
    "Të ardhurat sipas kategorisë", "Shpenzimet sipas kategorisë",
    "Shitjet sipas ditës", "TVSH sipas normës", "Gjendja e inventarit",
]))


def _period_queries(db, business_id, start_date, end_date):
    business_id = access.require("read", business_id)
    # Single-column sale IDs support batched IN queries on SQL Server.
    sales = db.query(Sale).options(
        selectinload(Sale.items)
        .load_only(SaleItem.product_id, SaleItem.quantity, SaleItem.cost_price, SaleItem.line_cost,
                   SaleItem.subtotal, SaleItem.vat_rate, SaleItem.vat_amount)
        .joinedload(SaleItem.product).load_only(Product.name, Product.category)
    ).filter(Sale.business_id == business_id)
    expenses = db.query(Expense).filter(Expense.business_id == business_id)
    if start_date is not None:
        # A half-open timestamp range includes every time on the last day.
        midnight = datetime.min.time()
        sales = sales.filter(Sale.sale_date >= datetime.combine(start_date, midnight))
        if end_date < date.max:
            next_day = end_date + timedelta(days=1)
            sales = sales.filter(Sale.sale_date < datetime.combine(next_day, midnight))
        expenses = expenses.filter(Expense.expense_date.between(start_date, end_date))
    return sales, expenses


@access.tenant_cache(ttl=60, max_entries=32, show_spinner=False)
def _load_dashboard(business_id, start_date, end_date, revision):
    with SessionLocal() as db:
        sales_query, expenses_query = _period_queries(db, business_id, start_date, end_date)
        sales = sales_query.all()
        expenses = expenses_query.all()
        products = db.query(Product).filter(
            Product.business_id == business_id,
            Product.is_active == True,
        ).all()

    # Only scalar values, rows and data frames leave this function.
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
        item.cogs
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
        money(revenue / transactions)
        if transactions else 0
    )

    inventory_value = sum(
        _number(product.cost_price)
        * int(product.stock_quantity)
        for product in products
    )

    recent = sorted(
        sales,
        key=lambda sale: sale.sale_date,
        reverse=True,
    )[:10]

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

    low_stock = [
        product for product in products
        if int(product.stock_quantity)
        <= int(product.low_stock_threshold or 0)
    ]

    low_stock_df = pd.DataFrame([
        {
            "SKU": product.sku,
            "Product": product.name,
            "Stock": product.stock_quantity,
            "Threshold": product.low_stock_threshold,
        }
        for product in low_stock
    ])

    return {
        "revenue": revenue,
        "transactions": transactions,
        "units": units,
        "average_sale": average_sale,
        "cogs": cogs,
        "gross_profit": gross_profit,
        "expense_total": expense_total,
        "operating_result": operating_result,
        "vat": vat,
        "inventory_value": inventory_value,
        "frames": _chart_data(sales, expenses, products),
        "recent": recent_df,
        "low_stock": low_stock_df,
    }


def show_dashboard(preferences=None):
    access.require("read")
    if preferences is None:
        with SessionLocal() as db:
            preferences = get_preferences(db, access.require())

    language = preferences.get("language", "English")
    sq = language == "Albanian"
    with st.container(key="overview_tools"):
        title, period_control, appearance = st.columns([3, 1.2, 1.1], vertical_alignment="center")
    with title:
        ui.heading(tr("dashboard", language),
                   "Shitjet, fitimi dhe inventari" if sq else "Sales, profitability and current stock")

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

    period_labels = dict(zip(period_options, ["Gjithë periudha", "Ky muaj", "Muaji i kaluar",
                                              "3 muajt e fundit", "6 muajt e fundit",
                                              "Ky vit", "Periudhë e zgjedhur"]))
    period = period_control.selectbox(
        tr("period", language), label_visibility="collapsed", icon=":material/calendar_month:",
        format_func=lambda p: period_labels[p] if sq else p,
        options=period_options,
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
            "Nga" if sq else "From",
            value=today.replace(day=1),
            key="dashboard_from",
        )

        end_date = col2.date_input(
            "Deri" if sq else "To",
            value=today,
            key="dashboard_to",
        )

        if start_date > end_date:
            st.error("Data e fillimit duhet të jetë para datës së fundit ose e njëjtë me të." if sq else "The start date cannot be after the end date.")
            return

    data = _load_dashboard(access.require(), start_date, end_date, data_revision())

    def amount(key):
        return format_money(data[key], preferences)

    with st.container(key="primary_stats"):
        cards = st.columns(4)
        for col, (key, label, tone, icon) in zip(cards, [
            ("revenue", "Net revenue", "revenue", "payments"),
            ("gross_profit", "Gross profit", "profit", "trending_up"),
            ("expense_total", "Expenses", "cost", "receipt_long"),
            ("operating_result", "Operating result", "profit", "account_balance_wallet"),
        ]):
            if sq:
                label = tr("expenses" if key == "expense_total" else key, language)
            if data[key] < 0:
                tone, icon = "loss", "trending_down" if key == "gross_profit" else icon
            ui.metric(col, label, amount(key), tone, icon)

    with st.container(key="secondary_stats"):
        for col, (label, value) in zip(st.columns(6), [
            ("transactions", f"{data['transactions']:,}"), ("units_sold", f"{data['units']:,}"),
            ("average_sale", amount("average_sale")), ("cogs", amount("cogs")),
            ("vat", amount("vat")), ("inventory_value", amount("inventory_value")),
        ]):
            if label == "inventory_value":
                name = "Inventari (vlerësim)" if sq else "Stock estimate"
            elif label == "cogs":
                name = "Kosto e shitjeve" if sq else "COGS"
            else:
                name = tr(label, language)
            col.metric(name, value, help={
                "inventory_value": "Sasia aktuale × kostoja e listuar" if sq else
                                   "Current units at listed cost. See Inventory for layer values.",
                "cogs": tr("cogs", language),
            }.get(label))

    saved_charts = preferences.get(
        "dashboard_charts",
        CHART_OPTIONS,
    )

    if not isinstance(saved_charts, list):
        saved_charts = CHART_OPTIONS

    with appearance.popover("Personalizo" if sq else "Customize", icon=":material/tune:",
                            width="stretch"), st.form("dashboard_appearance"):
        selected_charts = st.multiselect(
            "Grafikët e zgjedhur" if sq else "Selected charts",
            format_func=lambda name: CHART_SQ[name] if sq else name,
            options=CHART_OPTIONS,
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
            "Paraqitja" if sq else "Chart layout",
            format_func=lambda name: ["Karusel horizontal", "Dy kolona", "Një kolonë", "Kompakte"][
                layout_options.index(name)] if sq else name,
            options=layout_options,
            index=layout_options.index(current_layout),
            key="dashboard_layout_selection",
        )

        chart_count = control2.selectbox(
            "Numri i grafikëve" if sq else "Number of charts",
            count_options,
            index=count_options.index(current_count),
            format_func=lambda value: (
                ("Të gjithë" if sq else "All selected charts")
                if value == "All"
                else str(value)
            ),
            key="dashboard_count_selection",
        )

        apply, save = st.columns(2)
        applied = apply.form_submit_button("Zbato" if sq else "Apply appearance")
        save_appearance = save.form_submit_button(
            "Ruaj pamjen" if sq else "Save dashboard appearance",
            type="primary", disabled=not access.allowed("admin"))
        st.caption("Vetëm pronarët mund ta ruajnë pamjen për biznesin." if sq else
                   "Apply for this session. Only owners can save the layout for everyone.")

    if applied or save_appearance:
        st.session_state["chart_page"] = 0

    if save_appearance:
        updated = dict(preferences)

        updated.update({
            "dashboard_charts": selected_charts,
            "dashboard_layout": layout,
            "dashboard_chart_count": chart_count,
        })

        with SessionLocal.begin() as db:
            save_preferences(db, updated, access.require())
        st.success("Pamja u ruajt për biznesin." if sq else "Dashboard layout saved for this business.")

    chosen = _make_charts(data["frames"], selected_charts, chart_count)

    with st.container(key="chart_panel"):
        _render_charts(chosen, layout, sq)

    st.subheader("Transaksionet e fundit" if sq else "Recent transactions", anchor=False)

    if not data["recent"].empty:
        st.dataframe(data["recent"], width="stretch", hide_index=True, height="content",
                     column_config={
                         "Sale ID": "Shitja" if sq else "Sale ID",
                         "Date": "Data" if sq else "Date & time",
                         **{key: st.column_config.NumberColumn(
                             label if sq else key, format="%.2f")
                            for key, label in [("Subtotal", "Nëntotali"), ("VAT", "TVSH"), ("Total", "Totali")]}
                     })
    else:
        st.info("Nuk ka shitje për këtë periudhë." if sq else "No sales recorded for this period.")

    low_stock = data["low_stock"]
    if not low_stock.empty:
        ui.low_stock_notice(len(low_stock), sq)
        st.dataframe(low_stock, width="stretch", hide_index=True)
