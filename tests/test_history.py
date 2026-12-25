import csv
import io
import unittest
from datetime import date, datetime
from decimal import Decimal as D
from functools import partial
from unittest.mock import patch

from sqlalchemy import event
from streamlit.testing.v1 import AppTest

from tests.test_financial_audit import fixture
from database.connection import MaintenanceSession as SessionLocal
from database.models import (
    Business, InventoryCostLayer, Product, Purchase, PurchaseItem,
    Sale, SaleItem, StockMovement,
)
from modules import history
from modules.data_import import save_import_records


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = self.enterContext(fixture())
        self.session = partial(SessionLocal, bind=self.engine)
        self.db = db = self.enterContext(self.session())
        for bid in (1, 2):
            db.add(Business(id=bid, name=str(bid)))
            db.add(Product(id=bid, business_id=bid, sku="A_1",
                           name="Tea" if bid == 1 else "Private",
                           cost_price=2, selling_price=5, stock_quantity=0))
            sale = Sale(id=bid, business_id=bid, sale_date=datetime(2025, 1, 31, 23, 59, 59),
                        subtotal=10, vat_amount=1, total=11)
            for cost in (D("1.23"), None):
                sale.items.append(SaleItem(product_id=bid, quantity=1, unit_price=5,
                                           cost_price=2, line_cost=cost, vat_rate=10,
                                           subtotal=5, vat_amount=D(".50"), total=D("5.50")))
            db.add(sale)
            db.add(Purchase(id=bid, business_id=bid, supplier_name="=Vendor", total_cost=4,
                            items=[PurchaseItem(product_id=bid, quantity=2,
                                                unit_cost=2, total_cost=4)]))
            db.add(StockMovement(business_id=bid, product_id=bid, movement_type="Sale",
                                 quantity_change=-2, quantity_after=3, notes="Sale #1"))
        db.commit()
        db.expire_all()

    def records(self, kind, **filters):
        return history.records(self.db, 1, kind, **filters).all()

    def test_inclusive_filter_full_transaction_and_precision(self):
        day = date(2025, 1, 31)
        for term in ("tea", "a_1", "#1"):
            sale, = self.records("Sales", search=term, start=day, end=day)
            row = history.summary_row(sale)
            self.assertEqual((row["Units"], row["COGS"], row["VAT"]), (2, D("3.23"), 1))
        self.assertFalse(self.records("Sales", start=date(2025, 2, 1)))
        self.assertFalse(self.records("Sales", search="a%1"))
        self.assertFalse(self.records("Sales", search="Private"))

    def test_export_and_business_isolation(self):
        for kind in ("Sales", "Purchases", "Movements"):
            with patch.object(history, "SessionLocal", self.session):
                data = history.export_csv(1, kind, search="Tea")
            rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
            self.assertEqual(len(rows), 1)
            self.assertNotIn("Private", str(rows))
            if kind == "Purchases":
                self.assertEqual(rows[0]["Supplier"], "'=Vendor")
            if kind == "Sales":
                self.assertEqual(rows[0]["COGS"], "3.23")
        self.assertFalse(self.records("Purchases", supplier="Other"))

    def test_legacy_balance_and_movement_filter(self):
        move, = self.records("Movements", movement_type="Sale")
        row = history.summary_row(move)
        self.assertEqual((row["Before"], row["Change"], row["After"]), (5, -2, 3))
        self.assertEqual(row["Notes"], "Sale #1")
        self.assertFalse(self.records("Movements", movement_type="Stock In"))

    def test_import_opening_layer_and_exactly_one_movement(self):
        record = dict(sku="B", name="Book", category="", stock_quantity=7,
                      cost_price=D("2.50"), selling_price=5, low_stock_threshold=2)
        save_import_records(self.db, "Products", [record], "books.csv")
        layer = self.db.query(InventoryCostLayer).one()
        self.assertEqual((layer.quantity_remaining, layer.unit_cost), (7, D("2.50")))
        move, = self.records("Movements", movement_type="Import")
        row = history.summary_row(move)
        self.assertEqual((row["Before"], row["After"]), (0, 7))
        self.assertIn("books.csv", row["Notes"])
        self.assertNotEqual(row["Tracking"], history.summary_row(
            self.records("Movements", movement_type="Sale")[0])["Tracking"])

    def test_reject_foreign_product_import(self):
        with self.assertRaises(ValueError):
            save_import_records(self.db, "Sales", [dict(product_id=2, row_number=1,
                invoice_reference=None, sale_date=datetime.now(), unit_price=1,
                quantity=1, cost_price=1, vat_rate=0)], "other.csv")

    def test_adjustments_no_op_and_rollback(self):
        from modules.inventory_costing import post_stock
        db = self.db
        p = db.get(Product, 1)
        post_stock(db, 1, p, "Stock In", 6, unit_cost=2, notes="Count")
        post_stock(db, 1, p, "Set Stock Level", 6)
        post_stock(db, 1, p, "Set Stock Level", 4)
        db.commit()
        self.assertEqual(p.stock_quantity, 4)
        self.assertEqual(db.query(StockMovement).filter_by(product_id=1).count(), 3)
        with self.assertRaises(ValueError):
            post_stock(db, 2, p, "Stock Out", 1)
        def fail(*args):
            raise RuntimeError("movement rejected")
        event.listen(StockMovement, "before_insert", fail)
        self.addCleanup(event.remove, StockMovement, "before_insert", fail)
        with self.assertRaises(RuntimeError):
            post_stock(db, 1, p, "Stock Out", 3)
            db.commit()
        db.rollback()
        self.assertEqual(p.stock_quantity, 4)
        self.assertEqual(db.query(InventoryCostLayer).one().quantity_remaining, 4)
        self.assertEqual(db.query(StockMovement).filter_by(product_id=1).count(), 3)

    def test_history_page_reads_only(self):
        statements = []
        event.listen(self.engine, "before_cursor_execute",
                     lambda conn, cur, sql, *args: statements.append(sql))
        with patch.object(history, "SessionLocal", self.session):
            app = AppTest.from_string("from modules.history import show_history; show_history({})")
            for kind in ("Sales", "Purchases", "Movements"):
                if app.radio:
                    app.radio[0].set_value(kind)
                app.run(timeout=15)
                self.assertFalse(app.exception)
                self.assertTrue(app.dataframe)
                self.assertEqual(app.metric[0].value, "1")
                self.assertLessEqual(len(statements), 6)
                self.assertTrue(all(s.startswith("SELECT") for s in statements))
                statements.clear()

    def test_invalid_links_cannot_expose_foreign_products(self):
        from modules.data_import import build_export_dataframes
        db = self.db
        db.add(StockMovement(business_id=1, product_id=2, movement_type="Sale",
                             quantity_change=-1, quantity_after=0))
        db.add(SaleItem(sale_id=1, product_id=2, quantity=3, unit_price=1, cost_price=1,
                        vat_rate=0, subtotal=3, vat_amount=0, total=3))
        db.commit()
        self.assertEqual(len(self.records("Movements")), 1)
        self.assertEqual(len(self.records("Sales")[0].items), 2)
        for kind in ("Sales", "Stock Movements"):
            db.expire_all()
            frame = build_export_dataframes(db, kind)
            self.assertNotIn("Private", frame["Product Name"].tolist())

    def test_replayed_source_line_rejected_distinct_lines_allowed(self):
        from modules.inventory_costing import post_stock
        db = self.db
        p = db.get(Product, 1)
        post_stock(db, 1, p, "Purchase", 5, source_id=1, unit_cost=2)
        db.commit()
        with self.assertRaises(ValueError):
            post_stock(db, 1, p, "Purchase", 5, source_id=1, unit_cost=2)
        db.rollback()
        for line in (1, 2):
            post_stock(db, 1, p, "Sale", 1, source_id=1, line_number=line)
        db.commit()
        with self.assertRaises(ValueError):
            post_stock(db, 1, p, "Sale", 1, source_id=1, line_number=2)
        db.rollback()
        self.assertEqual(p.stock_quantity, 3)
        self.assertEqual(db.query(StockMovement).filter_by(product_id=1).count(), 4)

    def test_pagination_ties_and_export_beyond_first_page(self):
        db = self.db
        db.add_all(StockMovement(business_id=1, product_id=1, movement_type="Stock In",
                                 quantity_change=1, quantity_after=i,
                                 created_at=datetime(2024, 1, 1)) for i in range(1, 403))
        db.commit()
        with patch.object(history, "SessionLocal", self.session):
            data = history.export_csv(1, "Movements", movement_type="Stock In")
        rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
        self.assertEqual([int(r["After"]) for r in rows], list(range(402, 0, -1)))
        page = history.records(db, 1, "Movements", movement_type="Stock In").offset(25).limit(25)
        self.assertEqual([r.quantity_after for r in page], list(range(377, 352, -1)))

    def test_inventory_preview_batches_layers_without_persisting_estimates(self):
        from modules import inventory
        db = self.db
        db.get(Product, 1).stock_quantity = 4
        db.add_all(Product(business_id=1, name=str(i), sku=str(i), stock_quantity=1,
                           selling_price=5, cost_price=2) for i in range(10))
        db.add(InventoryCostLayer(business_id=2, product_id=1, quantity_received=9,
                                  quantity_remaining=9, unit_cost=30))
        db.commit()
        statements = []
        event.listen(self.engine, "before_cursor_execute",
                     lambda conn, cur, sql, *args: statements.append(sql))
        with patch.object(inventory, "SessionLocal", self.session):
            app = AppTest.from_string("from modules.inventory import show_inventory; show_inventory()")
            app.run(timeout=15)
            self.assertFalse(app.exception)
            self.assertTrue(app.metric[2].value.endswith("28.00"))
        self.assertTrue(all(s.startswith("SELECT") for s in statements))
        self.assertEqual(sum("InventoryCostLayers" in s for s in statements), 1)

    def test_purchase_units_and_filtered_totals(self):
        q = history.records(self.db, 1, "Purchases", search="Tea")
        stats = history.metrics(q, "Purchases", {})
        self.assertEqual(stats["Units purchased"], 2)
        self.assertTrue(stats["Total cost"].endswith("4.00"))

    def test_zero_cost_and_no_movement_for_historical_sales(self):
        save_import_records(self.db, "Sales", [dict(product_id=1, row_number=1,
            invoice_reference="ref", sale_date=datetime(2026, 1, 1), unit_price=1,
            quantity=1, cost_price=1, vat_rate=0)], "history.csv")
        self.assertEqual(len(self.records("Movements")), 1)
        self.assertEqual(self.db.get(Product, 1).stock_quantity, 0)
        item = self.records("Sales")[0].items[0]
        self.assertEqual(history.line_row(item)["COGS"], 1)
        item.line_cost = D("0")
        self.assertEqual(history.line_row(item)["COGS"], 0)

    def test_hash_id_is_exact_even_when_other_notes_contain_it(self):
        self.db.add(StockMovement(business_id=1, product_id=1, movement_type="Sale",
                                  quantity_change=-1, quantity_after=2, notes="Sale #101"))
        self.db.commit()
        self.assertEqual([m.id for m in self.records("Movements", search="#1")], [1])
        self.assertEqual(len(self.records("Movements", search="Sale #101")), 1)
