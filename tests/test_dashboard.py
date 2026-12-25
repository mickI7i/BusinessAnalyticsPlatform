import os
import unittest
from datetime import date, datetime
from unittest.mock import patch

from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Query
from sqlalchemy.orm.unitofwork import UOWTransaction

with patch.dict(os.environ, DB_SERVER="offline-test"):
    from database.connection import MaintenanceSession as SessionLocal, data_revision
    from database.models import Expense, Product, Purchase, Sale, SaleItem, StockMovement
    from modules import dashboard


class DashboardTests(unittest.TestCase):
    def setUp(self):
        from tests.legacy_context import owner
        self.enterContext(owner())
        self.enterContext(patch.object(dashboard, "SessionLocal", SessionLocal))

    def test_inclusive_sql_server_dates(self):
        from tests.legacy_context import owner
        self.enterContext(owner(7))
        start = date(2024, 2, 1)
        end = date(2024, 2, 29)
        with SessionLocal(bind=None) as db:
            sales, expenses = dashboard._period_queries(db, 7, start, end)
            sales_sql = sales.statement.compile(dialect=mssql.dialect())
            expenses_sql = expenses.statement.compile(dialect=mssql.dialect())
            self.assertIn("sale_date >=", str(sales_sql))
            self.assertIn("sale_date <", str(sales_sql))
            self.assertEqual(list(sales_sql.params.values()), [
                7, datetime(2024, 2, 1), datetime(2024, 3, 1),
            ])
            self.assertIn("expense_date BETWEEN", str(expenses_sql))
            self.assertEqual(list(expenses_sql.params.values()), [7, start, end])

            for query in dashboard._period_queries(db, 7, None, end):
                self.assertEqual(list(query.statement.compile().params.values()), [7])

    def test_chart_limit_skips_unavailable_data_before_rendering(self):
        product = Product(name="Sample", stock_quantity=2, low_stock_threshold=2)
        frames = dashboard._chart_data([], [Expense(amount=20)], [product])
        with patch.object(dashboard.px, "pie") as pie:
            charts = dashboard._make_charts(
                frames, ["Monthly profit", "Inventory levels", "Expenses by category"], 1
            )
            self.assertEqual(list(charts), ["Inventory levels"])
            pie.assert_not_called()
        self.assertEqual(dashboard._make_charts(frames, [], "All"), {})

    def test_cache_refreshes_only_after_commit(self):
        dashboard._load_dashboard.clear()
        self.addCleanup(dashboard._load_dashboard.clear)

        def load():
            return dashboard._load_dashboard(1, None, date.today(), data_revision())

        with patch.object(Query, "all", return_value=[]) as query:
            load()
            initial_calls = query.call_count
            self.assertGreater(initial_calls, 0)
            with SessionLocal(bind=None) as db:
                db.commit()
                # Suppress SQL execution while exercising real flush/commit events.
                with patch.object(UOWTransaction, "execute"):
                    db.add(Product(id=1))
                    db.flush()
                    db.rollback()
                    load()
                    self.assertEqual(query.call_count, initial_calls)
                    for model in (Sale, SaleItem, Purchase, Product, StockMovement, Expense):
                        with self.subTest(model=model):
                            previous = data_revision()
                            db.add(model(id=1))
                            db.flush()
                            self.assertEqual(previous, data_revision())
                            db.commit()
                            self.assertNotEqual(previous, data_revision())
                            query.reset_mock()
                            load()
                            load()
                            self.assertEqual(query.call_count, initial_calls)
