"""Shared presentation for Streamlit pages. Never cache user or theme state here."""
from html import escape
from pathlib import Path

import streamlit as st


PAGES = {
    "Dashboard": ("dashboard", "Pasqyra"),
    "Sales": ("point_of_sale", "Shitjet"),
    "Products": ("inventory_2", "Produktet"),
    "Purchases": ("shopping_cart", "Blerjet"),
    "Inventory": ("warehouse", "Inventari"),
    "History": ("history", "Historiku"),
    "Financial Reports": ("account_balance_wallet", "Raportet financiare"),
    "Advanced Analytics": ("monitoring", "Analitika e avancuar"),
    "Data Import": ("swap_vert", "Importi dhe eksporti"),
    "Settings": ("settings", "Cilësimet"),
}


def style():
    st.html(Path(__file__).with_name("ui.css"))


def brand():
    st.html("""
        <div class="brand">
          <span aria-hidden="true"><i></i><i></i><i></i></span>Business Analytics
        </div>
    """)


def heading(title, caption):
    with st.container(key="page_heading", gap=None):
        st.title(title, anchor=False)
        st.caption(caption)
    if message := st.session_state.pop("_confirmation", None):
        st.success(message, icon=":material/check_circle:")


def confirmed(message):
    """Show feedback once, after the newly committed data has been loaded."""
    st.session_state["_confirmation"] = message
    st.rerun()


def navigation(actor, preferences):
    from database import access
    from modules import accounts

    sq = preferences.get("language") == "Albanian"
    pages = list(PAGES)
    if not access.allowed("admin"):
        pages.remove("Settings")
    if not access.allowed("operate"):
        pages = ["Dashboard", "History", "Financial Reports", "Advanced Analytics"]

    def label(page):
        icon, translation = PAGES[page]
        return f":material/{icon}:  {translation if sq else page}"

    with st.sidebar:
        brand()
        role = {"Owner": "Pronar", "Manager": "Menaxher", "Viewer": "Lexues"}[actor.role] if sq else actor.role
        st.html(f'<div class="workspace"><strong>{escape(actor.business)}</strong>'
                f'<span>{role} &nbsp;·&nbsp; {escape(str(preferences.get("industry", "Retail")))}'
                f' &nbsp;·&nbsp; {escape(str(preferences.get("currency", "EUR")))}</span></div>')
        code = accounts.switcher(actor, sq)
        page = st.radio("Navigimi" if sq else "Navigation", pages, format_func=label,
                        key="navigation", width="stretch")
        accounts.sidebar(actor, code, sq)
    return page


def metric(column, label, value, tone, icon):
    with column, st.container(key=f"metric_{tone}_{icon}"):
        st.metric(label, value, icon=f":material/{icon}:")


def chart_style(fig, height=300):
    dark = st.context.theme.type == "dark"
    ink = "#CBD4E9" if dark else "#47556E"
    line = "#354057" if dark else "#E5EAF2"
    colors = (["#98A4FF", "#FFB875", "#50D5B5", "#C69BFA", "#72CDF7", "#FC8898"] if dark
              else ["#5159D5", "#B85C13", "#087B69", "#8553B9", "#12749B", "#B73756"])
    fig.update_layout(
        template="none", height=height, paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", colorway=colors,
        margin=dict(l=8, r=12, t=10, b=12), font=dict(color=ink, size=12),
        legend=dict(title_text="", orientation="h", y=-.2, yanchor="top", x=0),
        hoverlabel=dict(bgcolor="#202B43", font_color="#FFFFFF", font_size=13),
    )
    fig.update_xaxes(automargin=True, gridcolor=line, showgrid=False, zerolinecolor=line)
    fig.update_yaxes(automargin=True, gridcolor=line, zerolinecolor=line)
    series = {"Revenue": 0, "COGS": 3, "Expenses": 1, "Gross Profit": 2,
              "Operating Result": 4, "Closed months": 0, "Forecast": 1,
              "Adjusted scenario": 1, "Healthy": 2, "Low stock": 1}
    for i, trace in enumerate(fig.data):
        color = colors[series.get(trace.name, i % len(colors))]
        if trace.type == "pie":
            trace.marker.colors = colors
            trace.update(textinfo="percent", textposition="inside", insidetextfont_color="#101521" if dark else "white")
        elif trace.type == "scatter":
            trace.line.update(color=color, width=2.7)
            trace.marker.update(color=color, size=6)
            if trace.fill == "tozeroy":
                trace.fillcolor = "rgba(100,113,238,0.14)"
        elif trace.type == "bar":
            trace.marker.color = color
    return fig


def plot(fig, *, title=None, key=None):
    with st.container(gap="xsmall"):
        title = title or fig.layout.title.text
        if title:
            st.subheader(title, anchor=False)
        fig.update_layout(title_text=None)
        st.plotly_chart(fig, width="stretch", theme=None, key=key, alt=title,
                        config={"displaylogo": False, "scrollZoom": False})


def money_columns(*names):
    return {name: st.column_config.NumberColumn(format="%.2f") for name in names}


def low_stock_notice(count, sq):
    if sq:
        message = f"Produkte në ose nën pragun e stokut të ulët · {count}"
    elif count == 1:
        message = "One product is at or below its low-stock threshold."
    else:
        message = f"{count} products are at or below their low-stock thresholds."
    st.warning(message, icon=":material/inventory_2:")
