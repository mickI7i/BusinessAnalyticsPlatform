
import streamlit as st

from modules.dashboard import show_dashboard
from modules.sales import show_sales
from modules.products import show_products
from modules.inventory import show_inventory
from modules.finance import show_financial_reports
from modules.future_analytics import show_future_analytics


st.set_page_config(
    page_title="Business Analytics Platform",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)


st.title("Business Analytics Platform")
st.caption("Sales, Inventory and Financial Analytics")

st.divider()


st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Select a page",
    [
        "Dashboard",
        "Sales",
        "Products",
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

elif page == "Inventory":
    show_inventory()

elif page == "Financial Reports":
    show_financial_reports()

elif page == "Future Analytics":
    show_future_analytics()

elif page == "Data Import":
    st.title("Data Import")
    st.caption("CSV and Excel importing will be implemented here.")

elif page == "Settings":
    st.title("Business Settings")
    st.caption("Business configuration and preferences.")
