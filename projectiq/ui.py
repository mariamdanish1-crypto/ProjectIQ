import streamlit as st

def apply_theme():
    st.markdown("""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap');
    :root { --bg:#080E1B; --panel:#111C2F; --line:rgba(137,177,220,.16); --cyan:#39C7F4; --muted:#91A5BE; }
    .stApp { background: radial-gradient(ellipse at 80% -10%, rgba(36,104,159,.20), transparent 38%), #080E1B; color:#EAF2FC; font-family:'DM Sans',sans-serif; }
    h1,h2,h3,h4 { font-family:'Space Grotesk',sans-serif !important; letter-spacing:-.035em; overflow-wrap:anywhere; }
    h1 { font-size:clamp(1.6rem, 3.6vw, 2.6rem) !important; line-height:1.15 !important; }

    /* Streamlit's top bar: make it see-through so it never covers the title */
    header[data-testid="stHeader"] { background:transparent !important; }

    [data-testid="stSidebar"] { background:linear-gradient(180deg,#0D1728,#09111F); border-right:1px solid var(--line); }
    [data-testid="stSidebar"] h1 { color:#48D0F7; font-family:'Space Grotesk',sans-serif; font-size:1.7rem !important; }
    [data-testid="stMetric"] { background:linear-gradient(145deg,rgba(23,39,62,.96),rgba(14,25,42,.96)); border:1px solid var(--line); padding:18px 18px 14px; border-radius:15px; box-shadow:0 12px 30px rgba(0,0,0,.15); }
    [data-testid="stMetricLabel"] { color:#91A5BE !important; font-size:.72rem; letter-spacing:.10em; font-weight:700; }
    [data-testid="stMetricValue"] { color:#F3F8FF !important; font-family:'Space Grotesk',sans-serif; }
    div.stButton > button[kind="primary"], div.stFormSubmitButton > button { background:linear-gradient(100deg,#167FAE,#27BDEB); border:0; color:white; border-radius:9px; font-weight:700; }
    div.stButton > button { border-radius:9px; border:1px solid var(--line); }
    [data-testid="stDataFrame"], [data-testid="stTable"] { border:1px solid var(--line); border-radius:12px; overflow:hidden; }
    [data-testid="stExpander"] { background:rgba(17,28,47,.72); border:1px solid var(--line); border-radius:12px; }
    .block-container { padding-top:5rem !important; max-width:1600px; }
    hr { border-color:var(--line); }
    .iq-eyebrow { color:#43C8F2; font-size:.72rem; font-weight:700; letter-spacing:.20em; margin-bottom:6px; }
    .iq-subtitle { color:#91A5BE; margin-top:-7px; margin-bottom:24px; }

    /* ---------- Tablet and phone ---------- */
    @media (max-width: 900px) {
      .block-container { padding:4.5rem 1rem 2rem 1rem !important; }
      /* let columns wrap: two per row */
      [data-testid="stHorizontalBlock"] { flex-wrap:wrap !important; gap:.8rem !important; }
      [data-testid="stColumn"], [data-testid="column"] { flex:1 1 45% !important; min-width:45% !important; width:auto !important; }
      [data-testid="stMetricValue"] { font-size:1.6rem !important; }
      [data-testid="stMetric"] { padding:14px 14px 10px; }
    }
    @media (max-width: 600px) {
      .block-container { padding:4.5rem .7rem 2rem .7rem !important; }
      /* one column per row */
      [data-testid="stColumn"], [data-testid="column"] { flex:1 1 100% !important; min-width:100% !important; }
      .iq-subtitle { font-size:.9rem; margin-bottom:16px; }
    }
    </style>
    """, unsafe_allow_html=True)

def section_title(eyebrow, title, subtitle=""):
    st.markdown(f'<div class="iq-eyebrow">{eyebrow}</div><h1 style="margin:0 0 12px 0">{title}</h1><div class="iq-subtitle">{subtitle}</div>', unsafe_allow_html=True)

def kpi(col, label, value, help_text=""):
    with col:
        st.metric(label, value, help=help_text)
