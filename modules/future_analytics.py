"""Advanced Business Analytics page."""

from database import access
from modules import ui
from datetime import date

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from database.connection import SessionLocal, data_revision
from modules import analytics as reports
from modules import forecasting as fc
from modules.analytics import load_monthly_data  # Existing reporting API
from modules.app_settings import format_money, get_preferences


@access.tenant_cache(ttl=60, max_entries=16, show_spinner=False)
def _report(business_id, revision):
    with SessionLocal() as db:
        return reports.load_report(db, business_id)


@access.tenant_cache(ttl=60, max_entries=16, show_spinner=False)
def _products(business_id, revision, inventory):
    with SessionLocal() as db:
        return reports.catalog(db, business_id), (
            reports.stock_changes(db, business_id) if inventory else []
        )


@access.tenant_cache(max_entries=16, show_spinner=False)
def _forecast(business_id, history, steps):
    models, paths = fc.project(history, steps)
    return models, paths, fc.backtest(history, steps)


def table(frame):
    # Avoid rounding datetime columns or converting historical money to floats.
    values = frame.copy()
    for key in values.select_dtypes("floating"):
        values[key] = values[key].round(2)
    columns = ui.money_columns(*reports.AMOUNTS)
    if "Month" in values and pd.api.types.is_datetime64_any_dtype(values["Month"]):
        columns["Month"] = st.column_config.DatetimeColumn(format="MMM YYYY")
    st.dataframe(values, width="stretch", hide_index=True, column_config=columns)


def chart(figure):
    ui.plot(ui.chart_style(figure, 320))


def metrics(frame, preferences, forecast=False):
    keys = ["Revenue", "COGS", "Expenses", "Operating Result"]
    for col, key in zip(st.columns(4), keys):
        prefix = "Forecast " if forecast else ("Total " if key != "Operating Result" else "")
        col.metric(prefix + key, format_money(frame[key].sum(), preferences))
    revenue = frame["Revenue"].sum()
    gross = frame["Gross Profit"].sum()
    a, b, c, d = st.columns(4)
    a.metric("Gross Profit", format_money(gross, preferences))
    b.metric("Units", f"{frame['Units'].sum():,.1f}" if forecast else f"{frame['Units'].sum():,}")
    for col, key, label in [(c, "Gross Profit", "Gross margin"),
                            (d, "Operating Result", "Operating margin")]:
        rate = reports.percent(frame[key].sum(), revenue)
        col.metric(label,
                   f"{rate:.1f}%" if rate is not None else "—")


def performance(history, preferences):
    metrics(history, preferences)
    yearly = st.radio("Compare by", ["Month", "Year"], horizontal=True) == "Year"
    axis = "Year" if yearly else "Month"
    summary = reports.comparisons(history, yearly)
    plot = summary[[axis, *reports.AMOUNTS]].copy()
    plot[reports.AMOUNTS] = plot[reports.AMOUNTS].astype(float)
    if yearly:
        if len(summary) < 2:
            st.info("Select months across two years for a year-to-year comparison.")
        plot["Year"] = plot["Year"].astype(str)
        figure = px.bar(plot, x=axis, y=reports.AMOUNTS, barmode="group")
    else:
        figure = px.line(plot, x=axis, y=reports.AMOUNTS, markers=True)
    figure.update_layout(title_text="Financial performance", hovermode="x unified", yaxis_title=preferences["currency_symbol"])
    chart(figure)
    if len(summary) > 1:
        last = summary.iloc[-1]
        growth = last["Revenue growth %"]
        profit = last["Gross Profit growth %"]
        if pd.notna(growth) and pd.notna(profit):
            st.info(f"Latest {axis.lower()} vs previous · Revenue {growth:+.1f}% · "
                    f"Gross profit {profit:+.1f}%")
    table(summary)
    st.caption("Revenue excludes VAT. Growth requires a positive prior value and records "
               "in both periods. Annual growth requires 12 recorded months in each year. "
               "Totals include all selected months, including partial periods.")


def product_view(lines, products, changes, start, end):
    selected = lines[lines["Month"].between(start, end)]
    if not selected.empty:
        summary = reports.profitability(selected, products, ["SKU", "Product", "Category"])
        if not summary.empty:
            chart(px.bar(summary.nlargest(10, "Units"), x="SKU", y="Units",
                         hover_name="Product", title="Best sellers"))
            left, right = st.columns(2)
            for column, label, ranked in [(left, "Highest", summary.head(10)),
                                          (right, "Lowest", summary.tail(10).iloc[::-1])]:
                with column:
                    chart(px.bar(ranked, x="SKU", y="Gross Profit", hover_name="Product",
                                 title=label + " gross profit among sold products"))
            table(summary)
            categories = reports.profitability(selected, products, ["Category"])
            cols = ["Revenue", "COGS", "Gross Profit"]
            chart(px.bar(categories.astype(dict.fromkeys(cols, float)), x="Category",
                         y=cols, barmode="group", title="Category profitability"))
            table(categories)
    else:
        st.info("No product sales in this period.")
    st.subheader("Inventory turnover")
    stock = reports.turnover(products, changes, lines, start, end)
    st.caption("Active products · Turns = units sold / mean opening and closing units. "
               "Balances reverse dated purchases, sales and other posted movements from current stock. "
               "Incomplete histories can distort balances. Invalid or zero averages are blank.")
    if stock["Slow"].isna().any():
        st.warning("Balances and indicators are unavailable where transaction quantities "
                   "disagree with posted stock movements or imply negative balances.")
    st.info(f"{stock['Slow'].sum()} slow-moving products sold less than a quarter of "
            "their closing stock during this period.")
    table(stock.sort_values("Slow", ascending=False))


def expense_view(history, costs):
    monthly = px.line(history, x="Month", y="Expenses", markers=True, title="Monthly expenses")
    if not costs.empty:
        trend, breakdown = st.columns(2)
        with trend:
            chart(monthly)
    else:
        chart(monthly)
        st.info("No recorded expenses for this period.")
        return
    summary = costs.groupby("Category", as_index=False)["Expenses"].sum().sort_values(
        "Expenses", ascending=False)
    total = summary["Expenses"].sum()
    summary["Share %"] = [reports.percent(v, total) for v in summary["Expenses"]]
    with breakdown:
        chart(px.bar(summary, x="Category", y="Expenses", title="Expense breakdown"))
    table(summary)
    table(reports.comparisons(history)[["Month", "Expenses", "Expenses growth %"]])


def demand_view(history, lines, products, horizon):
    # Bridge the current month and deduct only its remaining expected demand.
    current = history["Month"].iat[-1] + pd.offsets.MonthBegin()
    rows = []
    monthly = lines.groupby(["ID", "Month"])["Units"].sum()
    for product in products.loc[products["Active"].astype(bool)].itertuples():
        sales = monthly.loc[product.ID] if product.ID in monthly.index else pd.Series(dtype=float)
        units = sales.reindex(history["Month"], fill_value=0)
        units = units.loc[units.gt(0).idxmax():] if units.gt(0).any() else units.iloc[:0]
        row = {"SKU": product.SKU, "Product": product.Product, "Stock": product.Stock}
        if len(units) >= 3:
            model, path = fc.predict(units, horizon + 1)
            remaining = max(0, path[0] - sales.get(current, 0))
            row.update({"Model": model, "Remaining this month": remaining,
                        "Demand": path[1:].sum(),
                        "Potential shortage": max(0, remaining + path[1:].sum() - product.Stock)})
        else:
            row["Model"] = "Insufficient sales history"
        rows.append(row)
    demand = pd.DataFrame(rows)
    if demand.empty:
        st.info("No active products available.")
        return
    if "Demand" in demand:
        demand = demand.sort_values("Potential shortage", ascending=False)
        chart(px.bar(demand, x="SKU", y=["Demand", "Stock"], barmode="group",
                     hover_name="Product", title="Expected units over horizon vs current stock"))
    else:
        st.warning("No active product has three months of history since its first observed sale.")
    st.subheader("Stock coverage by product")
    if "Potential shortage" in demand:
        st.caption("Largest potential shortages appear first. Blank quantities indicate insufficient history.")
    table(demand)
    st.caption("Recorded sales stand in for demand. After the first sale, months without product sales count "
               "as zero. Shortage includes remaining expected sales this month and assumes no "
               "restocking. Stockouts can hide demand. Independent SKU forecasts may differ "
               "from aggregate units.")


def forecast_view(history, horizon, preferences):
    models, base, trials = _forecast(access.require(), history, horizon + 1)
    sq = preferences.get("language") == "Albanian"
    st.subheader("Supozimet e parashikimit" if sq else "Forecast assumptions")
    st.caption("Lërini të dyja vlerat zero për parashikimin bazë. Ndryshimet vlejnë vetëm për muajt e ardhshëm."
               if sq else "Leave both sliders at zero for the baseline. Changes apply to projected months only.")
    left, right = st.columns(2)
    growth = left.slider("Rritja mujore e të ardhurave (%)" if sq else "Monthly revenue growth adjustment (%)", -20, 30, 0)
    inflation = right.slider("Rritja mujore e shpenzimeve (%)" if sq else "Monthly expense inflation (%)", -10, 20, 0)
    future = pd.date_range(history["Month"].iat[-1] + pd.offsets.MonthBegin(fc.FIRST_DISPLAYED_LEAD),
                           periods=horizon, freq="MS")
    baseline = base.iloc[1:]
    estimates = fc.scenario(baseline, growth, inflation).reset_index(drop=True)
    estimates.insert(0, "Month", future)
    adjusted = growth or inflation
    st.subheader("Adjusted scenario estimates" if adjusted else "Unadjusted forecast estimates")
    metrics(estimates, preferences, forecast=True)
    key = st.selectbox("Historiku dhe parashikimi" if sq else "Historical vs forecast", fc.OUTPUTS)
    fig = go.Figure()
    fig.add_scatter(x=history["Month"], y=history[key].astype(float),
                    mode="lines+markers", name="Closed months")
    fig.add_scatter(x=future, y=estimates[key], name="Adjusted scenario" if adjusted else "Forecast",
                    mode="lines+markers", line={"dash": "dash"})
    radii = [fc.error_radius(trials, key, j + fc.FIRST_DISPLAYED_LEAD) for j in range(horizon)]
    if not adjusted and any(r is not None for r in radii):
        error = pd.Series(radii, dtype=float)
        low = estimates[key] - error
        estimates["Lower · " + key] = low.clip(lower=0) if key in fc.INPUTS else low
        estimates["Upper · " + key] = estimates[key] + error
        fig.data[1].error_y = dict(type="data", symmetric=False, array=error,
                                   arrayminus=estimates[key] - estimates["Lower · " + key])
        st.caption("Ranges use the 90th percentile of absolute rolling errors at each lead. "
                   "These are empirical ranges, with no guaranteed coverage. Blank bounds "
                   "mean fewer than 12 past errors at that lead.")
    else:
        st.caption("Ranges require unadjusted projections and at least 12 past errors per lead.")
    fig.update_layout(title_text=f"{key} · recorded and projected", hovermode="x unified", yaxis_title=key)
    fig.data[1].marker.symbol = "diamond-open"
    chart(fig)
    table(estimates)
    st.subheader("Krahasimi i skenarëve" if sq else "Scenario comparison")
    scenarios = []
    for name, g, e in [("Downside", -10, 10), ("Selected", growth, inflation),
                       ("Upside", 10, -5)]:
        values = fc.scenario(baseline, g, e)
        scenarios.append({"Scenario": name, "Growth %": g, "Inflation %": e,
                          **values[reports.AMOUNTS].sum().to_dict()})
    comparison = pd.DataFrame(scenarios)
    chart(px.bar(comparison, x="Scenario", y="Operating Result", title="Projected operating result"))
    table(comparison)
    st.caption("Monthly adjustments compound from the first displayed month. Revenue changes "
               "scale projected COGS proportionally. Units stay fixed. Gross profit = revenue "
               "less COGS. Operating result also deducts expenses.")
    st.subheader("Saktësia e parashikimit dhe testimi historik" if sq else "Forecast accuracy and backtesting")
    st.caption("Smaller errors indicate closer estimates. Compare each measure at the same forecast lead.")
    st.write(" · ".join(f"{k} — {v}" for k, v in models.items()))
    st.caption("With 3–6 closed months we use the three-month mean. From seven months, "
               "we compare last month, three-month mean and nonnegative linear trend on "
               "the same 3–6 recent targets. Seasonal repetition joins from 19 months. "
               "Lowest two-month-ahead MAE selects one model for the entire path. "
               "Longer leads may favor another model.")
    if trials.empty:
        st.warning("A fourth closed month is needed to test predictions.")
        return
    scores = fc.accuracy(trials)
    st.caption("Each rolling test selects models using only earlier months, then scores "
               "unseen outcomes against the last-value baseline. Scores cover the unadjusted "
               "selection process including fallback, not just today's models. Up to 36 "
               "training windows overlap. Later windows reuse earlier outcomes, so there "
               "is no independent final holdout. "
               "Lead 1 predicts the next month after training. Displayed forecasts start at "
               "lead 2. MAE is average absolute error in money or units. WAPE divides total "
               "absolute error by total absolute actuals and is blank for zero totals.")
    table(scores)
    if scores["Lead"].max() < horizon + 1:
        st.warning("History is too short to evaluate the full horizon.")


def show_future_analytics(preferences=None):
    access.require("read")
    if preferences is None:
        with SessionLocal() as db:
            preferences = get_preferences(db, access.require())
    sq = (preferences or {}).get("language") == "Albanian"
    ui.heading("Analitika e avancuar" if sq else "Advanced analytics",
               "Krahasoni rezultatet dhe shqyrtoni skenarët e ardhshëm." if sq else
               "Compare recorded performance and explore future scenarios.")
    revision = data_revision()
    history, lines, costs = _report(access.require(), revision)
    if history.empty:
        st.info("Nuk ka ende të dhëna." if sq else "Analytics will appear once the business has recorded sales or expenses.")
        return
    sections = {"Performance": "Rezultatet", "Products & inventory": "Produkte dhe inventar",
                "Expenses": "Shpenzimet", "Forecast": "Parashikimi", "Demand & shortages": "Kërkesa dhe mungesat"}
    section = st.radio("Analiza" if sq else "Explore", ["Performance", "Products & inventory", "Expenses",
                                   "Forecast", "Demand & shortages"], horizontal=True,
                       format_func=lambda key: sections[key] if sq else key, key="analysis_sections")
    today = date.today()
    if section in ("Forecast", "Demand & shortages"):
        horizon = st.selectbox("Periudha e parashikimit (muaj)" if sq else "Forecast horizon (months)", fc.HORIZONS, index=1)
        try:
            training = fc.training_window(history, today)
        except ValueError as exc:
            st.warning(str(exc))
            return
        st.caption(f"Using {len(training)} consecutive recorded months through "
                   f"{training['Month'].iat[-1]:%B %Y}. Forecasts start next month, "
                   "skipping the open month. Estimates are uncertain.")
        if len(training) < 12 or horizon > len(training):
            st.warning("Limited history. Long projections and small backtests are less reliable.")
        if not history.loc[history["Month"] < reports.month(today), "Recorded"].all():
            st.warning("Months through the last gap are excluded from training.")
        if len(training) < 19:
            st.caption("Seasonality cannot be evaluated until 19 consecutive months are available.")
        if (training["Transactions"] == 0).any() or (training["Expenses"] == 0).any():
            st.warning("Some months have no sales or zero expenses. Recorded zeros enter "
                       "the models as zero. Verify the underlying coverage.")
        if section == "Forecast":
            forecast_view(training, horizon, preferences)
        else:
            products, _ = _products(access.require(), revision, False)
            demand_view(training, lines, products, horizon)
        return

    months = history["Month"].tolist()
    start, end = months[0], months[-1]
    if len(months) > 1:
        start, end = st.select_slider("Periudha e raportimit" if sq else "Reporting period", months, value=(start, end),
                                      format_func=lambda d: d.strftime("%b %Y"))
    selected = history[history["Month"].between(start, end)]
    if not selected["Recorded"].all():
        st.warning("Months without sales or expenses show zero recorded activity. "
                   "Check for missing records before interpreting trends.")
    if end >= reports.month(today):
        st.caption("The selection includes an open or future month. Comparisons may be partial.")
    if section == "Performance":
        performance(selected, preferences)
    elif section == "Expenses":
        expense_view(selected, costs[costs["Month"].between(start, end)])
    else:
        products, changes = _products(access.require(), revision, True)
        product_view(lines, products, changes, start, end)
