
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from decimal import Decimal

from database.connection import SessionLocal
from database.models import Sale, Expense


BUSINESS_ID = 1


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
                "Expenses": 0.0
            }

        return month

    for sale in sales:

        month = ensure_month(sale.sale_date)

        monthly[month]["Revenue"] += float(sale.subtotal)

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
                "Expenses": 0.0
            }
        )

        rows.append({
            "Month": month,
            "Revenue": values["Revenue"],
            "COGS": values["COGS"],
            "Expenses": values["Expenses"],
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
                np.sqrt(np.sum(residuals ** 2) / (count - 2))
            )
        else:
            error = float(np.std(values))

    else:
        predictions = np.repeat(values[-1], periods)
        error = 0.0

    predictions = np.maximum(predictions, 0)

    lower = []
    upper = []

    for step, prediction in enumerate(predictions, start=1):

        uncertainty = 1.96 * error * np.sqrt(
            1 + step / max(count, 1)
        )

        lower.append(max(0, prediction - uncertainty))
        upper.append(max(0, prediction + uncertainty))

    return {
        "predictions": predictions,
        "lower": np.asarray(lower),
        "upper": np.asarray(upper),
        "error": error
    }


def create_chart(history, future_dates, column, forecast, title):

    figure = go.Figure()

    figure.add_trace(
        go.Scatter(
            x=history["Month"],
            y=history[column],
            name="Historical",
            mode="lines+markers"
        )
    )

    chart_dates = [history["Month"].iloc[-1]] + list(future_dates)

    central = [
        float(history[column].iloc[-1])
    ] + list(forecast["predictions"])

    lower = [
        float(history[column].iloc[-1])
    ] + list(forecast["lower"])

    upper = [
        float(history[column].iloc[-1])
    ] + list(forecast["upper"])

    figure.add_trace(
        go.Scatter(
            x=chart_dates,
            y=lower,
            line=dict(width=0),
            showlegend=False,
            hoverinfo="skip"
        )
    )

    figure.add_trace(
        go.Scatter(
            x=chart_dates,
            y=upper,
            line=dict(width=0),
            fill="tonexty",
            name="Approximate uncertainty range",
            hoverinfo="skip"
        )
    )

    figure.add_trace(
        go.Scatter(
            x=chart_dates,
            y=central,
            name="Forecast",
            mode="lines+markers",
            line=dict(dash="dash")
        )
    )

    figure.update_layout(
        title=title,
        xaxis_title="Month",
        yaxis_title="Amount (€)",
        hovermode="x unified",
        legend_title="Series"
    )

    return figure


def show_future_analytics():

    st.title("Future Analytics")
    st.caption(
        "Explore possible future revenue, product costs, expenses "
        "and operating results using historical business data."
    )

    with SessionLocal() as db:
        history = load_monthly_data(db)

    if history.empty:
        st.warning(
            "No historical sales or expenses were found. "
            "Record or import business data before forecasting."
        )
        return

    st.subheader("Historical Performance")

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Revenue",
        f"€{history['Revenue'].sum():,.2f}"
    )

    col2.metric(
        "COGS",
        f"€{history['COGS'].sum():,.2f}"
    )

    col3.metric(
        "Expenses",
        f"€{history['Expenses'].sum():,.2f}"
    )

    col4.metric(
        "Operating Result",
        f"€{history['Operating Result'].sum():,.2f}"
    )

    st.line_chart(
        history.set_index("Month")[
            ["Revenue", "COGS", "Expenses", "Operating Result"]
        ]
    )

    st.divider()

    st.subheader("Forecast Configuration")

    col1, col2, col3 = st.columns(3)

    with col1:
        periods = st.selectbox(
            "Forecast period",
            [3, 6, 12],
            format_func=lambda value: f"{value} months"
        )

    with col2:
        revenue_growth = st.slider(
            "Monthly revenue growth assumption",
            min_value=-20,
            max_value=30,
            value=0,
            step=1,
            format="%d%%"
        )

    with col3:
        expense_inflation = st.slider(
            "Monthly expense inflation",
            min_value=-10,
            max_value=20,
            value=0,
            step=1,
            format="%d%%"
        )

    st.caption(
        "The growth assumptions adjust the trend forecast. "
        "They are planning assumptions, not guaranteed outcomes."
    )

    if len(history) < 3:
        st.error(
            "At least 3 months of history are needed for this forecast."
        )

        st.dataframe(
            history,
            use_container_width=True,
            hide_index=True
        )
        return

    if len(history) < 6:
        st.warning(
            "This is an early forecast based on limited history. "
            "Treat the results as indicative rather than reliable predictions."
        )
    elif len(history) < 12:
        st.info(
            "More than six months of data are available. "
            "A full year or more would improve seasonal interpretation."
        )
    else:
        st.success(
            "At least 12 months of history are available. "
            "The model still uses a trend rather than a full seasonal model."
        )

    revenue_base = forecast_trend(
        history["Revenue"],
        periods
    )

    cogs_base = forecast_trend(
        history["COGS"],
        periods
    )

    expenses_base = forecast_trend(
        history["Expenses"],
        periods
    )

    growth_factor = 1 + revenue_growth / 100
    expense_factor = 1 + expense_inflation / 100

    revenue_predictions = []
    expense_predictions = []

    for index in range(periods):

        revenue_predictions.append(
            revenue_base["predictions"][index]
            * (growth_factor ** (index + 1))
        )

        expense_predictions.append(
            expenses_base["predictions"][index]
            * (expense_factor ** (index + 1))
        )

    revenue_predictions = np.maximum(
        np.asarray(revenue_predictions),
        0
    )

    expense_predictions = np.maximum(
        np.asarray(expense_predictions),
        0
    )

    # Estimate COGS using the historical COGS-to-revenue ratio.
    total_revenue = float(history["Revenue"].sum())
    total_cogs = float(history["COGS"].sum())

    historical_cogs_ratio = (
        total_cogs / total_revenue
        if total_revenue > 0
        else 0
    )

    cogs_predictions = (
        revenue_predictions * historical_cogs_ratio
    )

    # Use the COGS trend uncertainty and the revenue ratio.
    cogs_uncertainty = (
        cogs_base["error"]
        * np.sqrt(
            1 + np.arange(1, periods + 1) / len(history)
        )
    )

    cogs_lower = np.maximum(
        0,
        cogs_predictions - 1.96 * cogs_uncertainty
    )

    cogs_upper = (
        cogs_predictions + 1.96 * cogs_uncertainty
    )

    revenue_uncertainty = (
        revenue_base["error"]
        * np.sqrt(
            1 + np.arange(1, periods + 1) / len(history)
        )
        * np.asarray([
            growth_factor ** (i + 1)
            for i in range(periods)
        ])
    )

    expense_uncertainty = (
        expenses_base["error"]
        * np.sqrt(
            1 + np.arange(1, periods + 1) / len(history)
        )
        * np.asarray([
            expense_factor ** (i + 1)
            for i in range(periods)
        ])
    )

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

    profit_predictions = (
        revenue_predictions
        - cogs_predictions
        - expense_predictions
    )

    profit_lower = (
        revenue_lower
        - cogs_upper
        - expense_upper
    )

    profit_upper = (
        revenue_upper
        - cogs_lower
        - expense_lower
    )

    future_dates = pd.date_range(
        start=history["Month"].iloc[-1] + pd.offsets.MonthBegin(1),
        periods=periods,
        freq="MS"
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

    st.divider()

    st.subheader("Expected Scenario")

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Revenue",
        f"€{revenue_predictions.sum():,.2f}"
    )

    col2.metric(
        "COGS",
        f"€{cogs_predictions.sum():,.2f}"
    )

    col3.metric(
        "Expenses",
        f"€{expense_predictions.sum():,.2f}"
    )

    col4.metric(
        "Operating Result",
        f"€{profit_predictions.sum():,.2f}"
    )

    st.dataframe(
        forecast_table.round(2),
        use_container_width=True,
        hide_index=True
    )

    st.subheader("Revenue Forecast")

    st.plotly_chart(
        create_chart(
            history,
            future_dates,
            "Revenue",
            {
                "predictions": revenue_predictions,
                "lower": revenue_lower,
                "upper": revenue_upper
            },
            "Revenue Forecast"
        ),
        use_container_width=True
    )

    st.subheader("COGS Forecast")

    st.plotly_chart(
        create_chart(
            history,
            future_dates,
            "COGS",
            {
                "predictions": cogs_predictions,
                "lower": cogs_lower,
                "upper": cogs_upper
            },
            "Cost of Goods Sold Forecast"
        ),
        use_container_width=True
    )

    st.subheader("Expense Forecast")

    st.plotly_chart(
        create_chart(
            history,
            future_dates,
            "Expenses",
            {
                "predictions": expense_predictions,
                "lower": expense_lower,
                "upper": expense_upper
            },
            "Expense Forecast"
        ),
        use_container_width=True
    )

    st.subheader("Operating Result Forecast")

    profit_chart = go.Figure()

    profit_chart.add_trace(
        go.Scatter(
            x=history["Month"],
            y=history["Operating Result"],
            name="Historical Operating Result",
            mode="lines+markers"
        )
    )

    profit_chart.add_trace(
        go.Scatter(
            x=future_dates,
            y=profit_predictions,
            name="Expected Operating Result",
            mode="lines+markers",
            line=dict(dash="dash")
        )
    )

    profit_chart.add_trace(
        go.Scatter(
            x=list(future_dates) + list(future_dates[::-1]),
            y=list(profit_upper) + list(profit_lower[::-1]),
            fill="toself",
            name="Approximate uncertainty range",
            line=dict(width=0)
        )
    )

    profit_chart.update_layout(
        title="Estimated Operating Result",
        xaxis_title="Month",
        yaxis_title="Amount (€)",
        hovermode="x unified"
    )

    st.plotly_chart(
        profit_chart,
        use_container_width=True
    )

    st.divider()

    st.subheader("Scenario Comparison")

    scenario_rows = []

    for scenario_name, revenue_change, expense_change in [
        ("Pessimistic", -10, 10),
        ("Expected", revenue_growth, expense_inflation),
        ("Optimistic", 10, -5)
    ]:

        scenario_revenue = sum(
            revenue_base["predictions"][i]
            * ((1 + revenue_change / 100) ** (i + 1))
            for i in range(periods)
        )

        scenario_expenses = sum(
            expenses_base["predictions"][i]
            * ((1 + expense_change / 100) ** (i + 1))
            for i in range(periods)
        )

        scenario_cogs = (
            scenario_revenue * historical_cogs_ratio
        )

        scenario_profit = (
            scenario_revenue
            - scenario_cogs
            - scenario_expenses
        )

        scenario_rows.append({
            "Scenario": scenario_name,
            "Revenue": scenario_revenue,
            "COGS": scenario_cogs,
            "Expenses": scenario_expenses,
            "Operating Result": scenario_profit
        })

    st.dataframe(
        pd.DataFrame(scenario_rows).round(2),
        use_container_width=True,
        hide_index=True
    )

    st.caption(
        "Forecasts are estimates based on historical trends and selected "
        "assumptions. They are not guarantees. The current model does not "
        "yet account for seasonality, market changes, new products or "
        "one-off events."
    )
