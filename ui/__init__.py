"""Streamlit tab render functions - one module per dashboard tab. Each
module's render() reads/writes st.session_state directly and never calls
Gemini except through core.session_state.get_or_fetch()."""
