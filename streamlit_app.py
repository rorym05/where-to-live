import streamlit as st

st.set_page_config(page_title="Where Should a Finance Graduate Live?", page_icon="🏙️")

st.title("Where should a finance graduate live?")
st.write(
    "Tell us what matters to you, and we'll rank US counties by how well they fit."
)

st.subheader("What we'll compare")
st.markdown(
    """
- **Rent** compared with local income
- **Unemployment** rate
- **People moving in** from other US counties
- **Finance jobs** per 1,000 residents
"""
)

st.info("This site is under construction. The ranking is coming next.")
