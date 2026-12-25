"""No live database access. Fixtures use the financial suite's isolated engine."""

import unittest
from datetime import date, datetime
from decimal import Decimal as D
from functools import partial
from unittest.mock import patch

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from tests.test_financial_audit import fixture, SessionLocal
from tests.legacy_context import owner
from database.models import Business, Product, Sale, SaleItem, Expense, StockMovement
from modules import analytics as a, forecasting as f, future_analytics as page


def history(n):
    values = np.arange(n, dtype=float)
    frame = f.scenario({"Revenue": values * 3, "Units": values, "COGS": values,
                        "Expenses": np.zeros(n)})
    frame["Transactions"] = 1
    frame["Recorded"] = True
    frame["Month"] = pd.date_range("2022-01", periods=n, freq="MS")
    return frame


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(owner())

    def test_horizons_and_scenario_identities(self):
        for horizon in f.HORIZONS:
            models, result = f.project(history(12), horizon)
            self.assertEqual(len(result), horizon)
            self.assertEqual(models["Revenue"], "Linear trend")
            adjusted = f.scenario(result, 10, 5)
            self.assertAlmostEqual(adjusted["Revenue"].iat[-1],
                                   (11 + horizon) * 3 * 1.1 ** horizon)
            np.testing.assert_allclose(adjusted["Gross Profit"],
                                       adjusted.Revenue - adjusted.COGS)
            np.testing.assert_allclose(adjusted["Operating Result"],
                                       adjusted["Gross Profit"] - adjusted.Expenses)

    def test_selection_uses_first_displayed_lead_and_equal_mae_windows(self):
        # One-step scoring favors trend here. The two-step baseline wins.
        values = np.array([3, 4, 9, 9, 2, 9, 1, 7, 8, 9, 3], dtype=float)
        errors = []
        for t in range(5, 11):
            train = values[:t - 1]
            slope, intercept = np.polyfit(np.arange(len(train)), train, 1)
            errors.append(np.abs(values[t] - np.array([
                train[-1], train[-3:].mean(), max(0, intercept + slope * t)
            ])))
        self.assertEqual(np.mean(errors, axis=0).argmin(), 0)
        for steps in (1, 2, 4, 7, 13):
            name, path = f.predict(values, steps)
            self.assertEqual(name, "Last month")
            np.testing.assert_array_equal(path, np.repeat(values[-1], steps))
        self.assertEqual(f.predict(np.arange(6), 2)[0], "3-month mean")
        self.assertEqual(f.predict(np.arange(7), 2)[0], "Linear trend")

    def test_open_month_and_year_boundary(self):
        data = history(14)
        data.loc[11:, "Revenue"] = 999999
        for day in (1, 31):
            train = f.training_window(data, date(2022, 12, day))
            self.assertEqual(train.Month.iat[-1], pd.Timestamp("2022-11"))
            self.assertEqual(train.Revenue.max(), 30)
            for horizon in f.HORIZONS:
                with patch.object(page, "st") as ui, patch.object(page, "metrics"), \
                        patch.object(page, "chart"), patch.object(page, "table") as table:
                    ui.columns.return_value = (ui, ui)
                    ui.slider.return_value = 0
                    ui.selectbox.return_value = "Revenue"
                    page.forecast_view(train, horizon, {})
                    result = table.call_args_list[0].args[0]
                    self.assertEqual(list(result.Month),
                                     list(pd.date_range("2023-01", periods=horizon, freq="MS")))
                    self.assertAlmostEqual(result.Revenue.iat[0], 36)

    def test_intervals_only_for_supported_unadjusted_leads(self):
        with patch.object(page, "st") as ui, patch.object(page, "metrics"), \
                patch.object(page, "chart"), patch.object(page, "table") as table:
            ui.columns.return_value = (ui, ui)
            ui.selectbox.return_value = "Revenue"
            for adjustment in (0, 5):
                ui.slider.return_value = adjustment
                page.forecast_view(history(16), 3, {})
                frame = table.call_args_list[-3].args[0]
                if adjustment:
                    self.assertNotIn("Lower · Revenue", frame)
                else:
                    self.assertEqual(frame["Lower · Revenue"].notna().tolist(), [True, False, False])

    def test_closed_month_gap_and_stale_history(self):
        data = history(10)
        data.loc[4, "Recorded"] = False
        self.assertEqual(len(f.training_window(data, date(2022, 10, 5))), 4)
        for today in [date(2022, 8, 1), date(2022, 12, 1), date(2022, 1, 1)]:
            with self.assertRaises(ValueError):
                f.training_window(data, today)
        for values in ([], [1, 2], [1, np.nan, 3]):
            with self.assertRaises(ValueError):
                f.predict(values, 1)

    def test_rolling_origin_has_no_future_leakage(self):
        data = history(16)
        original = f.backtest(data, 6)
        self.assertTrue((original.Through < original.Target).all())
        data.loc[8:, "Revenue"] = 99999
        changed = f.backtest(data, 6)
        early = original.Through < data.Month.iat[8]
        pd.testing.assert_frame_equal(original.loc[early, ["Estimate", "Last month"]],
                                      changed.loc[early, ["Estimate", "Last month"]])
        self.assertFalse(original.Actual.equals(changed.Actual))

    def test_metrics_and_interval_support(self):
        trials = f.backtest(history(16), 4)
        metrics = f.accuracy(trials)
        self.assertTrue(metrics.loc[metrics.Measure == "Expenses", "Estimate WAPE %"].isna().all())
        units = metrics[(metrics.Measure == "Units") & (metrics.Lead == 2)].iloc[0]
        self.assertEqual(units["Last month MAE"], 2)
        self.assertAlmostEqual(units["Last month WAPE %"], 2400 / sum(range(4, 16)))
        self.assertIsNotNone(f.error_radius(trials, "Revenue", 2))
        self.assertIsNone(f.error_radius(trials, "Revenue", 3))
        self.assertTrue(f.backtest(history(3), 1).empty)

    def test_seasonal_and_nonnegative(self):
        values = [1, 6, 4, 9, 2, 4, 6, 5, 8, 3, 2, 3] * 2
        model, path = f.predict(values, 12)
        self.assertEqual(model, "Seasonal (12)")
        np.testing.assert_array_equal(path, values[:12])
        self.assertTrue((f.predict(range(12, 0, -1), 12)[1] >= 0).all())

    def test_comparable_years_and_missing_months(self):
        data = history(24)
        yearly = a.comparisons(data, True)
        self.assertAlmostEqual(yearly["Revenue growth %"].iat[1], 14400 / 66)
        self.assertAlmostEqual(yearly["Gross margin %"].iat[1], 200 / 3)
        data.loc[1, "Recorded"] = False
        self.assertTrue(pd.isna(a.comparisons(data, True)["Revenue growth %"].iat[1]))
        self.assertTrue(pd.isna(a.comparisons(data)["Revenue growth %"].iat[2]))
        self.assertIsNone(a.percent(1, 0))


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.session = partial(SessionLocal, bind=self.enterContext(fixture()))
        with self.session() as db:
            for bid in (1, 2):
                db.add(Business(id=bid, name=str(bid)))
                db.add(Product(id=bid, business_id=bid, sku="A", name=str(bid),
                               stock_quantity=20, cost_price=9, selling_price=10))
                for m in (1, 3, 4, 5, 6):
                    sale = Sale(business_id=bid, sale_date=datetime(2024, m, 1),
                                subtotal=30, vat_amount=6, total=36)
                    sale.items.append(SaleItem(product_id=bid, quantity=3, unit_price=10,
                                               cost_price=D("1.33"), line_cost=4 if m != 1 else None,
                                               subtotal=30, vat_rate=20, vat_amount=6, total=36))
                    db.add(sale)
                db.add(Expense(business_id=bid, expense_date=date(2024, 5, 1),
                               amount=5, category="Rent", description="Lease"))
                db.add(StockMovement(business_id=bid, product_id=bid, movement_type="Sale",
                                     quantity_after=20, quantity_change=-15))
            db.commit()

    def test_scoped_ledger_and_rankings(self):
        self.enterContext(owner(2))
        with self.session() as db:
            monthly, lines, costs = a.load_report(db, 2)
            products = a.catalog(db, 2)
        self.assertEqual(monthly[a.AMOUNTS].sum().tolist(),
                         [150, D("19.99"), 5, D("130.01"), D("125.01")])
        self.assertFalse(monthly.Recorded.iat[1])
        self.assertEqual(costs.Expenses.sum(), 5)
        self.assertEqual(set(lines.ID), {2})
        self.assertEqual(products.Product.tolist(), ["2"])
        for group in (["SKU"], ["Category"]):
            self.assertEqual(a.profitability(lines, products, group)["Gross Profit"].iat[0],
                             D("130.01"))

    def test_turnover_and_unmatched_imports(self):
        with self.session() as db:
            monthly, lines, _ = a.load_report(db, 1)
            products = a.catalog(db, 1)
            changes = a.stock_changes(db, 1)
        end = monthly.Month.iat[-1]
        result = a.turnover(products, changes, lines, end, end).iloc[0]
        self.assertEqual(result["Opening"], 23)
        self.assertAlmostEqual(result["Turns"], 3 / 21.5)
        self.assertTrue(result["Slow"])
        invalid = a.turnover(products, changes, lines.iloc[1:], end, end)
        self.assertTrue(invalid["Turns"].isna().all())

    def test_sections_and_cached_reruns(self):
        with patch.object(page, "SessionLocal", self.session), patch.object(page, "date") as clock:
            clock.today.return_value = date(2024, 7, 1)
            with patch.object(a, "load_report", wraps=a.load_report) as loader:
                app = AppTest.from_string(
                    "from modules.future_analytics import show_future_analytics; "
                    "show_future_analytics({'currency_symbol':'EUR'})", default_timeout=15).run()
                for label in app.radio[0].options:
                    app.radio[0].set_value(label).run()
                    self.assertFalse(app.exception)
                    if label == "Forecast":
                        for horizon in f.HORIZONS:
                            app.selectbox[0].set_value(horizon).run()
                            self.assertFalse(app.exception)
                            self.assertEqual(len(app.dataframe[0].value), horizon)
                            self.assertEqual(app.dataframe[0].value.Month.iat[0], pd.Timestamp("2024-08"))
                self.assertEqual(loader.call_count, 1)

    def test_shortage_uses_remaining_current_demand(self):
        data = history(6)
        months = list(data.Month) + [pd.Timestamp("2022-07")]
        lines = pd.DataFrame({"ID": 1, "Month": months, "Units": [5] * 6 + [3]})
        with self.session() as db:
            products = a.catalog(db, 1)
        with patch.object(page, "table") as table, patch.object(page, "chart"), patch.object(page, "st"):
            page.demand_view(data, lines, products, 6)
        row = table.call_args.args[0].iloc[0]
        self.assertEqual(row["Demand"], 30)
        self.assertEqual(row["Remaining this month"], 2)
        self.assertEqual(row["Potential shortage"], 12)

    def test_expense_only_business(self):
        self.enterContext(owner(3))
        with self.session() as db:
            db.add(Business(id=3, name="No sales"))
            db.add(Expense(business_id=3, amount=17, category="Rent", description="Lease"))
            db.commit()
            data, lines, _ = a.load_report(db, 3)
            products = a.catalog(db, 3)
            stamp = data.Month.iat[0]
            self.assertTrue(a.turnover(products, a.stock_changes(db, 3), lines, stamp, stamp).empty)
            self.assertEqual(data["Operating Result"].iat[0], -17)
            self.assertIsNone(a.comparisons(data)["Gross margin %"].iat[0])
            with patch.object(page, "st") as ui:
                page.demand_view(data, lines, products, 1)
                ui.info.assert_called_once()
