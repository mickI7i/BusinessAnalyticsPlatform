"""Presentation checks use temporary business data and the real role policy."""
import json
from pathlib import Path
import secrets
from datetime import datetime

from streamlit.testing.v1 import AppTest
from tests import test_security as fixtures
from database import auth
from database.connection import MaintenanceSession
from database.identity import Account, Membership
from database.migrate_identity import migrate
from database.models import BusinessSettings, Expense, Product, Sale, SaleItem
from modules import dashboard


class PresentationTests(fixtures.Isolated):
    def setUp(self):
        super().setUp()
        migrate(self.engine)
        with MaintenanceSession.begin() as db:
            db.add(Account(id=1, email="ui@example.invalid", sharing_code=secrets.token_hex(16),
                           password_hash=auth._hash(secrets.token_urlsafe(24))))
            db.flush()
            db.add(Membership(id=1, business_id=1, user_id=1, role="Owner"))
            db.add(Product(name="Widget", sku="A", business_id=1, cost_price=1,
                           selling_price=3, stock_quantity=4))
            db.add(Expense(business_id=1, amount=19, category="Rent", description="Office"))
            self.token = auth._issue(db, 1)
        self.app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                     default_timeout=20)
        self.app.session_state["_login_token"] = self.token

    def test_albanian_overview_and_navigation(self):
        with MaintenanceSession.begin() as db:
            db.add(BusinessSettings(business_id=1, settings_json='{"language":"Albanian"}'))
        app = self.app.run()
        self.assertFalse(app.exception)
        self.assertIn("Pasqyra", app.title[0].value)
        self.assertIn("Shpenzimet", [m.label for m in app.metric])
        self.assertTrue(any("Cilësimet" in name for name in app.sidebar.radio[0].options))
        self.assertIn("Dil", [b.label for b in app.sidebar.button])

    def test_chart_layouts_and_empty_selection(self):
        app = self.app.run()
        for name in ("Horizontal carousel", "Two columns", "Compact", "One column"):
            app.selectbox(key="dashboard_layout_selection").set_value(name)
            next(b for b in app.button if b.label == "Apply appearance").click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.get("plotly_chart")), 2)
        app.multiselect(key="dashboard_chart_selection").set_value([])
        next(b for b in app.button if b.label == "Apply appearance").click().run()
        self.assertFalse(app.get("plotly_chart"))
        self.assertTrue(any("chart" in msg.value.lower() for msg in app.info))

    def test_chart_background_and_loss_display(self):
        app = self.app.run()
        self.assertIn("-19.00", next(m.value for m in app.metric if m.label == "Operating result"))
        frames = dashboard._chart_data([], [Expense(category="Rent", amount=19)], [])
        fig = dashboard._make_charts(frames, ["Expenses by category"], 1)["Expenses by category"]
        self.assertEqual(fig.layout.paper_bgcolor, "rgba(0,0,0,0)")
        self.assertEqual(fig.layout.plot_bgcolor, "rgba(0,0,0,0)")

    def test_all_charts_and_owner_layout_persistence(self):
        with MaintenanceSession.begin() as db:
            db.add(Sale(id=1, business_id=1, sale_date=datetime(2025, 1, 15),
                        subtotal=3, vat_amount=0.54, total=3.54))
            db.flush()
            db.add(SaleItem(sale_id=1, product_id=1, quantity=1, unit_price=3,
                            cost_price=1, vat_rate=18, subtotal=3, vat_amount=0.54, total=3.54))
        app = self.app.run()
        app.selectbox(key="dashboard_count_selection").set_value("All")
        next(b for b in app.button if b.label == "Apply appearance").click().run()
        titles = set()
        for _ in range(4):
            self.assertFalse(app.exception)
            titles.update(c.proto.alt for c in app.get("plotly_chart"))
            next(b for b in app.button if b.label == "Next").click().run()
        self.assertEqual(len(titles), 8)
        app.selectbox(key="dashboard_layout_selection").set_value("Two columns")
        next(b for b in app.button if b.label == "Save dashboard appearance").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.get("plotly_chart")), 8)
        with MaintenanceSession() as db:
            saved = json.loads(db.query(BusinessSettings).one().settings_json)
            self.assertEqual(saved["dashboard_layout"], "Two columns")
            self.assertEqual(saved["dashboard_chart_count"], "All")

    def test_viewer_can_preview_but_cannot_save_shared_layout(self):
        with MaintenanceSession.begin() as db:
            db.get(Membership, 1).role = "Viewer"
        app = self.app.run()
        self.assertTrue(next(b for b in app.button if b.label == "Save dashboard appearance").disabled)
        app.multiselect(key="dashboard_chart_selection").set_value(["Inventory levels"])
        next(b for b in app.button if b.label == "Apply appearance").click().run()
        self.assertEqual(len(app.get("plotly_chart")), 1)
        with MaintenanceSession() as db:
            self.assertEqual(db.query(BusinessSettings).count(), 0)

    def test_save_feedback_survives_one_refresh(self):
        app = self.app.run()
        app.sidebar.radio[0].set_value("Purchases").run()
        app.main.text_input[0].set_value("Fixture")
        next(b for b in app.button if b.label == "Save Purchase").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("added to stock" in msg.value for msg in app.success))
        app.run()
        self.assertFalse(any("added to stock" in msg.value for msg in app.success))
