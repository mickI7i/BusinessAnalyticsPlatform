"""Financial invariants. All writes are confined to a fresh in-memory database."""
import os
import unittest
from contextlib import contextmanager
from datetime import date
from decimal import Decimal as D
from functools import partial
from unittest.mock import patch

from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

with patch.dict(os.environ, DB_SERVER="offline-test"):
    from database.connection import MaintenanceSession as SessionLocal, data_revision
    from database.models import (
        Base, Business, BusinessSettings, InventoryCostLayer, InventorySettings,
        Product, Purchase, Sale, StockMovement,
    )
    from modules import dashboard, demo_data, purchases, reconcile_demo, sales
    from modules.inventory_costing import (
        consume_stock, get_cost_layers, inventory_valuation, money, receive_stock,
    )


@contextmanager
def fixture():
    # AppTest executes page code on a worker thread.
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    try:
        Base.metadata.create_all(engine)
        from tests.legacy_context import owner
        with owner():
            yield engine
    finally:
        engine.dispose()


class FinancialTests(unittest.TestCase):
    def setUp(self):
        self.bind = self.enterContext(fixture())
        self.session = partial(SessionLocal, bind=self.bind)
        for module in (sales, purchases, dashboard):
            self.enterContext(patch.object(module, "SessionLocal", self.session))
        with self.session() as db:
            db.add(Business(id=1, name="Fixture"))
            db.commit()

    def product(self, db, sku="A", price="10.00"):
        product = Product(business_id=1, sku=sku, name=sku, cost_price=D("2"),
                          selling_price=D(price), stock_quantity=0)
        db.add(product)
        db.flush()
        return product

    def test_cost_methods_and_full_depletion(self):
        # 2 x 10 + 4 x 16 = 84. Selling three leaves three.
        with self.session() as db:
            for method, cost, remaining in [
                ("FIFO", 36, [3]), ("LIFO", 48, [2, 1]),
                ("Weighted Average", 42, [1, 2]),
            ]:
                with self.subTest(method=method):
                    p = self.product(db, method)
                    receive_stock(db, p, 2, 10)
                    receive_stock(db, p, 4, 16)
                    self.assertEqual(consume_stock(db, p, 3, method), (cost, cost // 3))
                    self.assertEqual([x.quantity_remaining for x in get_cost_layers(db, p.id)],
                                     remaining)
                    self.assertEqual(inventory_valuation(db, p), (3, 84 - cost))
                    self.assertEqual(consume_stock(db, p, 3, method)[0], 84 - cost)
                    self.assertEqual(inventory_valuation(db, p), (0, 0))
                    self.assertEqual(p.stock_quantity, 0)
                    with self.assertRaisesRegex(ValueError, "Not enough stock"):
                        consume_stock(db, p, 1, method)

    def test_half_up_and_rollback(self):
        self.assertEqual(money("1.005"), D("1.01"))
        self.assertEqual(money("-1.005"), D("-1.01"))
        before = data_revision()
        with self.session() as db:
            receive_stock(db, self.product(db), 3, D("1.005"))
            db.rollback()
            self.assertEqual(db.query(Product).count(), 0)
            self.assertEqual(db.query(InventoryCostLayer).count(), 0)
        self.assertEqual(data_revision(), before)

    def render(self, app):
        app.run(timeout=20)
        self.assertFalse(app.exception)
        self.assertFalse(app.error)

    def sell(self, cart):
        app = AppTest.from_string("from modules.sales import show_sales; show_sales({})")
        app.session_state["sales_cart"] = [
            dict(product_id=pid, quantity=qty, vat_rate=rate) for pid, qty, rate in cart
        ]
        self.render(app)
        next(b for b in app.button if b.label == "Complete Sale").click()
        self.render(app)

    def snapshot(self):
        return dashboard._load_dashboard(1, None, date.today(), data_revision())

    def test_purchase_sale_cache_and_movements(self):
        with self.session() as db:
            pid = self.product(db).id
            db.commit()
        queries = []

        def count(conn, cursor, sql, *args):
            queries.append(sql)

        event.listen(self.bind, "before_cursor_execute", count)
        self.addCleanup(event.remove, self.bind, "before_cursor_execute", count)
        self.assertEqual(self.snapshot()["inventory_value"], 0)
        queries.clear()
        self.snapshot()
        self.assertEqual(len(queries), 0)
        before = data_revision()
        app = AppTest.from_string("from modules.purchases import show_purchases; show_purchases()")
        self.render(app)
        app.text_input[0].set_value("Fixture")
        app.number_input[0].set_value(5)
        app.number_input[1].set_value(3.25)
        app.button[0].click()
        self.render(app)
        self.assertNotEqual(data_revision(), before)
        self.assertEqual(self.snapshot()["inventory_value"], 10)  # 5 x catalog cost
        with self.session() as db:
            buy = db.query(Purchase).one()
            self.assertEqual(buy.total_cost, D("16.25"))
            self.assertEqual(buy.items[0].quantity, 5)
            self.assertEqual(db.query(InventoryCostLayer).one().source_id, buy.id)
            self.assertEqual(inventory_valuation(db, db.get(Product, pid)), (5, D("16.25")))
        before = data_revision()
        self.sell([(pid, 2, 18)])
        self.assertNotEqual(data_revision(), before)
        queries.clear()
        data = self.snapshot()
        self.assertEqual(len(queries), 4)  # No per-line queries for stored costs.
        self.assertEqual((data["transactions"], data["units"], data["revenue"],
                          data["vat"], data["cogs"], data["inventory_value"]),
                         (1, 2, 20, D("3.60"), D("6.50"), 6))
        queries.clear()
        self.snapshot()
        self.assertFalse(queries)
        with self.session() as db:
            p = db.get(Product, pid)
            self.assertEqual(p.stock_quantity, 3)
            self.assertEqual(inventory_valuation(db, p), (3, D("9.75")))
            moves = db.query(StockMovement).order_by(StockMovement.id)
            self.assertEqual([(m.movement_type, m.quantity_change, m.quantity_after)
                              for m in moves], [("Purchase", 5, 5), ("Sale", -2, 3)])

    def mixed_sale(self, prices):
        cart = []
        with self.session() as db:
            for sku, rate, price in zip("ABC", (0, 8, 18), prices):
                p = self.product(db, sku, price)
                receive_stock(db, p, 2, 1)
                cart.append((p.id, 1, rate))
            db.commit()
        self.sell(cart)

    def test_mixed_rates_and_products(self):
        self.mixed_sale(["5.00", "12.50", "19.99"])
        with self.session() as db:
            sale = db.query(Sale).one()
            self.assertEqual({x.vat_rate: x.vat_amount for x in sale.items},
                             {0: D("0"), 8: D("1"), 18: D("3.60")})
            self.assertEqual((sale.subtotal, sale.vat_amount, sale.total),
                             (D("37.49"), D("4.60"), D("42.09")))

    def test_weighted_repeated_sales_reload_and_method_switch(self):
        with self.session() as db:
            for final in ("Weighted Average", "FIFO", "LIFO"):
                p = self.product(db, final)
                receive_stock(db, p, 1, 1)
                receive_stock(db, p, 2, 1000)
                consumed = D(0)
                for i in range(3):
                    method = "Weighted Average" if i < 2 else final
                    cost, _ = consume_stock(db, p, 1, method)
                    consumed += cost
                    db.commit()
                    db.expire_all()
                    self.assertEqual(cost, 667)
                    self.assertEqual(inventory_valuation(db, p), (2 - i, 2001 - consumed))
                    self.assertTrue(all(x.quantity_remaining >= 0 for x in
                                        db.query(InventoryCostLayer)))
                self.assertEqual(consumed, 2001)

    def test_import_half_cent_vat_and_legacy_cost(self):
        import pandas as pd
        from modules.data_import import save_import_records, validate_import_rows
        with self.session() as db:
            p = self.product(db)
            rows = [dict(sku=p.sku, sale_date=date.today(), invoice_reference="A",
                          unit_price=D(price), quantity=1, vat_rate=D(rate), cost_price=D("1.23"))
                     for price, rate in [("0.245", 18), ("1.05", 8), ("5", 0)]]
            lines, errors = validate_import_rows(
                db, "Sales", pd.DataFrame(rows), {key: key for key in rows[0]}
            )
            self.assertFalse(errors)
            self.assertEqual(lines[0]["unit_price"], D("0.25"))
            self.assertEqual(save_import_records(db, "Sales", lines, "fixture"), 3)
            sale = db.query(Sale).one()
            self.assertEqual((sale.vat_amount, sale.total), (D("0.13"), D("6.43")))
            self.assertEqual(sum(i.total for i in sale.items), sale.total)
            self.assertTrue(all(i.line_cost is None for i in sale.items))
            self.assertEqual(self.snapshot()["cogs"], D("3.69"))

    def test_weighted_average_conserves_value_at_high_cost_spread(self):
        with self.session() as db:
            p = self.product(db)
            receive_stock(db, p, 1, 1)
            receive_stock(db, p, 2, 1000)
            cost, _ = consume_stock(db, p, 1, "Weighted Average")
            self.assertEqual(cost, 667)
            self.assertEqual(inventory_valuation(db, p), (2, D("1334.00")))

    def test_weighted_sale_and_inventory_screen(self):
        from modules import inventory
        with self.session() as db:
            p = self.product(db)
            db.add(InventorySettings(business_id=1, costing_method="Weighted Average"))
            receive_stock(db, p, 1, 1)
            receive_stock(db, p, 2, 1000)
            db.commit()
        self.sell([(p.id, 1, 18)])
        self.assertEqual(self.snapshot()["cogs"], 667)
        with patch.object(inventory, "SessionLocal", self.session):
            app = AppTest.from_string("from modules.inventory import show_inventory; show_inventory()")
            self.render(app)
            metrics = {m.label: m.value for m in app.metric}
            self.assertEqual(metrics["Units in Stock"], "2")
            self.assertEqual(metrics["Inventory Value"], "\u20ac1,334.00")

    def test_average_sale_display_uses_half_up(self):
        with self.session() as db:
            for amount in (D("1.00"), D("1.01")):
                db.add(Sale(business_id=1, subtotal=amount, vat_amount=0, total=amount))
            db.commit()
        from modules.app_settings import format_money
        self.assertEqual(format_money(D("1.005"), {}), "\u20ac1.01")
        self.assertEqual(self.snapshot()["average_sale"], D("1.01"))
        self.assertEqual(dashboard._money(self.snapshot()["average_sale"]), "€1.01")

    def test_invoice_vat_reconciles_to_lines(self):
        self.mixed_sale(["5.00", "1.05", "1.02"])
        with self.session() as db:
            sale = db.query(Sale).one()
            self.assertEqual(sale.vat_amount, sum(x.vat_amount for x in sale.items))
            self.assertEqual(sale.total, sum(x.total for x in sale.items))
            self.assertEqual((sale.vat_amount, sale.total), (D("0.26"), D("7.33")))

    def test_reported_cost_preserves_fifo_line_cost(self):
        with self.session() as db:
            p = self.product(db)
            receive_stock(db, p, 2, 10)
            receive_stock(db, p, 1, 11)
            db.commit()
        self.sell([(p.id, 3, 0)])
        self.assertEqual(self.snapshot()["cogs"], 31)
        from modules import finance, future_analytics
        with self.session() as db:
            item = db.query(Sale).one().items[0]
            self.assertEqual((item.cost_price, item.line_cost), (D("10.33"), 31))
            self.assertEqual(future_analytics.load_monthly_data(db)["COGS"].sum(), 31)
        with patch.object(finance, "SessionLocal", self.session):
            app = AppTest.from_string("from modules.finance import show_financial_reports; show_financial_reports()")
            self.render(app)
            self.assertEqual(next(m.value for m in app.metric if m.label == "Cost of Goods Sold"), "\u20ac31.00")

        with patch.object(future_analytics, "SessionLocal", self.session):
            app = AppTest.from_string(
                "from modules.future_analytics import show_future_analytics; "
                "show_future_analytics({'currency_symbol': 'EUR '})")
            self.render(app)
            self.assertEqual(next(m.value for m in app.metric if m.label == "Total COGS"), "EUR 31.00")
        frames = self.snapshot()["frames"]
        self.assertEqual(frames["Monthly profit"]["COGS"].sum(), 31)
        self.assertIn("Top products", dashboard._make_charts(frames, dashboard.CHART_OPTIONS, "All"))

    def test_weighted_cent_residual_and_restock(self):
        with self.session() as db:
            p = self.product(db)
            receive_stock(db, p, 1, D("0.01"))
            receive_stock(db, p, 1, 0)
            self.assertEqual(consume_stock(db, p, 1, "Weighted Average")[0], D("0.01"))
            self.assertEqual(inventory_valuation(db, p), (1, 0))
            receive_stock(db, p, 6, D("9.91"))
            balance = D("59.46")
            for qty in (2, 1, 3, 1):
                expected = money(balance * qty / p.stock_quantity)
                self.assertEqual(consume_stock(db, p, qty, "Weighted Average")[0], expected)
                balance -= expected
                db.expire_all()
                self.assertEqual(inventory_valuation(db, p), (p.stock_quantity, balance))
                self.assertTrue(all(x.remaining_value >= 0 and x.quantity_remaining >= 0
                                    for x in db.query(InventoryCostLayer)))
            self.assertEqual(balance, 0)

    def test_weighted_allocation_many_receipts(self):
        with self.session() as db:
            p = self.product(db)
            for cost in ("0.00", "0.01", "3.27", "99.99", "10000.02", "0.03", "1.01"):
                receive_stock(db, p, 1, D(cost))
            balance = D("10104.33")
            for remaining in range(6, -1, -1):
                cost, _ = consume_stock(db, p, 1, "Weighted Average")
                self.assertEqual(cost, money(balance / (remaining + 1)))
                balance -= cost
                db.expire_all()
                self.assertEqual(inventory_valuation(db, p), (remaining, balance))
                for layer in db.query(InventoryCostLayer):
                    self.assertGreaterEqual(layer.quantity_remaining, 0)
                    self.assertGreaterEqual(layer.remaining_value, 0)
                    if not layer.quantity_remaining:
                        self.assertEqual(layer.remaining_value, 0)

    def test_migration_rejects_incompatible_column(self):
        from database.migrate_precision import migrate
        with self.bind.begin() as c:
            c.exec_driver_sql("ALTER TABLE SaleItems DROP COLUMN line_cost")
            c.exec_driver_sql("ALTER TABLE InventoryCostLayers DROP COLUMN remaining_value")
            c.exec_driver_sql("ALTER TABLE InventoryCostLayers ADD remaining_value INTEGER")
        with self.assertRaisesRegex(ValueError, "remaining_value"):
            migrate(self.bind)
        with self.bind.connect() as c:
            self.assertNotIn("line_cost", c.exec_driver_sql("SELECT * FROM SaleItems").keys())

    def test_migration_preserves_legacy_rows_and_repeats(self):
        from database.migrate_precision import migrate
        with self.bind.begin() as c:
            for table, column in [("SaleItems", "line_cost"), ("InventoryCostLayers", "remaining_value")]:
                c.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN {column}")
            c.exec_driver_sql("INSERT INTO SaleItems (id,sale_id,product_id,quantity,unit_price,cost_price,"
                              "vat_rate,subtotal,vat_amount,total) VALUES (1,1,1,3,12,10.33,18,36,6.48,42.48)")
            c.exec_driver_sql("INSERT INTO InventoryCostLayers (business_id,product_id,received_at,"
                              "quantity_received,quantity_remaining,unit_cost,source_type) "
                              "VALUES (1,1,CURRENT_TIMESTAMP,3,2,10,'Purchase')")
        self.assertEqual(len(migrate(self.bind)), 2)
        self.assertEqual(migrate(self.bind), [])
        from database.models import SaleItem
        with self.session() as db:
            item = db.query(SaleItem).one()
            self.assertEqual((item.line_cost, item.cogs, item.total), (None, D("30.99"), D("42.48")))
            item.line_cost = D("0.00")
            self.assertEqual(item.cogs, 0)
            lot = db.query(InventoryCostLayer).one()
            self.assertEqual((lot.remaining_value, lot.quantity_remaining, lot.unit_cost), (None, 2, 10))

    def test_demo_layers_follow_stock(self):
        class AuditDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 12, 20)

        with self.session() as db, patch.object(demo_data, "date", AuditDate):
            db.add(BusinessSettings(business_id=1, settings_json="{}", demo_data_loaded=False))
            db.add(InventorySettings(business_id=1, costing_method="LIFO"))
            demo_data.load_demo_dataset(db)
            db.expire_all()
            self.assertEqual(db.query(InventorySettings).one().costing_method, "LIFO")
            layers = db.query(InventoryCostLayer).all()
            self.assertEqual(len(layers), 120)
            self.assertEqual(sum(x.quantity_remaining for x in layers), 5053)
            self.assertEqual(sum(x.quantity_remaining * x.unit_cost for x in layers),
                             D("105531.26"))
            balances = {}
            for m in db.query(StockMovement).order_by(StockMovement.id):
                balances[m.product_id] = balances.get(m.product_id, 0) + m.quantity_change
                self.assertEqual(balances[m.product_id], m.quantity_after)
            for layer in layers:
                self.assertEqual(layer.received_at, db.get(Purchase, layer.source_id).purchase_date)
            for p in db.query(Product):
                self.assertEqual(p.stock_quantity, balances[p.id])
                self.assertEqual(sum(x.quantity_remaining for x in get_cost_layers(db, p.id)),
                                 p.stock_quantity)
            from modules import future_analytics
            history = future_analytics.load_monthly_data(db)
            self.assertEqual(len(history), 12)
            self.assertEqual(history["COGS"].sum(), D("32576.88"))
            self.assertEqual(history["Operating Result"].sum(), D("9557.22"))
            with patch.object(future_analytics, "SessionLocal", self.session):
                app = AppTest.from_string(
                    "from modules.future_analytics import show_future_analytics; "
                    "show_future_analytics({'currency_symbol': 'EUR '})")
                self.render(app)
                self.assertEqual(next(m.value for m in app.metric if m.label == "Total COGS"),
                                 "EUR 32,576.88")
            invoices = db.query(Sale).all()
            self.assertEqual(sum(i.line_cost for sale in invoices for i in sale.items), D("32576.88"))
            for sale in invoices:
                self.assertEqual(sum(i.vat_amount for i in sale.items), sale.vat_amount)
                self.assertEqual(sum(i.total for i in sale.items), sale.total)
            correct = reconcile_demo.reconstruct(db)
            self.assertEqual((correct.invoice_count, correct.movement_count), (297, 718))
            self.assertTrue(all(x.current == x.proposed for x in correct.layers))

            # Reproduce the old defect only in this in-memory fixture.
            for layer in layers:
                layer.quantity_remaining = layer.quantity_received
            db.commit()
        plan = reconcile_demo.preview(self.bind)
        self.assertEqual(sum(x.current != x.proposed for x in plan.layers), 32)
        self.assertEqual(reconcile_demo.apply_reviewed(self.bind, plan.review_id), correct)

    def test_interrupted_demo_generation_rolls_back(self):
        def interrupt(db, context):
            if any(isinstance(x, InventoryCostLayer) and x.quantity_remaining < x.quantity_received
                   for x in db.dirty):
                raise RuntimeError("interrupted after consumption")

        with self.session() as db:
            event.listen(db, "after_flush", interrupt)
            with self.assertRaisesRegex(RuntimeError, "interrupted after consumption"):
                demo_data.load_demo_dataset(db)
            db.rollback()
        with self.session() as db:
            for model in (Product, Purchase, Sale, InventoryCostLayer, StockMovement):
                self.assertEqual(db.query(model).count(), 0)
