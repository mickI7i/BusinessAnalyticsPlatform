import os
import streamlit as st

from sqlalchemy.exc import SQLAlchemyError
from database.connection import SessionLocal, MaintenanceSession, engine
from database import access, auth, identity, models
from modules import accounts, ui

# Automatically create SQLite tables (both models and identity), legacy business (id=1), and demo login
if not os.getenv("DB_SERVER"):
    models.Base.metadata.create_all(bind=engine)
    if hasattr(identity, "Base") and identity.Base is not models.Base:
        identity.Base.metadata.create_all(bind=engine)
    with MaintenanceSession.begin() as db:
        if not db.get(models.Business, 1):
            db.add(models.Business(id=1, name="My Business"))
        demo_exists = db.query(identity.Account).filter_by(email="prof@demo.com").first() is not None
    if not demo_exists:
        auth.register("Demo Analytics Co", "prof@demo.com", "ProfessorDemo2026!")
# Automatically create all tables when running in SQLite mode (no DB_SERVER)
if not os.getenv("DB_SERVER"):
    models.Base.metadata.create_all(bind=engine)

from modules.app_settings import get_preferences
from modules.history import show_history


from modules.dashboard import show_dashboard
from modules.sales import show_sales
from modules.products import show_products
from modules.inventory import show_inventory
from modules.finance import show_financial_reports
from modules.future_analytics import show_future_analytics
from modules.data_import import show_data_import
from modules.purchases import show_purchases
from modules.settings_page import show_settings


st.set_page_config(
    page_title="Business Analytics Platform",
    page_icon=":material/monitoring:",
    layout="wide",
    initial_sidebar_state="auto"
)


ui.style()


def workspace(actor):
    with SessionLocal() as db:
        preferences = get_preferences(db, actor.business_id)
    selected_page = ui.navigation(actor, preferences)

    if selected_page == "Dashboard":

        show_dashboard(preferences)

    elif selected_page == "Sales":

        show_sales(preferences)

    elif selected_page == "Products":

        show_products(preferences)

    elif selected_page == "Purchases":

        show_purchases(preferences)

    elif selected_page == "Inventory":

        show_inventory(preferences)

    elif selected_page == "History":

        show_history(preferences, actor.business_id)

    elif selected_page == "Financial Reports":

        show_financial_reports(preferences)

    elif selected_page == "Advanced Analytics":

        show_future_analytics(preferences)

    elif selected_page == "Data Import":

        show_data_import(preferences)

    elif selected_page == "Settings":

        show_settings(preferences)
        accounts.manage(preferences.get("language") == "Albanian")


def main():
    token = st.session_state.get("_login_token")
    if not token:
        accounts.entry()
        return
    try:
        with access.authenticated(token) as actor:
            workspace(actor)
    except access.Denied:
        accounts.reset(notice="Your session ended or access changed. Please sign in again.")


try:
    main()
except SQLAlchemyError:
    st.session_state.clear()
    st.error("Service unavailable. Ask the operator to check database connectivity and migrations.")
