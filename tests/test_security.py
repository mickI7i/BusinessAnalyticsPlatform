"""Integration tests with real policies, scrypt and isolated transactional databases."""
from datetime import datetime, timedelta
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateTable
from streamlit.testing.v1 import AppTest

from database import access, auth, connection, identity_admin
from database.access import Denied, authenticated
from database.connection import MaintenanceSession, SessionLocal, data_revision
from database.identity import Account, Identity, LoginSession, Membership, Throttle
from database.migrate_identity import migrate
from database.models import (Base, Business, BusinessSettings, Expense, InventoryCostLayer,
                             Product, Purchase, PurchaseItem, Sale, SaleItem, StockMovement)
from modules import analytics, dashboard, data_import, demo_data, future_analytics, history
from modules.app_settings import save_preferences
from modules.inventory_costing import post_stock


class Isolated(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.engine = create_engine("sqlite:///" + (directory / "fixture.db").as_posix())
        self.addCleanup(self.engine.dispose)
        self.enterContext(patch.object(connection, "engine", self.engine))
        for factory in (MaintenanceSession, SessionLocal):
            self.enterContext(patch.dict(factory.kw, bind=self.engine))
        Base.metadata.create_all(self.engine)
        with MaintenanceSession.begin() as db:
            db.add(Business(id=1, name="Reserved"))


class MigrationTests(Isolated):
    def test_mssql_ddl_repeat_and_empty_rollback(self):
        original = inspect(self.engine).get_table_names()
        for t in Identity.metadata.sorted_tables:
            self.assertIn("CREATE TABLE", str(CreateTable(t).compile(dialect=mssql.dialect())))
        migrate(self.engine)
        migrate(self.engine)
        self.assertEqual(len(inspect(self.engine).get_table_names()), len(original) + 4)
        migrate(self.engine, rollback=True)
        migrate(self.engine, rollback=True)
        self.assertEqual(inspect(self.engine).get_table_names(), original)
        with MaintenanceSession() as db:
            self.assertEqual(db.get(Business, 1).name, "Reserved")

    def test_interrupted_migration_is_atomic(self):
        def interrupt(conn, cursor, sql, *args):
            if "CREATE TABLE" in sql and "AuthMemberships" in sql:
                raise RuntimeError("Interrupted")
        event.listen(self.engine, "before_cursor_execute", interrupt)
        with self.assertRaises(RuntimeError):
            migrate(self.engine)
        event.remove(self.engine, "before_cursor_execute", interrupt)
        self.assertFalse(inspect(self.engine).has_table("AuthAccounts"))
        migrate(self.engine)

    def test_local_assignment_requires_unclaimed_business(self):
        migrate(self.engine)
        identity_admin.bootstrap(1, "legacy@example.invalid", secrets.token_urlsafe(24))
        with self.assertRaises(ValueError):
            identity_admin.bootstrap(1, "other@example.invalid", secrets.token_urlsafe(24))
        with self.assertRaises(RuntimeError):
            migrate(self.engine, rollback=True)
        migrate(self.engine)
        with MaintenanceSession() as db:
            self.assertEqual(db.query(Membership).one().role, "Owner")


class SecurityTests(Isolated):
    @classmethod
    def setUpClass(cls):
        cls.secret = secrets.token_urlsafe(24)
        cls.encoded = auth._hash(cls.secret)

    def setUp(self):
        super().setUp()
        migrate(self.engine)
        self.tokens = {}
        with MaintenanceSession.begin() as db:
            db.add_all([Business(id=2, name="West"), Business(id=3, name="East")])
            for uid, name in enumerate(("alice", "bob", "carol"), 1):
                db.add(Account(id=uid, email=name + "@example.invalid",
                               sharing_code=secrets.token_hex(16), password_hash=self.encoded))
            db.flush()
            for mid, uid, bid, role in [(1, 1, 2, "Owner"), (2, 2, 2, "Manager"),
                                        (3, 3, 2, "Viewer"), (4, 2, 3, "Owner")]:
                db.add(Membership(id=mid, user_id=uid, business_id=bid, role=role))
                self.tokens[mid] = auth._issue(db, mid)
            for bid in (2, 3):
                db.add(Product(id=bid, business_id=bid, sku="SKU", name=f"Item {bid}",
                               cost_price=3, selling_price=10, stock_quantity=0))
                db.add(Expense(business_id=bid, category="Rent", description="Lease", amount=bid))
                db.add(Sale(id=bid, business_id=bid, subtotal=bid, vat_amount=0, total=bid))
                db.add(Purchase(id=bid, business_id=bid, supplier_name="Vendor", total_cost=bid))
            db.flush()
            # A historically malformed link must never expose the foreign product.
            db.add(SaleItem(sale_id=2, product_id=3, quantity=1, unit_price=2,
                            cost_price=1, subtotal=2, vat_rate=0, vat_amount=0, total=2))

    def test_registration_login_password_rotation(self):
        email = " New@Example.INVALID "
        auth.register("Separate", email, self.secret)
        with self.assertRaises(ValueError):
            auth.register("Duplicate", "new@example.invalid", self.secret)
        with self.assertRaises(ValueError):
            auth.register("Bad password", "new2@example.invalid", "short")
        with MaintenanceSession() as db:
            self.assertEqual(db.query(Business).count(), 4)
            user = db.query(Account).filter_by(email="new@example.invalid").one()
            self.assertNotEqual(user.password_hash, self.encoded)
            self.assertNotIn(self.secret, user.password_hash)
            self.assertFalse(db.query(Membership).filter_by(business_id=1).count())
        token = auth.login(email, self.secret)
        other = auth.login(email, self.secret)
        new = secrets.token_urlsafe(24)
        with authenticated(token) as actor:
            self.assertEqual((actor.business_id, actor.role), (4, "Owner"))
            self.assertEqual(list(auth.profile()[1]), [4])
            with self.assertRaises(Denied):
                auth.change_password(new, self.secret)
            auth.change_password(self.secret, new)
        for t in (token, other):
            with self.assertRaises(Denied):
                auth.resume(t)
        with self.assertRaises(Denied):
            auth.login(email, self.secret)
        auth.logout(auth.login(email, new))

    def test_throttle_generic_failure_and_recovery(self):
        email = "ALICE@example.invalid"
        with patch.object(auth, "LIMIT", 2):
            for address in (email, email.lower(), "missing@example.invalid"):
                with self.assertRaises(Denied):
                    auth.login(address, secrets.token_urlsafe(20))
            with self.assertRaises(Denied):
                auth.login(email, self.secret)
            with patch.object(auth, "now", return_value=access.now() + auth.WINDOW):
                auth.logout(auth.login(email, self.secret))

    def test_invalid_password_records_deny_login_without_an_application_error(self):
        for verifier in ("invalid", "scrypt-v1$bad$format"):
            with self.subTest(verifier=verifier):
                with MaintenanceSession.begin() as db:
                    db.get(Account, 1).password_hash = verifier
                with self.assertRaises(Denied):
                    auth.login("alice@example.invalid", self.secret)
        with MaintenanceSession() as db:
            self.assertEqual(db.query(LoginSession).count(), 4)

    def test_revoked_password_change_cannot_consume_login_attempts(self):
        with authenticated(self.tokens[2]):
            auth.logout(self.tokens[2])
            with self.assertRaises(Denied):
                auth.change_password(self.secret, secrets.token_urlsafe(24))
        with MaintenanceSession() as db:
            self.assertEqual(db.query(Throttle).count(), 0)

    def test_expiry_logout_and_account_activation(self):
        for mid, field in [(1, "expires"), (2, "idle_until")]:
            with MaintenanceSession.begin() as db:
                session = db.get(LoginSession, access.digest(self.tokens[mid]))
                setattr(session, field, access.now() - timedelta(seconds=1))
            with self.assertRaises(Denied):
                auth.resume(self.tokens[mid])
        auth.logout(self.tokens[3])
        with self.assertRaises(Denied):
            auth.resume(self.tokens[3])
        email = "bob@example.invalid"
        identity_admin.set_active(email, False)
        with self.assertRaises(Denied):
            auth.login(email, self.secret)
        identity_admin.set_active(email, True)
        with self.assertRaises(Denied):
            auth.resume(self.tokens[4])
        auth.logout(auth.login(email, self.secret))

    def test_owner_grant_switch_revoke_and_no_self_escalation(self):
        with authenticated(self.tokens[3]):
            code, _ = auth.profile()
            with self.assertRaises(Denied):
                auth.set_member("Owner", membership_id=3)
            with self.assertRaises(Denied):
                auth.switch(3)
        with authenticated(self.tokens[4]):
            with self.assertRaises(Denied):
                auth.set_member("Viewer", membership_id=1)
            with self.assertRaises(Denied):
                auth.set_member("Viewer", membership_id=4)
            with self.assertRaises(Denied):
                auth.set_member("Owner", email="carol@example.invalid", code="invalid")
            auth.set_member("Manager", email="carol@example.invalid", code=code)
            target = next(row.id for row in auth.members() if row.email.startswith("carol"))
        with authenticated(self.tokens[3]):
            switched = auth.switch(3)
        with self.assertRaises(Denied):
            auth.resume(self.tokens[3])
        self.assertEqual(auth.resume(switched).role, "Manager")
        with authenticated(self.tokens[4]):
            auth.set_member("Viewer", membership_id=target, active=False)
        with self.assertRaises(Denied):
            auth.resume(switched)
        with self.assertRaises(Denied):
            auth.resume(self.tokens[3])

    def test_missing_context_and_viewer_denied(self):
        for op in (SessionLocal, access.current, lambda: history.export_csv(2, "Sales"),
                   lambda: future_analytics._report(2, data_revision())):
            with self.assertRaises(Denied):
                op()
        with authenticated(self.tokens[3]), SessionLocal() as db:
            self.assertEqual(db.query(Product).count(), 1)
            for op in (lambda: db.add(Product(business_id=2)),
                       lambda: db.query(Product).update({"name": "changed"}),
                       lambda: db.execute(text("SELECT 1")),
                       lambda: db.query(Account).all(),
                       lambda: save_preferences(db, {}),
                       lambda: demo_data.load_demo_dataset(db),
                       lambda: data_import.save_import_records(db, "Products", [], "test"),
                       auth.members):
                with self.assertRaises(Denied):
                    op()
            product = db.get(Product, 2)
            product.name = "blocked"
            with self.assertRaises(Denied):
                db.commit()

    def test_relationship_scope_and_direct_ids(self):
        with authenticated(self.tokens[2]), SessionLocal() as db:
            self.assertIsNone(db.get(Product, 3))
            self.assertIsNone(db.get(Business, 1))
            self.assertEqual(db.query(Product.id).all(), [(2,)])
            self.assertEqual(db.query(SaleItem).count(), 0)
            self.assertEqual(db.get(Sale, 2).items, [])
            self.assertEqual(db.query(Business).one().products[0].name, "Item 2")
            self.assertEqual(analytics.load_report(db, 2)[1].shape[0], 0)
            self.assertNotIn(b"Item 3", history.export_csv(2, "Sales"))
            with self.assertRaises(Denied):
                history.export_csv(3, "Sales")
            with self.assertRaises(Denied):
                demo_data.load_demo_dataset(db)
            with self.assertRaises(Denied):
                save_preferences(db, {})
            with self.assertRaises(ValueError):
                data_import.save_import_records(db, "Sales", [{"product_id": 3}], "test")
            for row in (BusinessSettings(business_id=2), Product(business_id=3),
                        PurchaseItem(purchase_id=3, product_id=2),
                        SaleItem(sale_id=2, product_id=3),
                        StockMovement(business_id=2, product_id=3),
                        InventoryCostLayer(business_id=2, product_id=2, source_id=3)):
                db.add(row)
                with self.assertRaises(Denied):
                    db.flush()
                db.rollback()
            db.get(Product, 2).business_id = 3
            with self.assertRaises(Denied):
                db.commit()

    def test_cost_layers_require_an_owned_source_when_present(self):
        with MaintenanceSession.begin() as db:
            for source in (None, 2, 3):
                db.add(InventoryCostLayer(business_id=2, product_id=2, source_id=source,
                                          quantity_received=1, quantity_remaining=1,
                                          unit_cost=3))
        with authenticated(self.tokens[2]), SessionLocal() as db:
            layers = db.query(InventoryCostLayer).order_by(InventoryCostLayer.id).all()
            self.assertEqual([layer.source_id for layer in layers], [None, 2])

    def test_hidden_layer_cannot_be_replaced_by_estimated_opening_stock(self):
        with MaintenanceSession.begin() as db:
            db.get(Product, 2).stock_quantity = 1
            db.add(InventoryCostLayer(business_id=2, product_id=2, source_id=3,
                                      quantity_received=1, quantity_remaining=1,
                                      unit_cost=5))
        with authenticated(self.tokens[2]), SessionLocal() as db:
            with self.assertRaises(Denied):
                post_stock(db, 2, db.get(Product, 2), "Stock Out", 1)
        with MaintenanceSession() as db:
            self.assertEqual(db.get(Product, 2).stock_quantity, 1)
            self.assertEqual(db.query(InventoryCostLayer).count(), 1)

    def test_business_session_denies_identity_counts(self):
        with authenticated(self.tokens[1]), SessionLocal() as db:
            for model in (Account, Membership, LoginSession, Throttle):
                with self.subTest(model=model.__name__), self.assertRaises(Denied):
                    db.query(model).count()

    def test_viewer_history_and_protected_page_boundaries(self):
        from modules import inventory, products, purchases, sales, settings_page
        with authenticated(self.tokens[3]), SessionLocal() as db:
            self.assertIn(b"Sale ID", history.export_csv(2, "Sales"))
            for page in (sales.show_sales, purchases.show_purchases, products.show_products,
                         inventory.show_inventory, data_import.show_data_import,
                         settings_page.show_settings):
                with self.subTest(page=page.__name__), self.assertRaises(Denied):
                    page()
            with self.assertRaises(Denied):
                data_import.build_export_dataframes(db, "Products")
        with authenticated(self.tokens[2]), self.assertRaises(Denied):
            settings_page.show_settings()

    def test_manager_import_is_visible_only_in_active_business(self):
        record = dict(sku="TEMP", name="Imported", category="Test", stock_quantity=4,
                      cost_price=2, selling_price=5, low_stock_threshold=1)
        with authenticated(self.tokens[2]), SessionLocal() as db:
            count = data_import.save_import_records(db, "Products", [record], "fixture")
            self.assertEqual(count, 1)
            self.assertIn(b"Imported", history.export_csv(2, "Movements"))
        with authenticated(self.tokens[4]), SessionLocal() as db:
            self.assertNotIn(b"Imported", history.export_csv(3, "Movements"))
            self.assertEqual(data_import.build_export_dataframes(db, "Products")[
                "Product Name"].tolist(), ["Item 3"])

    def test_expiry_between_flush_and_commit_rolls_back_the_write(self):
        with authenticated(self.tokens[2]), SessionLocal() as db:
            db.get(Product, 2).name = "Pending"
            db.flush()
            with patch.object(access, "now", return_value=access.now() + auth.IDLE):
                with self.assertRaises(Denied):
                    db.commit()
        with MaintenanceSession() as db:
            self.assertEqual(db.get(Product, 2).name, "Item 2")

    def test_cache_and_exports_separate_sessions(self):
        for mid, bid in [(1, 2), (4, 3), (2, 2)]:
            with authenticated(self.tokens[mid]), SessionLocal() as db:
                revision = data_revision()
                snapshot = dashboard._load_dashboard(bid, None, None, revision)
                self.assertEqual(snapshot["revenue"], bid)
                self.assertEqual(future_analytics._report(bid, revision)[0].Expenses.sum(), bid)
                self.assertEqual(data_import.build_export_dataframes(db, "Products")[
                    "Product Name"].tolist(), [f"Item {bid}"])
                with self.assertRaises(Denied):
                    future_analytics._report(5 - bid, revision)
                db.close()
                auth.logout(self.tokens[mid])
                with self.assertRaises(Denied):
                    dashboard._load_dashboard(bid, None, None, revision)

    def test_manager_transaction_and_foreign_reference(self):
        with authenticated(self.tokens[2]), SessionLocal() as db:
            product = db.get(Product, 2)
            with self.assertRaises(ValueError):
                post_stock(db, 2, product, "Purchase", 3, unit_cost=4, source_id=3)
            post_stock(db, 2, product, "Purchase", 3, unit_cost=4, source_id=2)
            self.assertEqual(post_stock(db, 2, product, "Sale", 2, source_id=2)[0], 8)
            db.commit()
        with MaintenanceSession() as db:
            self.assertEqual(db.get(Product, 2).stock_quantity, 1)
            self.assertEqual(db.get(Product, 3).stock_quantity, 0)
            self.assertEqual(db.query(StockMovement).count(), 2)

    def test_app_login_navigation_switch_and_logout_clear_state(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=20).run()
        app.text_input[0].set_value("bob@example.invalid")
        app.text_input[1].set_value(self.secret)
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.sidebar.radio[0].options), 9)
        app.session_state["sales_cart"] = [{"product_id": 2}]
        app.sidebar.selectbox[0].set_value(3).run()
        self.assertNotIn("sales_cart", app.session_state)
        self.assertEqual(len(app.sidebar.radio[0].options), 10)
        for name in ("Products", "Purchases", "Inventory", "Sales", "History",
                     "Financial Reports", "Advanced Analytics", "Data Import", "Settings"):
            app.sidebar.radio[0].set_value(name).run()
            self.assertFalse(app.exception)
            self.assertFalse(app.error)
        token = app.session_state["_login_token"]
        next(btn for btn in app.button if btn.label == "Sign out").click().run()
        self.assertNotIn("_login_token", app.session_state)
        with self.assertRaises(Denied):
            auth.resume(token)

    def test_role_change_invalidates_all_affected_sessions(self):
        with authenticated(self.tokens[1]):
            auth.set_member("Viewer", membership_id=2, active=True)
        with self.assertRaises(Denied):
            auth.resume(self.tokens[2])
        self.assertEqual(auth.resume(self.tokens[4]).business_id, 3)
        with MaintenanceSession.begin() as db:
            db.get(Membership, 4).active = False
        with self.assertRaises(Denied):
            auth.resume(self.tokens[4])

    def test_switch_preserves_absolute_expiry_and_blocks_stale_db(self):
        with MaintenanceSession.begin() as db:
            original = db.get(LoginSession, access.digest(self.tokens[2]))
            original.expires = access.now() + timedelta(minutes=3)
        with authenticated(self.tokens[2]), SessionLocal() as stale:
            token = auth.switch(3)
            with self.assertRaises(Denied):
                stale.query(Product).all()
            with authenticated(token):
                with self.assertRaises(Denied):
                    stale.get(Product, 2)
        with MaintenanceSession() as db:
            self.assertEqual(db.get(LoginSession, access.digest(token)).expires, original.expires)

    def test_owner_settings_and_unauthorized_links(self):
        with authenticated(self.tokens[1]), SessionLocal() as db:
            save_preferences(db, {"currency": "EUR"})
            db.commit()
            self.assertEqual(db.query(BusinessSettings).one().business_id, 2)
            with self.assertRaises(Denied):
                save_preferences(db, {}, 3)
            with self.assertRaises(Denied):
                demo_data.load_demo_dataset(db, 3)
            with self.assertRaises(Denied):
                analytics.catalog(db, 3)
            with self.assertRaises(Denied):
                db.query(Product).from_statement(text("SELECT * FROM Products")).all()
            product = db.get(Product, 2)
            product.business = None
            with self.assertRaises(Denied):
                db.flush()
            db.rollback()
            db.get(Sale, 2).subtotal = 0
            with self.assertRaises(Denied):
                db.flush()

    def test_authenticated_purchase_and_sale(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                default_timeout=20)
        app.session_state["_login_token"] = self.tokens[2]
        app.run()
        app.sidebar.radio[0].set_value("Purchases").run()
        app.main.text_input[0].set_value("Fixture")
        app.main.number_input[0].set_value(5)
        app.main.number_input[1].set_value(3.25)
        app.main.button[0].click().run()
        self.assertFalse(app.error)
        self.assertFalse(app.exception)
        app.session_state["sales_cart"] = [dict(product_id=2, quantity=2, vat_rate=10)]
        app.sidebar.radio[0].set_value("Sales").run()
        next(b for b in app.button if b.label == "Complete Sale").click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        with MaintenanceSession() as db:
            self.assertEqual(db.get(Product, 2).stock_quantity, 3)
            self.assertEqual(db.get(Product, 3).stock_quantity, 0)
            self.assertEqual(db.query(SaleItem).filter_by(product_id=2).one().cogs, 6.5)
            self.assertEqual(db.query(StockMovement).filter_by(business_id=2).count(), 2)

    def test_viewer_ui_and_forced_revocation(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"),
                                default_timeout=20)
        app.session_state["_login_token"] = self.tokens[3]
        app.run()
        self.assertEqual(len(app.sidebar.radio[0].options), 4)
        app.sidebar.radio[0].set_value("Financial Reports").run()
        self.assertFalse(app.exception)
        self.assertNotIn("Save Expense", [b.label for b in app.button])
        app.session_state["sales_cart"] = [2]
        with authenticated(self.tokens[1]):
            auth.set_member("Viewer", membership_id=3, active=False)
        app.run()
        self.assertNotIn("sales_cart", app.session_state)
        self.assertNotIn("_login_token", app.session_state)
        self.assertFalse(app.sidebar.radio)
