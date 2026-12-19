import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from database.connection import SessionLocal
from database.models import Sale, Expense

from modules.app_settings import (
    BUSINESS_ID,
    get_preferences,
    format_money
)


def load_monthly_data(db):

    sales = db.query(Sale).filter_by(
        business_id=BUSINESS_ID
    ).all()

    expenses = db.query(Expense).filter_by(
        business_id=BUSINESS_ID
    ).all()

    monthly = {}

    def ensure_month(value):

        month = pd.Timestamp(value).to_period("M").to_timestamp()

        if month not in monthly:
            monthly[month] = {
                "Revenue": 0.0,
                "COGS": 0.0,
                "Expenses": 0.0,
                "Transactions": 0
            }

        return month

    for sale in sales:

        month = ensure_month(sale.sale_date)

        monthly[month]["Revenue"] += float(sale.subtotal)
        monthly[month]["Transactions"] += 1

        for item in sale.items:

            monthly[month]["COGS"] += (
                float(item.cost_price) * item.quantity
            )

    for expense in expenses:

        month = ensure_month(expense.expense_date)

        monthly[month]["Expenses"] += float(expense.amount)

    if not monthly:
        return pd.DataFrame()

    first_month = min(monthly)
    last_month = max(monthly)

    all_months = pd.date_range(
        first_month,
        last_month,
        freq="MS"
    )

    rows = []

    for month in all_months:

        values = monthly.get(
            month,
            {
                "Revenue": 0.0,
                "COGS": 0.0,
                "Expenses": 0.0,
                "Transactions": 0
            }
        )

        rows.append({
            "Month": month,
            "Revenue": values["Revenue"],
            "COGS": values["COGS"],
            "Expenses": values["Expenses"],
            "Transactions": values["Transactions"],
            "Gross Profit": values["Revenue"] - values["COGS"],
            "Operating Result": (
                values["Revenue"]
                - values["COGS"]
                - values["Expenses"]
            )
        })

    return pd.DataFrame(rows)


def forecast_trend(values, periods):

    values = np.asarray(values, dtype=float)

    count = len(values)

    x = np.arange(count, dtype=float)
    future_x = np.arange(count, count + periods, dtype=float)

    if count >= 2:

        slope, intercept = np.polyfit(x, values, 1)

        fitted = slope * x + intercept
        predictions = slope * future_x + intercept

        residuals = values - fitted

        if count > 2:
            error = float(
                np.sqrt(
                    np.sum(residuals ** 2) / (count - 2)
                )
            )
        else:
            error = float(np.std(values))

    else:

        predictions = np.repeat(
            values[-1],
            periods
        )

        error = 0.0

    uncertainty = np.asarray([
        error * np.sqrt(1 + step / max(count, 1))
        for step in range(1, periods + 1)
    ])

    return {
        "predictions": predictions,
        "lower": predictions - 1.96 * uncertainty,
        "upper": predictions + 1.96 * uncertainty,
        "error": error
    }


def show_future_analytics():

    with SessionLocal() as db:

        preferences = get_preferences(db, BUSINESS_ID)

        currency_symbol = preferences["currency_symbol"]

        st.title("Advanced Business Analytics")

        st.caption(
            "Explore historical performance, product profitability "
            "and possible future business outcomes."
        )

        history = load_monthly_data(db)

        if history.empty:

            st.warning(
                "There is no historical data available. "
                "Load the demo dataset or record business activity first."
            )

            return

        # -------------------------------------------------
        # HISTORICAL PERFORMANCE
        # -------------------------------------------------

        st.header("Historical Performance")

        total_revenue = history["Revenue"].sum()
        total_cogs = history["COGS"].sum()
        total_expenses = history["Expenses"].sum()
        total_profit = history["Operating Result"].sum()

        col1, col2, col3, col4 = st.columns(4)

        col1.metric(
            "Total Revenue",
            format_money(total_revenue, preferences)
        )

        col2.metric(
            "Total COGS",
            format_money(total_cogs, preferences)
        )

        col3.metric(
            "Total Expenses",
            format_money(total_expenses, preferences)
        )

        col4.metric(
            "Operating Result",
            format_money(total_profit, preferences)
        )

        st.subheader("Monthly Business Performance")

        figure = go.Figure()

        for column in [
            "Revenue",
            "COGS",
            "Expenses",
            "Operating Result"
        ]:

            figure.add_trace(
                go.Scatter(
                    x=history["Month"],
                    y=history[column],
                    mode="lines+markers",
                    name=column
                )
            )

        figure.update_layout(
            title="Monthly Revenue, Costs and Operating Result",
            xaxis_title="Month",
            yaxis_title=f"Amount ({currency_symbol})",
            hovermode="x unified"
        )

        st.plotly_chart(
            figure,
            use_container_width=True
        )

        # -------------------------------------------------
        # MONTHLY COMPARISON
        # -------------------------------------------------

        st.subheader("Month-to-Month Comparison")

        comparison = history.copy()

        comparison["Revenue Change %"] = (
            comparison["Revenue"].pct_change() * 100
        )

        comparison["Profit Change %"] = (
            comparison["Operating Result"].pct_change() * 100
        )

        st.dataframe(
            comparison.round(2),
            use_container_width=True,
            hide_index=True
        )

        # -------------------------------------------------
        # PRODUCT AND CATEGORY PERFORMANCE
        # -------------------------------------------------

        st.divider()
        st.header("Product and Category Analysis")

        sales = db.query(Sale).filter_by(
            business_id=BUSINESS_ID
        ).all()

        product_rows = []

        for sale in sales:

            for item in sale.items:

                product_rows.append({
                    "Product": item.product.name,
                    "SKU": item.product.sku,
                    "Category": item.product.category or "Other",
                    "Quantity Sold": item.quantity,
                    "Revenue": float(item.subtotal),
                    "COGS": float(item.cost_price) * item.quantity,
                    "Gross Profit": (
                        float(item.subtotal)
                        - float(item.cost_price) * item.quantity
                    )
                })

        product_data = pd.DataFrame(product_rows)

        if not product_data.empty:

            product_summary = (
                product_data.groupby(
                    ["Product", "SKU", "Category"],
                    as_index=False
                )[
                    [
                        "Quantity Sold",
                        "Revenue",
                        "COGS",
                        "Gross Profit"
                    ]
                ].sum()
            )

            product_summary["Gross Margin %"] = np.where(
                product_summary["Revenue"] > 0,
                (
                    product_summary["Gross Profit"]
                    / product_summary["Revenue"]
                ) * 100,
                0
            )

            left, right = st.columns(2)

            with left:

                st.subheader("Best-Selling Products")

                top_products = product_summary.sort_values(
                    "Quantity Sold",
                    ascending=False
                ).head(10)

                figure = px.bar(
                    top_products.sort_values(
                        "Quantity Sold",
                        ascending=True
                    ),
                    x="Quantity Sold",
                    y="Product",
                    orientation="h",
                    title="Top Products by Units Sold"
                )

                st.plotly_chart(
                    figure,
                    use_container_width=True
                )

            with right:

                st.subheader("Most Profitable Products")

                profitable = product_summary.sort_values(
                    "Gross Profit",
                    ascending=False
                ).head(10)

                figure = px.bar(
                    profitable.sort_values(
                        "Gross Profit",
                        ascending=True
                    ),
                    x="Gross Profit",
                    y="Product",
                    orientation="h",
                    title="Top Products by Gross Profit"
                )

                st.plotly_chart(
                    figure,
                    use_container_width=True
                )

            st.subheader("Product Performance Table")

            st.dataframe(
                product_summary.sort_values(
                    "Revenue",
                    ascending=False
                ).round(2),
                use_container_width=True,
                hide_index=True
            )

            st.subheader("Revenue by Business Category")

            category_summary = (
                product_summary.groupby(
                    "Category",
                    as_index=False
                )[
                    ["Revenue", "COGS", "Gross Profit"]
                ].sum()
            )

            figure = px.bar(
                category_summary,
                x="Category",
                y=["Revenue", "COGS", "Gross Profit"],
                barmode="group",
                title="Category Financial Comparison"
            )

            st.plotly_chart(
                figure,
                use_container_width=True
            )

        else:
            st.info("No product-level sales data is available.")

        # -------------------------------------------------
        # FORECAST CONFIGURATION
        # -------------------------------------------------

        st.divider()
        st.header("Business Forecasting")

        st.caption(
            "The forecasting model uses historical monthly performance "
            "and allows you to adjust future growth assumptions."
        )

        col1, col2, col3 = st.columns(3)

        with col1:

            periods = st.selectbox(
                "Forecast Horizon",
                [3, 6, 12],
                format_func=lambda value: f"{value} months"
            )

        with col2:

            revenue_growth = st.slider(
                "Monthly Revenue Growth Assumption",
                min_value=-20,
                max_value=30,
                value=0,
                step=1
            )

        with col3:

            expense_inflation = st.slider(
                "Monthly Expense Inflation",
                min_value=-10,
                max_value=20,
                value=0,
                step=1
            )

        if len(history) < 3:

            st.warning(
                "At least three months of historical data are needed "
                "to produce a trend forecast."
            )

            return

        if len(history) < 6:

            st.warning(
                "The forecast is based on limited historical information."
            )

        elif len(history) < 12:

            st.info(
                "More historical data would improve the reliability "
                "of this forecast."
            )

        else:

            st.success(
                "At least 12 months of historical data are available. "
                "The model can analyse a full year of business activity."
            )

        revenue_base = forecast_trend(
            history["Revenue"],
            periods
        )

        expense_base = forecast_trend(
            history["Expenses"],
            periods
        )

        growth_factor = 1 + revenue_growth / 100
        expense_factor = 1 + expense_inflation / 100

        future_dates = pd.date_range(
            start=history["Month"].iloc[-1] + pd.offsets.MonthBegin(1),
            periods=periods,
            freq="MS"
        )

        revenue_predictions = np.asarray([
            max(
                0,
                revenue_base["predictions"][index]
                * (growth_factor ** (index + 1))
            )
            for index in range(periods)
        ])

        expense_predictions = np.asarray([
            max(
                0,
                expense_base["predictions"][index]
                * (expense_factor ** (index + 1))
            )
            for index in range(periods)
        ])

        historical_revenue = float(
            history["Revenue"].sum()
        )

        historical_cogs = float(
            history["COGS"].sum()
        )

        cogs_ratio = (
            historical_cogs / historical_revenue
            if historical_revenue > 0
            else 0
        )

        cogs_predictions = (
            revenue_predictions * cogs_ratio
        )

        profit_predictions = (
            revenue_predictions
            - cogs_predictions
            - expense_predictions
        )

        revenue_uncertainty = np.asarray([
            revenue_base["error"]
            * np.sqrt(1 + step / len(history))
            * (growth_factor ** step)
            for step in range(1, periods + 1)
        ])

        expense_uncertainty = np.asarray([
            expense_base["error"]
            * np.sqrt(1 + step / len(history))
            * (expense_factor ** step)
            for step in range(1, periods + 1)
        ])

        revenue_lower = np.maximum(
            0,
            revenue_predictions - 1.96 * revenue_uncertainty
        )

        revenue_upper = (
            revenue_predictions + 1.96 * revenue_uncertainty
        )

        expense_lower = np.maximum(
            0,
            expense_predictions - 1.96 * expense_uncertainty
        )

        expense_upper = (
            expense_predictions + 1.96 * expense_uncertainty
        )

        cogs_uncertainty = (
            revenue_uncertainty * cogs_ratio
        )

        cogs_lower = np.maximum(
            0,
            cogs_predictions - 1.96 * cogs_uncertainty
        )

        cogs_upper = (
            cogs_predictions + 1.96 * cogs_uncertainty
        )

        profit_lower = (
            revenue_lower - cogs_upper - expense_upper
        )

        profit_upper = (
            revenue_upper - cogs_lower - expense_lower
        )

        forecast_table = pd.DataFrame({
            "Month": future_dates,
            "Expected Revenue": revenue_predictions,
            "Estimated COGS": cogs_predictions,
            "Expected Expenses": expense_predictions,
            "Operating Result": profit_predictions,
            "Lower Profit Estimate": profit_lower,
            "Upper Profit Estimate": profit_upper
        })

        # -------------------------------------------------
        # FORECAST KPI CARDS
        # -------------------------------------------------

        st.subheader("Expected Forecast Results")

        col1, col2, col3, col4 = st.columns(4)

        col1.metric(
            "Forecast Revenue",
            format_money(
                revenue_predictions.sum(),
                preferences
            )
        )

        col2.metric(
            "Forecast COGS",
            format_money(
                cogs_predictions.sum(),
                preferences
            )
        )

        col3.metric(
            "Forecast Expenses",
            format_money(
                expense_predictions.sum(),
                preferences
            )
        )

        col4.metric(
            "Forecast Operating Result",
            format_money(
                profit_predictions.sum(),
                preferences
            )
        )

        st.dataframe(
            forecast_table.round(2),
            use_container_width=True,
            hide_index=True
        )

        # -------------------------------------------------
        # FORECAST CHARTS
        # -------------------------------------------------

        st.subheader("Revenue Forecast")

        figure = go.Figure()

        figure.add_trace(
            go.Scatter(
                x=history["Month"],
                y=history["Revenue"],
                name="Historical Revenue",
                mode="lines+markers"
            )
        )

        figure.add_trace(
            go.Scatter(
                x=future_dates,
                y=revenue_predictions,
                name="Expected Revenue",
                mode="lines+markers",
                line=dict(dash="dash")
            )
        )

        figure.add_trace(
            go.Scatter(
                x=list(future_dates) + list(future_dates[::-1]),
                y=list(revenue_upper) + list(revenue_lower[::-1]),
                fill="toself",
                name="Approximate uncertainty range",
                line=dict(width=0)
            )
        )

        figure.update_layout(
            title="Historical and Forecast Revenue",
            xaxis_title="Month",
            yaxis_title=f"Amount ({currency_symbol})",
            hovermode="x unified"
        )

        st.plotly_chart(
            figure,
            use_container_width=True
        )

        st.subheader("Operating Result Forecast")

        figure = go.Figure()

        figure.add_trace(
            go.Scatter(
                x=history["Month"],
                y=history["Operating Result"],
                name="Historical Operating Result",
                mode="lines+markers"
            )
        )

        figure.add_trace(
            go.Scatter(
                x=future_dates,
                y=profit_predictions,
                name="Expected Operating Result",
                mode="lines+markers",
                line=dict(dash="dash")
            )
        )

        figure.add_trace(
            go.Scatter(
                x=list(future_dates) + list(future_dates[::-1]),
                y=list(profit_upper) + list(profit_lower[::-1]),
                fill="toself",
                name="Approximate uncertainty range",
                line=dict(width=0)
            )
        )

        figure.update_layout(
            title="Operating Result Forecast",
            xaxis_title="Month",
            yaxis_title=f"Amount ({currency_symbol})",
            hovermode="x unified"
        )

        st.plotly_chart(
            figure,
            use_container_width=True
        )

        # -------------------------------------------------
        # SCENARIO COMPARISON
        # -------------------------------------------------

        st.subheader("Scenario Comparison")

        scenarios = []

        for name, revenue_change, expense_change in [
            ("Pessimistic", -10, 10),
            ("Expected", revenue_growth, expense_inflation),
            ("Optimistic", 10, -5)
        ]:

            scenario_revenue = sum(
                revenue_base["predictions"][index]
                * ((1 + revenue_change / 100) ** (index + 1))
                for index in range(periods)
            )

            scenario_expenses = sum(
                expense_base["predictions"][index]
                * ((1 + expense_change / 100) ** (index + 1))
                for index in range(periods)
            )

            scenario_revenue = max(0, scenario_revenue)
            scenario_expenses = max(0, scenario_expenses)

            scenario_cogs = (
                scenario_revenue * cogs_ratio
            )

            scenario_profit = (
                scenario_revenue
                - scenario_cogs
                - scenario_expenses
            )

            scenarios.append({
                "Scenario": name,
                "Revenue": scenario_revenue,
                "COGS": scenario_cogs,
                "Expenses": scenario_expenses,
                "Operating Result": scenario_profit
            })

        scenario_df = pd.DataFrame(scenarios)

        st.dataframe(
            scenario_df.round(2),
            use_container_width=True,
            hide_index=True
        )

        figure = px.bar(
            scenario_df,
            x="Scenario",
            y="Operating Result",
            color="Scenario",
            title="Operating Result by Scenario"
        )

        st.plotly_chart(
            figure,
            use_container_width=True
        )

        st.caption(
            "Forecasts are estimates, not guarantees. This model uses "
            "historical linear trends and user-selected assumptions. "
            "It does not yet model seasonality, market changes, new "
            "products, inflation by category or one-off events."
        )