"""Hand-calculated demo history. No live database connection."""
import unittest
from datetime import datetime
from decimal import Decimal as D

from sqlalchemy import event

from tests.test_financial_audit import fixture
from database.connection import MaintenanceSession as SessionLocal
from database.models import (
    Business, BusinessSettings, Product, Purchase, PurchaseItem, Sale, SaleItem,
    StockMovement, InventoryCostLayer,
)
from modules.inventory_costing import ensure_opening_layer
from modules import reconcile_demo as repair


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.engine = self.enterContext(fixture())
        with SessionLocal(bind=self.engine) as db:
            db.add(Business(id=1, name="Fixture"))
            db.add(BusinessSettings(business_id=1, settings_json="{}", demo_data_loaded=True))
            db.add(Product(id=1, business_id=1, sku="A", name="A", stock_quantity=3,
                           cost_price=10, selling_price=20))
            for key, qty, cost in [(1, 2, 10), (2, 4, 16)]:
                dt = datetime(2024, key, 1)
                db.add(Purchase(id=key, business_id=1, supplier_name="Fixture",
                                purchase_date=dt, total_cost=qty*cost,
                                notes="Generated demo purchase"))
                db.add(PurchaseItem(purchase_id=key, product_id=1, quantity=qty,
                                    unit_cost=cost, total_cost=qty*cost))
                db.add(InventoryCostLayer(id=key, business_id=1, product_id=1,
                                          received_at=dt, quantity_received=qty,
                                          quantity_remaining=qty, unit_cost=cost,
                                          source_type="Purchase", source_id=key))
            # Sale 1 was posted first but has a later business date.
            for key, qty, cost in [(1, 1, 10), (2, 2, 13)]:
                db.add(Sale(id=key, business_id=1, sale_date=datetime(2024, 2, 6-key),
                            subtotal=qty*20, vat_amount=0, total=qty*20))
                db.add(SaleItem(sale_id=key, product_id=1, quantity=qty, unit_price=20,
                                cost_price=cost, vat_rate=0, subtotal=qty*20,
                                vat_amount=0, total=qty*20))
            for key, kind, source, delta, after in [
                (1, "Purchase", 1, 2, 2), (2, "Purchase", 2, 4, 6),
                (3, "Sale", 1, -1, 5), (4, "Sale", 2, -2, 3),
            ]:
                db.add(StockMovement(id=key, business_id=1, product_id=1,
                                     movement_type=kind, quantity_change=delta,
                                     quantity_after=after, notes=f"Demo {kind.lower()} #{source}"))
            db.commit()

    def test_dry_run_ordering_guard_and_repair(self):
        plan = repair.preview(self.engine)
        self.assertEqual([row.proposed for row in plan.layers], [0, 3])
        self.assertEqual(plan.date_cost_differences, 2)
        self.assertEqual(sum(row.proposed * row.unit_cost for row in plan.layers), D("48"))
        with SessionLocal(bind=self.engine) as db:
            with self.assertRaisesRegex(ValueError, "more units"):
                ensure_opening_layer(db, db.get(Product, 1))
        self.assertEqual(plan.review_id, repair.preview(self.engine).review_id)
        repair.apply_reviewed(self.engine, plan.review_id)
        current = repair.preview(self.engine)
        self.assertEqual([row.current for row in current.layers], [0, 3])
        with self.assertRaisesRegex(ValueError, "changed"):
            repair.apply_reviewed(self.engine, plan.review_id)

    def test_reject_unproven_history(self):
        for model, field, value in [
            (InventoryCostLayer, "source_id", 99),
            (InventoryCostLayer, "quantity_remaining", 1),
            (Sale, "sale_date", datetime(2023, 12, 1)),
            (SaleItem, "cost_price", 11),
            (StockMovement, "quantity_after", 9),
            (StockMovement, "notes", "unknown"),
            (Product, "stock_quantity", 4),
        ]:
            with self.subTest(field=field), SessionLocal(bind=self.engine) as db:
                setattr(db.get(model, 1), field, value)
                db.flush()
                with self.assertRaises(ValueError):
                    repair.reconstruct(db)
                db.rollback()

    def test_failure_after_flush_rolls_back_all_layers(self):
        plan = repair.preview(self.engine)

        def interrupt(db, context):
            if any(isinstance(row, InventoryCostLayer) for row in db.dirty):
                raise RuntimeError("interrupt after layer updates")

        event.listen(SessionLocal, "after_flush", interrupt)
        try:
            with self.assertRaisesRegex(RuntimeError, "interrupt"):
                repair.apply_reviewed(self.engine, plan.review_id)
        finally:
            event.remove(SessionLocal, "after_flush", interrupt)
        self.assertEqual(repair.preview(self.engine), plan)
