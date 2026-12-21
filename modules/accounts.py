"""Authentication and self-service controls. Authorization lives in database services."""
import streamlit as st
from sqlalchemy.exc import IntegrityError

from database import access, auth


def reset(token=None, *, notice=None):
    st.session_state.clear()
    if notice:
        st.session_state["_notice"] = notice
    if token:
        st.session_state["_login_token"] = token
    st.rerun()


def entry():
    _, center, _ = st.columns([1, 2, 1])
    with center:
        st.title("Business Analytics")
        st.caption("Your sales, stock and financial reports in one workspace.")
        if notice := st.session_state.pop("_notice", None):
            st.info(notice)
        with st.container(border=True):
            sign_in, register = st.tabs(["Sign in", "Register business"])
            with sign_in, st.form("login", clear_on_submit=True):
                email = st.text_input("Email", max_chars=254)
                password = st.text_input("Password", type="password", max_chars=256)
                if st.form_submit_button("Sign in", type="primary", width="stretch"):
                    try:
                        token = auth.login(email, password)
                    except access.Denied:
                        st.error(auth.GENERIC)
                    else:
                        reset(token)
            with register, st.form("registration", clear_on_submit=True):
                st.caption("Create a separate business and its first owner account. "
                           "Existing businesses require an explicit access grant.")
                name = st.text_input("Business name", max_chars=150)
                address = st.text_input("Account email", max_chars=254)
                secret = st.text_input("New password", type="password", max_chars=256,
                                       help="Use at least 15 characters.")
                confirm = st.text_input("Repeat password", type="password", max_chars=256)
                if st.form_submit_button("Create business", type="primary", width="stretch"):
                    try:
                        if secret != confirm:
                            raise ValueError("Passwords differ.")
                        auth.register(name, address, secret)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.success("Business created. Sign in with your new account.")


def sidebar(actor):
    st.sidebar.text(actor.business)
    st.sidebar.text(f"{actor.email} · {actor.role}")
    if st.sidebar.button("Sign out", width="stretch"):
        try:
            auth.logout(st.session_state["_login_token"])
        finally:
            st.session_state.clear()
        st.rerun()
    code, businesses = auth.profile()
    if len(businesses) > 1:
        target = st.sidebar.selectbox("Active business", list(businesses),
                                      index=list(businesses).index(actor.business_id),
                                      format_func=lambda i: f"{businesses[i]} (#{i})")
        if target != actor.business_id:
            reset(auth.switch(target))
    with st.sidebar.expander("My account"):
        st.caption("To join another business, give its verified owner your account email "
                   "and this membership code through a private channel.")
        st.code(code, language=None)
        with st.form("password_change", clear_on_submit=True):
            old = st.text_input("Current password", type="password", max_chars=256)
            new = st.text_input("New password", type="password", max_chars=256)
            confirm = st.text_input("Confirm new password", type="password", max_chars=256)
            st.caption("Changing your password signs you out on all devices.")
            if st.form_submit_button("Change password"):
                try:
                    if new != confirm:
                        raise ValueError("Passwords differ.")
                    auth.change_password(old, new)
                except access.Denied:
                    st.error("Password change unavailable. Verify your password or retry later.")
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    reset(notice="Password changed. Please sign in again.")


def manage():
    st.header("Business members")
    st.caption("Only grant access after independently verifying the account holder. "
               "Owner access includes managing other owners.")
    roles = ["Viewer", "Manager", "Owner"]
    members = auth.members()
    st.dataframe([{"Email": m.email, "Role": m.role, "Access": m.active}
                  for m in members], hide_index=True)
    with st.form("grant", clear_on_submit=True):
        email = st.text_input("Member email", max_chars=254)
        code = st.text_input("Membership code", type="password", max_chars=32)
        role = st.selectbox("Grant role", roles)
        if st.form_submit_button("Grant access"):
            try:
                auth.set_member(role, email=email, code=code)
            except (ValueError, access.Denied, IntegrityError):
                st.error("Cannot grant access. Check the account details and current membership.")
            else:
                st.rerun()
    others = {m.id: m for m in members if m.id != access.current().membership_id}
    if others:
        chosen = st.selectbox("Manage account", list(others), format_func=lambda i: others[i].email)
        member = others[chosen]
        with st.form(f"edit_member_{chosen}"):
            role = st.selectbox("Role", roles, index=roles.index(member.role))
            active = st.checkbox("Allow access to this business", value=member.active)
            if st.form_submit_button("Update membership"):
                auth.set_member(role, membership_id=chosen, active=active)
                st.rerun()
