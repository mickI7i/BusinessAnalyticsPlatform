"""Send exports over the authenticated Streamlit connection, without public media URLs."""
from base64 import b64encode
from html import escape

import streamlit as st
from database import access


def download(label, payload, filename):
    access.revalidate()
    data = b64encode(payload).decode("ascii")
    st.iframe(
        '<style>a{font:15px system-ui;color:#5184dc}</style>'
        f'<a download="{escape(filename)}" href="data:application/octet-stream;base64,{data}">'
        f'{escape(label)}</a>', height=36
    )
