import streamlit as st

from sqlalchemy.exc import SQLAlchemyError
from database.connection import SessionLocal
from database import access
from modules import accounts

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
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)


st.markdown(
    """
    <style>
        /* ---------- layout ---------- */
        .block-container {
            padding-top: 1.8rem;
            padding-bottom: 2.5rem;
            max-width: 1550px;
        }

        #MainMenu, footer { visibility: hidden; }

        h1, h2, h3 { letter-spacing: -0.3px; }
        h1 { font-weight: 800; }

        /* ---------- sidebar ---------- */
        [data-testid="stSidebar"] {
            border-right: 1px solid rgba(128, 128, 128, 0.18);
        }

        [data-testid="stSidebar"] h1 {
            font-size: 1.35rem;
            background: linear-gradient(90deg, #6C8CFF, #2DD4BF);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }

        [data-testid="stSidebar"] [role="radiogroup"] label {
            padding: 7px 12px;
            border-radius: 10px;
            transition: background 0.15s ease;
        }

        [data-testid="stSidebar"] [role="radiogroup"] label:hover {
            background: rgba(108, 140, 255, 0.12);
        }

        /* ---------- KPI cards ---------- */
        [data-testid="stMetric"] {
            background: linear-gradient(
                145deg,
                rgba(108, 140, 255, 0.10),
                rgba(45, 212, 191, 0.04)
            );
            border: 1px solid rgba(128, 128, 128, 0.18);
            border-left: 3px solid #6C8CFF;
            padding: 14px 18px;
            border-radius: 14px;
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }

        [data-testid="stMetric"]:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 22px rgba(0, 0, 0, 0.18);
        }

        [data-testid="stMetricLabel"] p {
            font-size: 0.74rem;
            font-weight: 600;
            letter-spacing: 0.06em;
            text-transform: uppercase;
            opacity: 0.75;
        }

        [data-testid="stMetricValue"] {
            font-weight: 700;
        }

        /* ---------- forms, buttons, tables ---------- */
        div[data-testid="stForm"] {
            border: 1px solid rgba(128, 128, 128, 0.2);
            border-radius: 14px;
            padding: 18px;
        }

        div.stButton > button,
        div.stFormSubmitButton > button,
        div.stDownloadButton > button {
            border-radius: 10px;
            font-weight: 600;
        }

        [data-testid="stDataFrame"] {
            border-radius: 12px;
            overflow: hidden;
            border: 1px solid rgba(128, 128, 128, 0.16);
        }

        [data-testid="stTabs"] button[role="tab"] {
            font-weight: 600;
        }

        hr { opacity: 0.35; }
    </style>
    """,
    unsafe_allow_html=True
)


def workspace(actor):
    with SessionLocal() as db:
        preferences = get_preferences(db, actor.business_id)
    albanian = preferences.get("language") == "Albanian"
    st.sidebar.title(
        "Platforma e Biznesit"
        if albanian
        else "Business Platform"
    )

    accounts.sidebar(actor)

    st.sidebar.caption(
        "Menaxhim dhe Analitikë"
        if albanian
        else "Management and Analytics"
    )


    pages = [
        "Dashboard",
        "Sales",
        "Products",
        "Purchases",
        "Inventory",
        "History",
        "Financial Reports",
        "Advanced Analytics",
        "Data Import",
        "Settings"
    ]


    page_icons = {
        "History": "\U0001f553",
        "Dashboard": "📊",
        "Sales": "🧾",
        "Products": "📦",
        "Purchases": "🛒",
        "Inventory": "🏷️",
        "Financial Reports": "💶",
        "Advanced Analytics": "🔮",
        "Data Import": "📥",
        "Settings": "⚙️"
    }


    albanian_pages = {
        "History": "Historiku",
        "Dashboard": "Pasqyra",
        "Sales": "Shitjet",
        "Products": "Produktet",
        "Purchases": "Blerjet",
        "Inventory": "Inventari",
        "Financial Reports": "Raportet Financiare",
        "Advanced Analytics": "Analitika e Avancuar",
        "Data Import": "Importimi i të Dhënave",
        "Settings": "Cilësimet"
    }


    if not access.allowed("admin"):
        pages.remove("Settings")
    if not access.allowed("operate"):
        pages = ["Dashboard", "History", "Financial Reports", "Advanced Analytics"]

    selected_page = st.sidebar.radio(
        "Navigimi" if albanian else "Navigation",
        pages,
        format_func=lambda page: (
            f"{page_icons[page]}  "
            f"{albanian_pages[page] if albanian else page}"
        )
    )


    st.sidebar.divider()

    st.sidebar.caption(
        f"Business: {preferences.get('industry', 'Retail')}"
    )

    st.sidebar.caption(
        f"Currency: {preferences.get('currency', 'EUR')}"
    )


    if selected_page == "Dashboard":

        show_dashboard(preferences)

    elif selected_page == "Sales":

        show_sales(preferences)

    elif selected_page == "Products":

        show_products()

    elif selected_page == "Purchases":

        show_purchases(preferences)

    elif selected_page == "Inventory":

        show_inventory()

    elif selected_page == "History":

        show_history(preferences, actor.business_id)

    elif selected_page == "Financial Reports":

        show_financial_reports()

    elif selected_page == "Advanced Analytics":

        show_future_analytics(preferences)

    elif selected_page == "Data Import":

        show_data_import()

    elif selected_page == "Settings":

        show_settings(preferences)
        accounts.manage()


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
