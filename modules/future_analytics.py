
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from datetime import date

from database.connection import SessionLocal
from database.models import Sale, Expense


BUSINESS_ID = 1


def load_monthly_data(db):
    """Read actual sales, product costs and expenses from SQL Server."""

    sales = db.query(Sale).filter_by(
        business_id=BUSINESS_ID
    ).all()

    expenses = db.query(Expense).filter_by(
        business_id=BUSINESS_ID
    ).all()

    monthly = {}

    def get_month(value):
        return pd.Timestamp(value).to_period("M").to_timestamp()

    for sale in sales:
        month = get_month(sale.sale_date)

        if month not in monthly:
            monthly[month] = {
                "Revenue": 0.0,
                "COGS": 0.0,
                "Expenses": 0.0
            }

        monthly[month]["Revenue"] += float(sale.subtotal)

        for item in sale.items:
            monthly[month]["COGS"] += (
                float(item.cost_price) * item.quantity
            )

    for expense in expenses:
        month = get_month(expense.expense_date)

        if month not in monthly:
            monthly[month] = {
                "Revenue": 0.0,
                "COGS": 0.0,
                "Expenses": 0.0
            }

        monthly[month]["Expenses"] += float(expense.amount)

    if not monthly:
        return pd.DataFrame()

    # Include months with no transactions between the first and last
    # recorded month. This prevents gaps in the time series.
    first_month = min(monthly.keys())
    last_month = max(monthly.keys())

    all_months = pd.date_range(
        start=first_month,
        end=last_month,
        freq="MS"
    )

    records = []

    for month in all_months:
        values = monthly.get(
            month,
            {
                "Revenue": 0.0,
                "COGS": 0.0,
                "Expenses": 0.0
            }
        )

        records.append({
            "Month": month,
            "Revenue": values["Revenue"],
            "COGS": values["COGS"],
            "Expenses": values["Expenses"],
            "Profit": (
                values["Revenue"]
                - values["COGS"]
                - values["Expenses"]
            )
        })

    return pd.DataFrame(records)


def forecast_series(values, periods):
    """
    Create a simple linear trend forecast.

    The interval is an approximate uncertainty range based on
    historical model errors. It is not a guaranteed 95% interval.
    """

    values = np.asarray(values, dtype=float)

    count = len(values)

    x = np.arange(count)
    future_x = np.arange(count, count + periods)

    if count >= 2:
        coefficients = np.polyfit(x, values, 1)

        fitted = np.polyval(coefficients, x)
        predictions = np.polyval(coefficients, future_x)

        residuals = values - fitted

        if count > 2:
            error = float(np.sqrt(np.mean(residuals ** 2)))
        else:
            error = float(np.std(values))

    else:
        predictions = np.repeat(values[-1], periods)
        error = 0.0

    # Revenue, costs and expenses cannot be negative.
    predictions = np.maximum(predictions, 0)

    lower = []
    upper = []

    for step, prediction in enumerate(predictions, start=1):
        uncertainty = 1.96 * error * np.sqrt(1 + step / count)

        lower.append(max(0, prediction - uncertainty))
        upper.append(max(0, prediction + uncertainty))

    return {
        "predictions": predictions,
        "lower": np.asarray(lower),
        "upper": np.asarray(upper)
    }


def make_forecast_chart(
    history,
    future_dates,
    actual_column,
    forecast,
    title,
    y_axis_title
):
    """Display historical results, forecast and uncertainty range."""

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=history["Month"],
            y=history[actual_column],
            name="Historical",
            mode="lines+markers"
        )
    )

    # Include the final actual observation to connect the forecast line.
    forecast_dates = [history["Month"].iloc[-1]] + list(future_dates)

    forecast_values = [
        float(history[actual_column].iloc[-1])
    ] + list(forecast["predictions"])

    lower_values = [
        float(history[actual_column].iloc[-1])
    ] + list(forecast["lower"])

    upper_values = [
        float(history[actual_column].iloc[-1])
    ] + list(forecast["upper"])

    fig.add_trace(
        go.Scatter(
            x=forecast_dates,
            y=lower_values,
            mode="lines",
            line=dict(width=0),
            showlegend=False,
            hoverinfo="skip"
        )
    )

    fig.add_trace(
        go.Scatter(
            x=forecast_dates,
            y=upper_values,
            mode="lines",
            line=dict(width=0),
            fill="tonexty",
            fillcolor="rgba(99, 110, 250, 0.15)",
            name="Approximate uncertainty range",
            hoverinfo="skip"
        )
    )

    fig.add_trace(
        go.Scatter(
            x=forecast_dates,
            y=forecast_values,
            name="Forecast",
            mode="lines+markers",
            line=dict(dash="dash")
        )
    )

    fig.update_layout(
        title=title,
        xaxis_title="Month",
        yaxis_title=y_axis_title,
        hovermode="x unified",
        legend_title="Data"
    )

    return fig


def show_future_analytics():

    st.title("Future Analytics")

    st.caption(
        "Estimate future sales, costs, expenses and business profitability "
        "using historical business records."
    )

    with SessionLocal() as db:
        history = load_monthly_data(db)

    if history.empty:
        st.warning(
            "There is not enough business data yet. "
            "Record sales or expenses before generating a forecast."
        )
        return

    st.subheader("Forecast Settings")

    period = st.selectbox(
        "Forecast period",
        [3, 6, 12],
        format_func=lambda x: f"Next {x} months"
    )

    history_months = len(history)

    col1, col2, col3 = st.columns(3)

    col1.metric("Historical Months", history_months)

    col2.metric(
        "First Recorded Month",
        history["Month"].min().strftime("%b %Y")
    )

    col3.metric(
        "Latest Recorded Month",
        history["Month"].max().strftime("%b %Y")
    )

    st.divider()

    if history_months < 3:
        st.error(
            "At least 3 months of recorded history are required "
            "for this initial forecasting model."
        )

        st.info(
            "Continue recording or importing historical business data. "
            "The forecast will become available when enough monthly "
            "history exists."
        )

        st.subheader("Available Historical Data")
        st.dataframe(
            history,
            use_container_width=True,
            hide_index=True
        )
        return

    if history_months < 6:
        st.warning(
            "This is a preliminary forecast. More historical data "
            "is needed to identify longer-term patterns reliably."
        )

    elif history_months < 12:
        st.info(
            "The forecast uses a limited historical period. "
            "A full year or more of data can help reveal seasonal patterns."
        )

    else:
        st.success(
            "At least 12 months of historical records are available."
        )

    st.divider()

    st.subheader("Historical Business Performance")

    historical_display = history.copy()

    historical_display["Month"] = (
        historical_display["Month"].dt.strftime("%b %Y")
    )

    st.dataframe(
        historical_display,
        use_container_width=True,
        hide_index=True
    )

    future_dates = pd.date_range(
        start=history["Month"].iloc[-1] + pd.offsets.MonthBegin(1),
        periods=period,
        freq="MS"
    )

    # Forecast each financial measure separately.
    revenue_forecast = forecast_series(
        history["Revenue"],
        period
    )

    cogs_forecast = forecast_series(
        history["COGS"],
        period
    )

    expense_forecast = forecast_series(
        history["Expenses"],
        period
    )

    profit_predictions = (
        revenue_forecast["predictions"]
        - cogs_forecast["predictions"]
        - expense_forecast["predictions"]
    )

    profit_lower = (
        revenue_forecast["lower"]
        - cogs_forecast["upper"]
        - expense_forecast["upper"]
    )

    profit_upper = (
        revenue_forecast["upper"]
        - cogs_forecast["lower"]
        - expense_forecast["lower"]
    )

    forecast_table = pd.DataFrame({
        "Month": future_dates,
        "Expected Revenue": revenue_forecast["predictions"],
        "Expected Product Costs": cogs_forecast["predictions"],
        "Expected Expenses": expense_forecast["predictions"],
        "Estimated Operating Result": profit_predictions,
        "Profit Lower Estimate": profit_lower,
        "Profit Upper Estimate": profit_upper
    })

    total_revenue = float(
        forecast_table["Expected Revenue"].sum()
    )

    total_cogs = float(
        forecast_table["Expected Product Costs"].sum()
    )

    total_expenses = float(
        forecast_table["Expected Expenses"].sum()
    )

    total_profit = float(
        forecast_table["Estimated Operating Result"].sum()
    )

    st.subheader(
        f"Financial Forecast — Next {period} Months"
    )

    col1, col2 = st.columns(2)

    col1.metric(
        "Expected Revenue",
        f"€{total_revenue:,.2f}"
    )

    col2.metric(
        "Expected Product Costs",
        f"€{total_cogs:,.2f}"
    )

    col1, col2 = st.columns(2)

    col1.metric(
        "Expected Expenses",
        f"€{total_expenses:,.2f}"
    )

    col2.metric(
        "Estimated Operating Result",
        f"€{total_profit:,.2f}"
    )

    st.caption(
        "Operating result = expected revenue minus expected product "
        "costs minus expected operating expenses. VAT is excluded."
    )

    st.divider()

    st.subheader("Revenue Forecast")

    revenue_chart = make_forecast_chart(
        history,
        future_dates,
        "Revenue",
        revenue_forecast,
        "Historical and Forecast Revenue",
        "Revenue (€)"
    )

    st.plotly_chart(
        revenue_chart,
        use_container_width=True
    )

    st.subheader("Operating Result Forecast")

    profit_chart = make_forecast_chart(
        history,
        future_dates,
        "Profit",
        {
            "predictions": profit_predictions,
            "lower": profit_lower,
            "upper": profit_upper
        },
        "Historical and Forecast Operating Result",
        "Operating Result (€)"
    )

    st.plotly_chart(
        profit_chart,
        use_container_width=True
    )

    st.subheader("Monthly Forecast Details")

    display_table = forecast_table.copy()

    display_table["Month"] = (
        display_table["Month"].dt.strftime("%b %Y")
    )

    money_columns = [
        "Expected Revenue",
        "Expected Product Costs",
        "Expected Expenses",
        "Estimated Operating Result",
        "Profit Lower Estimate",
        "Profit Upper Estimate"
    ]

    for column in money_columns:
        display_table[column] = display_table[column].round(2)

    st.dataframe(
        display_table,
        use_container_width=True,
        hide_index=True
    )

    st.download_button(
        "Download Forecast as CSV",
        data=display_table.to_csv(index=False).encode("utf-8"),
        file_name="business_forecast.csv",
        mime="text/csv"
    )

    st.divider()

    with st.expander("How is this forecast calculated?"):

        st.write(
            "This initial version uses a linear trend model. "
            "It analyses historical monthly revenue, product costs "
            "and expenses separately, then projects their trends "
            "into future months."
        )

        st.write(
            "The uncertainty range is an approximate range based on "
            "historical model errors. It is not a guarantee or a "
            "formally calibrated confidence interval."
        )

        st.write(
            "This first version does not yet model seasonality, "
            "promotions, market changes or external economic factors. "
            "Those will be considered in a later machine-learning version."
        )

        st.write(
            "Forecasts use only the records belonging to the currently "
            "selected business. Imported records must be assigned to "
            "the correct business before they can be included."
        )
