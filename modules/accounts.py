"""Authentication and self-service controls. Authorization lives in database services."""
import streamlit as st
from sqlalchemy.exc import IntegrityError

from database import access, auth
from modules import ui


def reset(token=None, *, notice=None):
    st.session_state.clear()
    if notice:
        st.session_state["_notice"] = notice
    if token:
        st.session_state["_login_token"] = token
    st.rerun()


def entry():
    with st.container(key="signin"):
        ui.brand()
        with st.container(key="signin_card"):
            ui.heading("Welcome", "Sign in to your workspace or register a new business.")
            if notice := st.session_state.pop("_notice", None):
                st.info(notice, icon=":material/info:")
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
                st.caption("Choose a password with 15 to 256 characters.")
                name = st.text_input("Business name", max_chars=150)
                address = st.text_input("Account email", max_chars=254)
                secret = st.text_input("New password", type="password", max_chars=256,
                                       help="Use 15 to 256 characters.")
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


def switcher(actor, sq):
    code, businesses = auth.profile()
    if len(businesses) > 1:
        target = st.sidebar.selectbox("Biznesi aktiv" if sq else "Active business", list(businesses),
                                      index=list(businesses).index(actor.business_id),
                                      format_func=lambda i: f"{businesses[i]} (#{i})")
        if target != actor.business_id:
            reset(auth.switch(target))
    return code


def sidebar(actor, code, sq):
    st.divider()
    with st.expander("Llogaria ime" if sq else "My account", icon=":material/account_circle:"):
        st.text(actor.email)
        st.caption("Për t’u bashkuar me një biznes tjetër, ndajeni emailin dhe kodin vetëm me pronarin e verifikuar."
                   if sq else "Share your email and membership code privately with a verified owner to join their business.")
        st.code(code, language=None)
        st.divider()
        with st.form("password_change", clear_on_submit=True):
            old = st.text_input("Fjalëkalimi aktual" if sq else "Current password", type="password", max_chars=256)
            new = st.text_input("Fjalëkalimi i ri" if sq else "New password", type="password", max_chars=256)
            confirm = st.text_input("Konfirmo fjalëkalimin e ri" if sq else "Confirm new password", type="password", max_chars=256)
            st.caption("Përdorni 15 deri në 256 karaktere. Ndryshimi ju nxjerr nga të gjitha pajisjet."
                       if sq else "Use 15 to 256 characters. Changing your password signs you out on all devices.")
            if st.form_submit_button("Ndrysho fjalëkalimin" if sq else "Change password"):
                try:
                    if new != confirm:
                        raise ValueError("Passwords differ.")
                    auth.change_password(old, new)
                except access.Denied:
                    st.error("Kontrolloni fjalëkalimin ose provoni më vonë." if sq else
                             "Password change unavailable. Verify your password or retry later.")
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    reset(notice="Password changed. Please sign in again.")


    if st.button("Dil" if sq else "Sign out", icon=":material/logout:", width="stretch"):
        try:
            auth.logout(st.session_state["_login_token"])
        finally:
            st.session_state.clear()
        st.rerun()


def manage(sq=False):
    st.header("Anëtarët e biznesit" if sq else "Business members")
    st.caption("Verifikoni identitetin para se të jepni qasje. Pronarët mund të menaxhojnë pronarë të tjerë."
               if sq else "Only grant access after independently verifying the account holder. "
               "Owner access includes managing other owners.")
    roles = ["Viewer", "Manager", "Owner"]
    translated = {"Owner": "Pronar", "Manager": "Menaxher", "Viewer": "Lexues"}

    def label(value):
        return translated[value] if sq else value

    members = auth.members()
    st.dataframe([{"Email": m.email, ("Roli" if sq else "Role"): label(m.role),
                   ("Qasja" if sq else "Access"): m.active}
                  for m in members], hide_index=True)
    st.subheader("Shto një anëtar" if sq else "Add a member")
    with st.form("grant", clear_on_submit=True):
        person, credential, permission = st.columns(3)
        email = person.text_input("Emaili i anëtarit" if sq else "Member email", max_chars=254)
        code = credential.text_input("Kodi i anëtarësimit" if sq else "Membership code", type="password", max_chars=32)
        role = permission.selectbox("Roli i ri" if sq else "Grant role", roles, format_func=label)
        if st.form_submit_button("Jep qasje" if sq else "Grant access", type="primary"):
            try:
                auth.set_member(role, email=email, code=code)
            except (ValueError, access.Denied, IntegrityError):
                st.error("Kontrolloni llogarinë dhe anëtarësimin aktual." if sq else
                         "Cannot grant access. Check the account details and current membership.")
            else:
                ui.confirmed("Qasja u dha." if sq else "Access granted.")
    others = {m.id: m for m in members if m.id != access.current().membership_id}
    if others:
        chosen = st.selectbox("Menaxho llogarinë" if sq else "Manage account", list(others), format_func=lambda i: others[i].email)
        member = others[chosen]
        with st.form(f"edit_member_{chosen}"):
            role = st.selectbox("Roli" if sq else "Role", roles, index=roles.index(member.role), format_func=label)
            active = st.checkbox("Lejo qasjen në këtë biznes" if sq else "Allow access to this business", value=member.active)
            if st.form_submit_button("Përditëso anëtarësimin" if sq else "Update membership"):
                auth.set_member(role, membership_id=chosen, active=active)
                ui.confirmed("Anëtarësimi u përditësua." if sq else "Membership updated.")
