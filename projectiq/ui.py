"""Look and feel: light pages, dark navy sidebar, white KPI cards with a coloured edge."""
import html

import streamlit as st

INDIGO, TEAL, RED, ORANGE, GREEN, NAVY = "#4F46E5", "#0F9D8A", "#DC2626", "#F59E0B", "#16A34A", "#1E1B4B"

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, .stApp, [data-testid="stMarkdownContainer"], button, input, textarea { font-family:'Inter',sans-serif; }
.stApp { background:#F7F7FC; color:#1E1B4B; }
header[data-testid="stHeader"] { background:transparent !important; }
.block-container { padding-top:3.2rem !important; max-width:1500px; }
h1,h2,h3,h4 { color:#1E1B4B; letter-spacing:-.02em; overflow-wrap:anywhere; }
.pg-title { font-size:clamp(1.6rem,3.4vw,2.2rem); font-weight:800; color:#1E1B4B; margin:0 0 2px 0; line-height:1.15; }
.pg-sub { color:#6B7280; font-size:.8rem; margin:0 0 18px 0; }
.sec { font-size:1.05rem; font-weight:700; color:#1E1B4B; margin:22px 0 8px 0; }

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] { background:linear-gradient(180deg,#0A0E2A 0%,#171B5E 100%); border-right:0; }
[data-testid="stSidebar"] * { color:#E6E8FF; }
[data-testid="stSidebar"] .brand { font-size:1.45rem; font-weight:800; color:#fff; margin:6px 0 0 0; letter-spacing:-.02em; }
[data-testid="stSidebar"] .brand span { color:#38BDF8; }
[data-testid="stSidebar"] .side-cap { color:#9AA3D6; font-size:.7rem; line-height:1.4; margin-top:6px; }
[data-testid="stSidebar"] .side-lbl { color:#C7CCF5; font-size:.72rem; font-weight:600; margin:14px 0 2px 0; }
[data-testid="stSidebar"] hr { border-color:rgba(255,255,255,.12); }
[data-testid="stSidebar"] [role="radiogroup"] { gap:2px; }
[data-testid="stSidebar"] [role="radiogroup"] label { padding:7px 10px; border-radius:8px; width:100%; cursor:pointer; margin:0; }
[data-testid="stSidebar"] [role="radiogroup"] label > div:first-child { display:none; }
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) { background:rgba(255,255,255,.15); }
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p { font-weight:700; color:#fff; }
[data-testid="stSidebar"] [role="radiogroup"] label p { font-size:.86rem; }
[data-testid="stSidebar"] [data-baseweb="select"] > div { background:rgba(255,255,255,.08); border:1px solid rgba(255,255,255,.2); }
[data-testid="stSidebar"] [data-baseweb="select"] * { color:#fff !important; }
[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] { background:rgba(255,255,255,.06); border:1px solid rgba(255,255,255,.2); }
[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button { background:transparent; border:1px solid rgba(255,255,255,.4); }
[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] small, [data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] span { color:#B8BEEA !important; }
[data-testid="stSidebar"] .stButton > button { background:transparent; border:1px solid rgba(255,255,255,.4); color:#fff; border-radius:8px; font-size:.8rem; }
[data-testid="stSidebar"] .stButton > button:hover { background:rgba(255,255,255,.12); }

/* ---------- cards ---------- */
.kpi { background:#fff; border:1px solid #ECECF4; border-left:4px solid #4F46E5; border-radius:10px; padding:12px 16px 10px; box-shadow:0 1px 3px rgba(30,27,75,.06); margin-bottom:12px; min-height:78px; }
.kpi-label { color:#6B7280; font-size:.66rem; font-weight:700; letter-spacing:.09em; text-transform:uppercase; }
.kpi-value { color:#1E1B4B; font-size:1.6rem; font-weight:800; line-height:1.25; overflow-wrap:anywhere; }
.kpi-cap { color:#9CA3AF; font-size:.68rem; }
.panel { background:#fff; border:1px solid #ECECF4; border-radius:12px; padding:14px 18px; box-shadow:0 1px 3px rgba(30,27,75,.05); }
.note { color:#4B5563; font-size:.78rem; margin:6px 0 10px 0; }
.tag { display:inline-block; background:#E5E7EB; color:#374151; font-size:.58rem; font-weight:800; letter-spacing:.06em; padding:2px 6px; border-radius:4px; margin-right:6px; }
.tag.calc { background:#E0E7FF; color:#3730A3; } .tag.src { background:#DCFCE7; color:#166534; } .tag.method { background:#E5E7EB; }
.flow { font-size:.82rem; }

/* ---------- widgets ---------- */
.stTabs [data-baseweb="tab-list"] { gap:4px; border-bottom:1px solid #E5E7EB; flex-wrap:wrap; }
.stTabs [data-baseweb="tab"] { height:40px; padding:0 12px; font-weight:600; }
.stTabs [aria-selected="true"] { color:#4F46E5; }
.stTabs [data-baseweb="tab-highlight"] { background:#4F46E5; }
[data-testid="stDataFrame"] { border:1px solid #ECECF4; border-radius:10px; overflow:hidden; background:#fff; }
[data-testid="stExpander"] { background:#fff; border:1px solid #ECECF4; border-radius:10px; }
[data-testid="stMetric"] { background:#fff; border:1px solid #ECECF4; border-radius:10px; padding:10px 14px; }
div.stButton > button[kind="primary"], div.stFormSubmitButton > button { background:#4F46E5; border:0; color:#fff; border-radius:8px; font-weight:600; }
div.stButton > button, div.stDownloadButton > button { border-radius:8px; }

/* ---------- tablet and phone ---------- */
@media (max-width: 900px) {
  .block-container { padding:3.6rem 1rem 2rem 1rem !important; }
  [data-testid="stHorizontalBlock"] { flex-wrap:wrap !important; gap:.8rem !important; }
  [data-testid="stColumn"], [data-testid="column"] { flex:1 1 45% !important; min-width:45% !important; width:auto !important; }
  .kpi-value { font-size:1.3rem; }
}
@media (max-width: 600px) {
  .block-container { padding:3.6rem .7rem 2rem .7rem !important; }
  [data-testid="stColumn"], [data-testid="column"] { flex:1 1 100% !important; min-width:100% !important; }
}
</style>
"""


def apply_theme():
    st.markdown(CSS, unsafe_allow_html=True)


def brand():
    return '<div class="brand">Project<span>IQ</span></div>'


def page_title(title, subtitle=""):
    st.markdown(f'<div class="pg-title">{html.escape(title)}</div><div class="pg-sub">{html.escape(subtitle)}</div>', unsafe_allow_html=True)


def section(title):
    st.markdown(f'<div class="sec">{html.escape(title)}</div>', unsafe_allow_html=True)


def kpi(col, label, value, caption="", accent=INDIGO):
    col.markdown(f'<div class="kpi" style="border-left-color:{accent}"><div class="kpi-label">{html.escape(label)}</div>'
                 f'<div class="kpi-value">{html.escape(str(value))}</div><div class="kpi-cap">{html.escape(caption) or "&nbsp;"}</div></div>', unsafe_allow_html=True)


def note(tag, text):
    cls = {"METHOD": "method", "CALCULATED": "calc", "SOURCE": "src"}.get(tag, "method")
    st.markdown(f'<div class="note"><span class="tag {cls}">{tag}</span>{html.escape(text)}</div>', unsafe_allow_html=True)
