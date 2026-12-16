
import streamlit as st

from modules.dashboard import show_dashboard
from modules.sales import show_sales
from modules.products import show_products
from modules.inventory import show_inventory
from modules.finance import show_financial_reports
from modules.future_analytics import show_future_analytics
from modules.data_import import show_data_import
from modules.purchases import show_purchases


st.set_page_config(
    page_title="Business Analytics Platform",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)


st.markdown(
    """
    <style>
        .block-container {
            padding-top: 1.8rem;
            padding-bottom: 2.5rem;
            max-width: 1500px;
        }

        [data-testid="stSidebar"] {
            border-right: 1px solid rgba(128, 128, 128, 0.2);
        }

        [data-testid="stMetric"] {
            background: rgba(128, 128, 128, 0.07);
            border: 1px solid rgba(128, 128, 128, 0.16);
            padding: 14px 16px;
            border-radius: 12px;
        }

        div[data-testid="stForm"] {
            border: 1px solid rgba(128, 128, 128, 0.2);
            border-radius: 12px;
            padding: 18px;
        }

        div.stButton > button,
        div.stFormSubmitButton > button {
            border-radius: 8px;
            font-weight: 600;
        }

        h1, h2, h3 {
            letter-spacing: -0.3px;
        }

        [data-testid="stDataFrame"] {
            border-radius: 10px;
            overflow: hidden;
        }
    </style>
    """,
    unsafe_allow_html=True
)


st.title("Business Analytics Platform")
st.caption("Sales, Inventory and Financial Analytics")

st.divider()


st.sidebar.title("Business Platform")
st.sidebar.caption("Management and analytics")

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Sales",
        "Products",
        "Purchases",
        "Inventory",
        "Financial Reports",
        "Future Analytics",
        "Data Import",
        "Settings"
    ]
)


if page == "Dashboard":
    show_dashboard()

elif page == "Sales":
    show_sales()

elif page == "Products":
    show_products()

elif page == "Purchases":
    show_purchases()

elif page == "Inventory":
    show_inventory()

elif page == "Financial Reports":
    show_financial_reports()

elif page == "Future Analytics":
    show_future_analytics()

elif page == "Data Import":
    show_data_import()

elif page == "Settings":
    st.title("Business Settings")
    st.caption("Business configuration and preferences.")
    st.info(
        "Business registration, VAT configuration, user roles "
        "and account settings will be added in a later development phase."
    )
