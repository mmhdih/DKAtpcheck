"""
streamlit_app.py
------------------
Thin UI client for the ATP Analyzer FastAPI backend, in Persian with a
right-to-left layout. Contains no business logic: it uploads the two Excel
files, lets the user set the weight tolerance plus the Bullion/Jewelry
category split and Item-Tail (ST/MT/LT) filters, calls the backend, and
renders the results with download buttons. Every section and result tab
opens with a short explanation of what it is and how to read it.

The downloaded Excel files keep their English column headers (they are
built by the backend and may be read by other tools); only what is shown
on screen is translated.

Run with:
    streamlit run frontend/streamlit_app.py

Configure the backend location with the ATP_BACKEND_URL environment
variable (defaults to http://localhost:8000).
"""
from __future__ import annotations

import os

import pandas as pd
import requests
import streamlit as st

try:
    import matplotlib  # noqa: F401

    _MATPLOTLIB_AVAILABLE = True
except ImportError:
    _MATPLOTLIB_AVAILABLE = False

BACKEND_URL = os.environ.get("ATP_BACKEND_URL", "http://localhost:8000").rstrip("/")
API = f"{BACKEND_URL}/api/v1"

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

st.set_page_config(page_title="تحلیل‌گر ATP", page_icon="📦", layout="wide")

CUSTOM_CSS = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;500;700&display=swap');

    /* Persian, right-to-left layout. The data tables stay left-to-right:
       their columns, numbers and IDs read more reliably that way. */
    .stApp {direction: rtl;}
    .stApp, .stApp p, .stApp label, .stApp input, .stApp textarea, .stApp button,
    .stApp h1, .stApp h2, .stApp h3, .stApp li, .stApp div[data-testid="stMarkdownContainer"] {
        font-family: 'Vazirmatn', Tahoma, 'Segoe UI', sans-serif;
    }
    .block-container {padding-top: 2.2rem; max-width: 1150px; text-align: right;}
    div[data-testid="stDataFrame"], .stApp code, .stApp pre {direction: ltr; text-align: left;}
    div[data-testid="stTextInput"] input, div[data-testid="stTextArea"] textarea {direction: ltr; text-align: left;}

    #MainMenu, footer {visibility: hidden;}

    .atp-hero {
        padding: 1.4rem 1.6rem;
        border-radius: 14px;
        background: linear-gradient(135deg, #1F2937 0%, #374151 100%);
        color: #F9FAFB;
        margin-bottom: 1.2rem;
    }
    .atp-hero h1 {font-size: 1.6rem; margin: 0 0 0.35rem 0; font-weight: 700; color: #F9FAFB;}
    .atp-hero p {margin: 0; opacity: 0.88; font-size: 0.95rem; line-height: 1.9;}
    .atp-hero-links {margin-top: 0.75rem; font-size: 0.88rem;}
    .atp-hero-links a {
        color: #F9FAFB !important;
        text-decoration: none !important;
        opacity: 0.8;
        border-bottom: 1px solid rgba(249, 250, 251, 0.35);
    }
    .atp-hero-links a:hover {opacity: 1; border-bottom-color: #F9FAFB;}
    .atp-hero-links span {opacity: 0.45; margin: 0 0.5rem;}

    /* "What is this?" explanation box at the top of each section / tab. */
    .atp-help {
        background: #F0F7FF;
        border: 1px solid #D6E6FB;
        border-right: 4px solid #3B82F6;
        border-radius: 10px;
        padding: 0.75rem 1rem;
        margin: 0.2rem 0 0.9rem 0;
        color: #1F2937;
        font-size: 0.92rem;
        line-height: 1.95;
        direction: rtl;
        text-align: right;
    }
    .atp-help ul {margin: 0.3rem 0 0 0; padding-right: 1.2rem; padding-left: 0;}
    .atp-help ul.atp-steps {list-style: none; padding-right: 0;}
    .atp-help li {margin: 0.1rem 0;}
    .atp-help b {color: #111827;}

    div[data-testid="stMetric"] {
        background: #F9FAFB;
        border: 1px solid #E5E7EB;
        border-radius: 10px;
        padding: 0.7rem 0.9rem;
    }

    .stButton>button, .stDownloadButton>button {border-radius: 8px; font-weight: 600;}

    .atp-footer {
        margin-top: 2.5rem;
        padding-top: 1.3rem;
        border-top: 1px solid #E5E7EB;
        text-align: center;
        color: #6B7280;
        font-size: 0.9rem;
    }
    .atp-footer-links {
        display: flex;
        gap: 0.6rem;
        justify-content: center;
        flex-wrap: wrap;
        margin-top: 0.8rem;
    }
    .atp-footer-links a {
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        padding: 0.45rem 0.95rem;
        border-radius: 8px;
        border: 1px solid #E5E7EB;
        background: #FFFFFF;
        color: #1F2937 !important;
        text-decoration: none !important;
        font-weight: 600;
    }
    .atp-footer-links a:hover {background: #F9FAFB; border-color: #9CA3AF;}
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def _help(html: str) -> None:
    """The short "what is this and how do I use it" box under a heading."""
    st.markdown(f'<div class="atp-help">{html}</div>', unsafe_allow_html=True)


GITHUB_URL = "https://github.com/mmhdih"
TELEGRAM_HANDLE = "@mmhdih"
TELEGRAM_URL = "https://t.me/mmhdih"

st.markdown(
    f"""
    <div class="atp-hero">
        <h1>📦 تحلیل‌گر ATP</h1>
        <p>این برنامه بررسی می‌کند کالاهایی که هر فروشنده فروخته، الان هم روی سایت
        <b>قابل‌خرید (ATP)</b> هستند یا نه. فایل موجودی فعلی (Live_Data) و فایل فروش (Sold_Data)
        را آپلود کنید، تنظیمات را انتخاب کنید و محاسبه را اجرا کنید.</p>
        <div class="atp-hero-links">
            <a href="{GITHUB_URL}" target="_blank" rel="noopener noreferrer">GitHub</a>
            <span>·</span>
            <a href="{TELEGRAM_URL}" target="_blank" rel="noopener noreferrer">تلگرام {TELEGRAM_HANDLE}</a>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.expander("📖 راهنما و اصطلاحات — اگه بار اولتونه، اینجا رو بخونید", expanded=False):
    _help(
        """
        <b>مراحل کار:</b>
        <ul class="atp-steps">
          <li>۱. دو فایل Live_Data و Sold_Data را آپلود کنید.</li>
          <li>۲. تلورانس وزن را انتخاب کنید.</li>
          <li>۳. لیبل‌های شمش، مبنای رتبه‌بندی و فیلترها را تنظیم کنید.</li>
          <li>۴. دکمه‌ی «اجرای محاسبه» را بزنید و نتیجه را در تب‌های پایین صفحه ببینید یا دانلود کنید.</li>
        </ul>
        """
    )
    _help(
        """
        <b>اصطلاحات:</b>
        <ul>
          <li><b>ATP</b> (Available To Purchase): کالایی که الان روی سایت فعال و قابل‌خرید است.</li>
          <li><b>DKP</b>: شناسه‌ی کالا، مثلاً «دستبند طلا ۱۸ عیار».</li>
          <li><b>DKPC</b>: شناسه‌ی واریانت یک کالا، مثلاً همان دستبند در وزن ۱.۲ گرم.</li>
          <li><b>شمش / زیور</b>: هر دسته‌بندی‌ای که به‌عنوان شمش انتخاب کنید شمش حساب می‌شود و بقیه زیور.
              همه‌ی محاسبات برای این دو گروه جدا انجام می‌شود.</li>
          <li><b>ST / MT / LT</b> (دم‌دراز): رتبه‌بندی کالاها بر اساس میزان فروش.
              ST کالاهایی هستند که ۳۰٪ اول فروش را می‌سازند (پرفروش‌ها)، MT تا ۷۰٪ (متوسط‌ها)
              و LT بقیه (کم‌فروش‌ها).</li>
          <li><b>موجود / ناموجود</b>: کالای فروخته‌شده الان در موجودی فعلی فروشنده هست یا نیست.</li>
        </ul>
        """
    )

TAIL_BADGE_OPTIONS = ["ST", "MT", "LT"]

# Sales-volume metric the ST/MT/LT ranking uses (backend config.VolumeMetric).
# Fallback used only if an older backend doesn't advertise the options.
DEFAULT_VOLUME_METRICS = [{"key": "net_item", "label": "Net item"}, {"key": "nmv", "label": "NMV"}]
VOLUME_METRIC_SOURCE_COLUMN = {"net_item": "sum_net_item_fcast", "nmv": "sum_nmv_fcast"}
VOLUME_METRIC_FA = {"net_item": "تعداد فروش", "nmv": "ارزش فروش"}

# Fallback only if an older backend has no /bullion-defaults endpoint; the
# real list is user-editable in Settings (backend/bullion_defaults.py).
FALLBACK_BULLION_CATEGORIES = [
    "شمش طلا",
    "پک شمش و پلاک طلا",
    "سکه و شمش نقره",
    "سکه پارسیان (گرمی)",
]

# On-screen (not Excel) wording for the backend's English table headers and values.
COLUMN_LABELS_FA = {
    "seller_id": "شناسه فروشنده",
    "seller": "فروشنده",
    "dkp": "DKP",
    "dkp_name": "نام کالا",
    "dkpc": "DKPC",
    "category": "دسته‌بندی",
    "bucket": "گروه",
    "tail_badge": "دم‌دراز",
    "status": "وضعیت",
    "dkpc_atp_pct_bullion": "درصد ATP شمش (DKPC)",
    "dkp_atp_pct_bullion": "درصد ATP شمش (DKP)",
    "dkpc_atp_pct_jewelry": "درصد ATP زیور (DKPC)",
    "dkp_atp_pct_jewelry": "درصد ATP زیور (DKP)",
    "st_available": "ST موجود",
    "st_unavailable": "ST ناموجود",
    "mt_available": "MT موجود",
    "mt_unavailable": "MT ناموجود",
    "lt_available": "LT موجود",
    "lt_unavailable": "LT ناموجود",
}
STATUS_FA = {"Available": "موجود", "Unavailable": "ناموجود"}
BUCKET_FA = {"Bullion": "شمش", "Jewelry": "زیور"}
PCT_COLUMNS = [
    COLUMN_LABELS_FA[k]
    for k in ("dkpc_atp_pct_bullion", "dkp_atp_pct_bullion", "dkpc_atp_pct_jewelry", "dkp_atp_pct_jewelry")
]
TAIL_COUNT_COLUMNS = [
    COLUMN_LABELS_FA[f"{badge}_{state}"]
    for badge in ("st", "mt", "lt")
    for state in ("available", "unavailable")
]


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_backend_config() -> dict:
    resp = requests.get(f"{API}/config", timeout=10)
    resp.raise_for_status()
    return resp.json()


@st.cache_data(ttl=5, show_spinner=False)
def _fetch_field_names() -> dict:
    resp = requests.get(f"{API}/field-names", timeout=10)
    resp.raise_for_status()
    return resp.json()


def _save_field_names(values: dict[str, str]) -> dict:
    resp = requests.post(f"{API}/field-names", json={"values": values}, timeout=10)
    resp.raise_for_status()
    return resp.json()


def _reset_field_names() -> dict:
    resp = requests.post(f"{API}/field-names/reset", timeout=10)
    resp.raise_for_status()
    return resp.json()


@st.cache_data(ttl=5, show_spinner=False)
def _fetch_bullion_defaults() -> dict:
    resp = requests.get(f"{API}/bullion-defaults", timeout=10)
    resp.raise_for_status()
    return resp.json()


def _save_bullion_defaults(categories: list[str]) -> dict:
    resp = requests.post(f"{API}/bullion-defaults", json={"categories": categories}, timeout=10)
    resp.raise_for_status()
    _fetch_bullion_defaults.clear()
    return resp.json()


def _reset_bullion_defaults() -> dict:
    resp = requests.post(f"{API}/bullion-defaults/reset", timeout=10)
    resp.raise_for_status()
    _fetch_bullion_defaults.clear()
    return resp.json()


def _default_bullion_categories() -> list[str]:
    try:
        return _fetch_bullion_defaults()["categories"]
    except requests.RequestException:
        return FALLBACK_BULLION_CATEGORIES


@st.cache_data(show_spinner=False)
def _fetch_template(kind: str) -> bytes:
    resp = requests.get(f"{API}/templates/{kind}", timeout=30)
    resp.raise_for_status()
    return resp.content


@st.cache_data(show_spinner=False)
def _fetch_sold_data_info(sold_bytes: bytes, filename: str) -> dict:
    """Categories in the file, plus which ranking metrics (Net item / NMV) it has a column for."""
    resp = requests.post(
        f"{API}/sold-data/categories", files={"sold_file": (filename, sold_bytes)}, timeout=60
    )
    resp.raise_for_status()
    return resp.json()


def _download(label: str, endpoint: str, result_id: str, file_name: str, mime: str = XLSX_MIME) -> None:
    resp = requests.get(f"{API}/download/{endpoint}/{result_id}", timeout=60)
    if resp.status_code != 200:
        st.warning(f"دانلود {file_name} ممکن نشد. محاسبه را دوباره اجرا کنید.")
        return
    st.download_button(label, data=resp.content, file_name=file_name, mime=mime, use_container_width=True)


def _to_fa_table(records: list[dict]) -> pd.DataFrame:
    """A results table with Persian headers and Persian status / bucket values, for display only."""
    df = pd.DataFrame(records)
    if "status" in df.columns:
        df["status"] = df["status"].map(lambda v: STATUS_FA.get(v, v))
    if "bucket" in df.columns:
        df["bucket"] = df["bucket"].map(lambda v: BUCKET_FA.get(v, v))
    return df.rename(columns=COLUMN_LABELS_FA)


def _pct(value: float) -> str:
    """10.0 -> "10٪", 2.5 -> "2.5٪"."""
    return f"{value:g}٪"


def _no_matplotlib_note() -> None:
    st.caption("برای رنگی شدن خانه‌های این جدول، کتابخانه‌ی matplotlib لازم است.")


try:
    backend_cfg = _fetch_backend_config()
except requests.RequestException:
    st.error(
        f"اتصال به بخش محاسبات برنامه (`{BACKEND_URL}`) برقرار نشد. "
        "برنامه را ببندید و دوباره اجرا کنید."
    )
    st.stop()

# --------------------------------------------------------------------------- #
# Settings — editable raw column names and default Bullion labels, saved
# locally on this machine
# --------------------------------------------------------------------------- #
with st.expander("⚙️ تنظیمات — نام ستون‌های فایل‌ها و لیبل‌های پیش‌فرض شمش", expanded=False):
    _help(
        """
        <b>این بخش چیه؟</b> برنامه ستون‌های فایل‌های اکسل را با اسمشان پیدا می‌کند.
        اگر اسم یکی از ستون‌ها در خروجی‌ای که دارید فرق دارد (مثلاً ستون وزن اسم دیگری دارد)،
        اسم درست را اینجا وارد کنید و «ذخیره» را بزنید.
        تنظیمات روی همین کامپیوتر ذخیره می‌شود و دفعه‌های بعد لازم نیست دوباره واردش کنید.
        """
    )
    try:
        field_names_cfg = _fetch_field_names()
    except requests.RequestException as exc:
        field_names_cfg = None
        st.warning(f"تنظیمات نام ستون‌ها در دسترس نیست: {exc}")

    if field_names_cfg:
        with st.form("field_names_form"):
            live_fields = [f for f in field_names_cfg["fields"] if f["key"].startswith("live_")]
            sold_fields = [f for f in field_names_cfg["fields"] if f["key"].startswith("sold_")]

            fcol_live, fcol_sold = st.columns(2)
            new_values: dict[str, str] = {}
            with fcol_live:
                st.markdown("**فایل Live_Data (موجودی فعلی)**")
                for f in live_fields:
                    new_values[f["key"]] = st.text_input(
                        f["label"], value=f["value"], key=f"field_name_{f['key']}",
                        help=f"پیش‌فرض: {f['default']}",
                    )
            with fcol_sold:
                st.markdown("**فایل Sold_Data (فروش)**")
                for f in sold_fields:
                    new_values[f["key"]] = st.text_input(
                        f["label"], value=f["value"], key=f"field_name_{f['key']}",
                        help=f"پیش‌فرض: {f['default']}",
                    )

            bcol1, bcol2 = st.columns(2)
            save_clicked = bcol1.form_submit_button("💾 ذخیره", use_container_width=True)
            reset_clicked = bcol2.form_submit_button("↩️ بازگردانی به پیش‌فرض", use_container_width=True)

        if save_clicked:
            try:
                _save_field_names(new_values)
                _fetch_field_names.clear()
                st.success("تنظیمات ذخیره شد.")
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"ذخیره‌ی تنظیمات با خطا مواجه شد: {exc}")

        if reset_clicked:
            try:
                _reset_field_names()
                _fetch_field_names.clear()
                st.success("نام ستون‌ها به پیش‌فرض برگشت.")
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"بازگردانی با خطا مواجه شد: {exc}")

    st.divider()
    st.markdown("**لیبل‌های پیش‌فرض شمش**")
    _help(
        """
        <b>این بخش چیه؟</b> بعد از آپلود فایل Sold_Data، این دسته‌بندی‌ها (مقدار ستون دسته‌بندی)
        خودکار به‌عنوان <b>شمش</b> انتخاب می‌شوند و بقیه‌ی دسته‌بندی‌ها <b>زیور</b> حساب می‌شوند.
        هر لیبل را در یک خط بنویسید. لیبلی که در فایل نباشد نادیده گرفته می‌شود.
        """
    )
    try:
        bullion_defaults_cfg = _fetch_bullion_defaults()
    except requests.RequestException as exc:
        bullion_defaults_cfg = None
        st.warning(f"لیبل‌های پیش‌فرض شمش در دسترس نیست: {exc}")

    if bullion_defaults_cfg:
        with st.form("bullion_defaults_form"):
            bullion_text = st.text_area(
                "لیبل‌های شمش — هر کدام در یک خط",
                value="\n".join(bullion_defaults_cfg["categories"]),
                height=150,
            )
            st.caption("پیش‌فرض خود برنامه: " + "، ".join(bullion_defaults_cfg["builtin_default"]))
            bcol1, bcol2 = st.columns(2)
            save_bullion_clicked = bcol1.form_submit_button("💾 ذخیره", use_container_width=True)
            reset_bullion_clicked = bcol2.form_submit_button(
                "↩️ بازگردانی به پیش‌فرض", use_container_width=True
            )

        if save_bullion_clicked:
            try:
                _save_bullion_defaults([line for line in bullion_text.splitlines() if line.strip()])
                st.success("لیبل‌های پیش‌فرض شمش ذخیره شد.")
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"ذخیره‌ی لیبل‌های شمش با خطا مواجه شد: {exc}")

        if reset_bullion_clicked:
            try:
                _reset_bullion_defaults()
                st.success("لیبل‌های شمش به پیش‌فرض برگشت.")
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"بازگردانی لیبل‌های شمش با خطا مواجه شد: {exc}")

# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #
col_upload, col_tolerance = st.columns(2, gap="large")

with col_upload:
    with st.container(border=True):
        st.subheader("۱. آپلود فایل‌ها")
        _help(
            """
            <ul>
              <li><b>Live_Data</b>: موجودی فعلی سایت؛ کالاها و واریانت‌هایی که هر فروشنده الان فعال دارد.</li>
              <li><b>Sold_Data</b>: کالاهایی که فروخته شده‌اند، با دسته‌بندی و پیش‌بینی فروش هر کدام.</li>
            </ul>
            هر دو فایل می‌توانند اکسل (xlsx) یا CSV باشند. اگر مطمئن نیستید فایل چه ستون‌هایی لازم دارد،
            تمپلیت نمونه را دانلود کنید.
            """
        )
        live_file = st.file_uploader("فایل Live_Data (موجودی فعلی)", type=["xlsx", "csv"], key="live_file")
        sold_file = st.file_uploader("فایل Sold_Data (فروش)", type=["xlsx", "csv"], key="sold_file")

        tcol1, tcol2 = st.columns(2)
        try:
            tcol1.download_button(
                "⬇ تمپلیت Live_Data", data=_fetch_template("live-data"),
                file_name="Live_Data_Template.xlsx", mime=XLSX_MIME, use_container_width=True,
            )
            tcol2.download_button(
                "⬇ تمپلیت Sold_Data", data=_fetch_template("sold-data"),
                file_name="Sold_Data_Template.xlsx", mime=XLSX_MIME, use_container_width=True,
            )
        except requests.RequestException:
            st.caption("تمپلیت‌ها در دسترس نیستند.")

with col_tolerance:
    with st.container(border=True):
        st.subheader("۲. تلورانس وزن")
        _help(
            """
            <b>این بخش چیه؟</b> اگر دقیقاً همان واریانت (DKPC) فروخته‌شده الان فعال نباشد،
            برنامه دنبال واریانت دیگری از <b>همان کالا و همان فروشنده</b> می‌گردد که وزنش نزدیک باشد.
            تلورانس یعنی وزن واریانت جایگزین چقدر می‌تواند با وزن واریانت فروخته‌شده فرق داشته باشد.
            مثلاً با ۱۰٪، برای کالای ۱ گرمی هر واریانت بین ۰.۹ تا ۱.۱ گرم قبول است.
            ۰٪ یعنی فقط همان وزن دقیق.
            """
        )
        presets = backend_cfg["tolerance_presets"]
        preset_labels = [_pct(p) for p in presets] + ["دلخواه"]
        default_tolerance = backend_cfg["default_tolerance_pct"]
        default_index = presets.index(default_tolerance) if default_tolerance in presets else len(presets) // 2
        choice = st.radio(
            "انتخاب سریع", preset_labels, horizontal=True, index=default_index, label_visibility="collapsed"
        )

        if choice == "دلخواه":
            tolerance_pct = st.number_input(
                "تلورانس دلخواه (٪)", min_value=0.0, max_value=100.0, value=default_tolerance, step=0.5,
            )
        else:
            tolerance_pct = presets[preset_labels.index(choice)]
        st.caption(f"تلورانس فعلی: {_pct(tolerance_pct)}")

with st.container(border=True):
    st.subheader("۳. دسته‌بندی‌ها و فیلترهای دم‌دراز")
    _help(
        """
        <ul>
          <li><b>لیبل‌های شمش</b>: دسته‌بندی‌هایی که شمش حساب می‌شوند؛ بقیه زیور هستند.
              همه‌ی درصدها و رتبه‌بندی‌ها برای شمش و زیور جدا حساب می‌شوند.</li>
          <li><b>مبنای رتبه‌بندی</b>: بج‌های ST/MT/LT بر اساس <b>تعداد</b> فروش (Net item)
              حساب شوند یا <b>ارزش</b> فروش (NMV). ترتیب کالاها در فایل‌های خروجی هم از همین معیار پیروی می‌کند.</li>
          <li><b>بج‌های دم‌دراز</b>: اگر فقط بعضی بج‌ها را نگه دارید، کالاهای بقیه‌ی بج‌ها
              از <b>همه‌ی</b> محاسبات کنار گذاشته می‌شوند، حتی از درصدهای تب خلاصه.</li>
          <li><b>فایل‌های ZIP</b>: اگر تیکشان را بزنید، برای هر فروشنده یک فایل اکسل جدا ساخته می‌شود؛
              مناسب برای فرستادن به خود فروشنده.</li>
        </ul>
        """
    )

    bullion_categories: list[str] = []
    sold_available_metrics: list[str] | None = None  # None = unknown (no file / older backend)
    if sold_file is not None:
        try:
            sold_info = _fetch_sold_data_info(sold_file.getvalue(), sold_file.name)
            categories = sold_info["categories"]
            sold_available_metrics = sold_info.get("available_volume_metrics")
            default_bullion = [c for c in _default_bullion_categories() if c in categories]
            bullion_categories = st.multiselect(
                "لیبل‌های شمش — بقیه‌ی دسته‌بندی‌ها زیور حساب می‌شوند",
                options=categories, default=default_bullion, placeholder="یک یا چند دسته‌بندی انتخاب کنید",
            )
            if st.button(
                "📌 ذخیره‌ی همین انتخاب به‌عنوان پیش‌فرض شمش",
                help="دفعه‌های بعد همین لیبل‌ها خودکار انتخاب می‌شوند. از تنظیمات هم قابل ویرایش است.",
            ):
                try:
                    _save_bullion_defaults(bullion_categories)
                    st.success("انتخاب فعلی به‌عنوان پیش‌فرض شمش ذخیره شد.")
                except requests.RequestException as exc:
                    st.error(f"ذخیره با خطا مواجه شد: {exc}")
        except requests.RequestException as exc:
            st.warning(f"دسته‌بندی‌های فایل Sold_Data خوانده نشد: {exc}")
    else:
        st.caption("بعد از آپلود فایل Sold_Data، اینجا می‌توانید انتخاب کنید کدام دسته‌بندی‌ها شمش هستند.")

    volume_metric_options = backend_cfg.get("volume_metrics", DEFAULT_VOLUME_METRICS)
    volume_metric_keys = [m["key"] for m in volume_metric_options]
    volume_metric_labels = {m["key"]: m["label"] for m in volume_metric_options}
    default_volume_metric = backend_cfg.get("default_volume_metric", volume_metric_keys[0])
    volume_metric = st.radio(
        "مبنای رتبه‌بندی ST/MT/LT",
        options=volume_metric_keys,
        index=volume_metric_keys.index(default_volume_metric) if default_volume_metric in volume_metric_keys else 0,
        format_func=lambda key: (
            f"{VOLUME_METRIC_FA.get(key, key)} — {volume_metric_labels.get(key, key)} "
            f"({VOLUME_METRIC_SOURCE_COLUMN.get(key, key)})"
        ),
        horizontal=True,
        help=(
            "بج‌های ST/MT/LT (هم رتبه‌بندی کل مارکت و هم رتبه‌بندی هر فروشنده) و ترتیب کالاها در "
            "فایل‌های خروجی، بر اساس این ستون از فایل Sold_Data حساب می‌شوند. ستون انتخاب‌شده باید در فایل باشد."
        ),
    )
    volume_column = VOLUME_METRIC_SOURCE_COLUMN.get(volume_metric, volume_metric)
    if sold_available_metrics is not None and volume_metric not in sold_available_metrics:
        other_metrics = [volume_metric_labels.get(m, m) for m in sold_available_metrics]
        switch_hint = f"مبنا را روی **{other_metrics[0]}** بگذارید، " if other_metrics else ""
        st.warning(
            f"فایل Sold_Data ستون مربوط به **{volume_metric_labels.get(volume_metric, volume_metric)}** "
            f"را ندارد، پس محاسبه با این مبنا خطا می‌دهد. یا {switch_hint}یا این ستون را به فایل "
            "اضافه کنید، یا اگر در فایل با اسم دیگری آمده، اسمش را در تنظیمات (بالای صفحه) وارد کنید."
        )

    tail_badges = st.multiselect(
        "بج‌های دم‌دراز که در محاسبه بمانند",
        options=TAIL_BADGE_OPTIONS, default=TAIL_BADGE_OPTIONS,
        help=(
            f"رتبه‌بندی بر اساس {volume_column} و در کل مارکت انجام می‌شود (برای شمش و زیور جدا). "
            "اگر همه را خالی کنید، هر سه بج در نظر گرفته می‌شوند."
        ),
        placeholder="بج‌ها را انتخاب کنید",
    )
    generate_seller_zip = st.checkbox(
        "ساخت فایل ZIP کالاهای ناموجود هر فروشنده (برای فرستادن به فروشنده‌ها)",
        help="برای هر فروشنده یک اکسل جدا، فقط با واریانت‌هایی که فروخته ولی الان ناموجودند.",
    )
    generate_seller_tail_zip = st.checkbox(
        "ساخت فایل ZIP دم‌دراز هر فروشنده (یک اکسل جدا برای هر فروشنده)",
        help="لیست کالاهای ST/MT/LT هر فروشنده بر اساس رتبه‌بندی خودش، از پرفروش به کم‌فروش.",
    )

run_clicked = st.button("▶ اجرای محاسبه", type="primary", use_container_width=True)

# --------------------------------------------------------------------------- #
# Run calculation
# --------------------------------------------------------------------------- #
if run_clicked:
    if not live_file or not sold_file:
        st.warning("لطفاً هر دو فایل Live_Data و Sold_Data را آپلود کنید.")
        st.stop()

    with st.spinner("در حال محاسبه‌ی ATP... برای فایل‌های بزرگ ممکن است چند ثانیه طول بکشد."):
        try:
            response = requests.post(
                f"{API}/calculate",
                files={
                    "live_file": (live_file.name, live_file.getvalue()),
                    "sold_file": (sold_file.name, sold_file.getvalue()),
                },
                data={
                    "tolerance_pct": tolerance_pct,
                    "bullion_categories": bullion_categories,
                    "tail_badges": tail_badges,
                    "volume_metric": volume_metric,
                    "generate_seller_zip": generate_seller_zip,
                    "generate_seller_tail_zip": generate_seller_tail_zip,
                },
                timeout=300,
            )
        except requests.RequestException as exc:
            st.error(f"ارتباط با بخش محاسبات برنامه برقرار نشد: {exc}")
            st.stop()

    if response.status_code != 200:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        st.error(f"محاسبه انجام نشد: {detail}")
        st.stop()

    st.session_state["atp_result"] = response.json()

# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #
result = st.session_state.get("atp_result")
if result:
    meta = result["meta"]
    result_id = result["result_id"]
    result_metric = meta.get("volume_metric", "net_item")
    result_volume_column = VOLUME_METRIC_SOURCE_COLUMN.get(result_metric, "sum_net_item_fcast")
    result_metric_fa = VOLUME_METRIC_FA.get(result_metric, result_metric)
    no_badge_message = (
        f"هیچ کالای فروخته‌شده‌ای بج دم‌دراز نگرفت؛ مقدار ستون {result_volume_column} "
        "برای همه‌ی کالاها صفر یا خالی است."
    )

    st.divider()
    st.subheader("نتایج")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("تعداد فروشنده‌ها", meta["unique_sellers"])
    m2.metric("واریانت‌های فروخته‌شده (DKPC)", meta["sold_dkpc_unique"])
    m3.metric("کالاهای فروخته‌شده (DKP)", meta["sold_dkp_unique"])
    m4.metric("زمان محاسبه", f"{meta['execution_seconds']} ثانیه")
    st.caption(
        f"تلورانس وزن: {_pct(meta['tolerance_pct'])} · مبنای رتبه‌بندی ST/MT/LT: "
        f"{result_metric_fa} ({result_volume_column})"
    )

    if meta["warnings"]:
        with st.expander(f"⚠️ {len(meta['warnings'])} هشدار درباره‌ی داده‌ها"):
            st.caption("این‌ها خطا نیستند و محاسبه انجام شده؛ فقط بعضی ردیف‌ها کامل نبودند.")
            for w in meta["warnings"]:
                st.write(f"- {w}")

    tab_summary, tab_missing, tab_tail, tab_seller_tail = st.tabs(
        [
            "📊 خلاصه‌ی فروشنده‌ها",
            "🔻 وضعیت واریانت‌ها (DKPC)",
            "🎯 دم‌دراز — رتبه‌بندی کل مارکت",
            "📮 دم‌دراز — رتبه‌بندی هر فروشنده",
        ]
    )

    with tab_summary:
        _help(
            """
            <b>این تب چیه؟</b> برای هر فروشنده یک ردیف دارد و نشان می‌دهد
            <b>چند درصد از کالاهایی که فروخته، الان هم قابل‌خرید (ATP) هستند</b>؛ جدا برای شمش و زیور.
            <ul>
              <li><b>DKPC</b>: درصد در سطح واریانت. واریانت فروخته‌شده یا یک واریانت هم‌وزن (طبق تلورانس)
                  از همان کالا باید فعال باشد.</li>
              <li><b>DKP</b>: درصد در سطح کالا. کافی است هر واریانتی از آن کالا فعال باشد، وزن مهم نیست.</li>
              <li>رنگ‌ها: سبز یعنی درصد بالا (خوب)، قرمز یعنی درصد پایین (بیشتر کالاهای فروخته‌شده الان ناموجودند).</li>
            </ul>
            """
        )
        summary_df = _to_fa_table(result["summary"])
        styled_summary = summary_df.style.format({c: "{:.2f}%" for c in PCT_COLUMNS})
        if _MATPLOTLIB_AVAILABLE:
            styled_summary = styled_summary.background_gradient(subset=PCT_COLUMNS, cmap="RdYlGn", vmin=0, vmax=100)
        else:
            _no_matplotlib_note()
        st.dataframe(styled_summary, use_container_width=True, hide_index=True)
        _download("⬇ دانلود فایل خلاصه (Summary.xlsx)", "summary", result_id, "Summary.xlsx")

    with tab_missing:
        _help(
            """
            <b>این تب چیه؟</b> لیست واریانت‌های (DKPC) فروخته‌شده‌ی <b>هر فروشنده</b>، با وضعیت هر کدام:
            <b>موجود</b> (هنوز قابل‌خرید) یا <b>ناموجود</b> (دیگر فعال نیست).
            <ul>
              <li>فقط کالاهایی می‌آیند که در رتبه‌بندی خود فروشنده بج ST/MT/LT گرفته‌اند
                  (همان رتبه‌بندی تب «دم‌دراز — رتبه‌بندی هر فروشنده»).</li>
              <li>ترتیب: برای هر فروشنده اول ناموجودها، بعد ST → MT → LT.</li>
              <li>فایل ZIP این تب (اگر تیکش را زده باشید) فقط ناموجودهای هر فروشنده را دارد،
                  به همراه وزن؛ یعنی لیست کالاهایی که فروشنده باید دوباره فعال کند.</li>
            </ul>
            """
        )
        total = result["missing_total_count"]
        unavailable = result.get("missing_unavailable_count", 0)
        if total == 0:
            st.info(no_badge_message)
        else:
            missing_preview_df = _to_fa_table(result["missing_preview"])
            shown = len(missing_preview_df)
            st.caption(
                f"{total} واریانت — {unavailable} ناموجود و {total - unavailable} موجود."
                + (f" {shown} ردیف اول نمایش داده شده؛ لیست کامل در فایل دانلودی است." if shown < total else "")
            )
            st.dataframe(missing_preview_df, use_container_width=True, hide_index=True)

        _download("⬇ دانلود لیست کامل (ATP_DKPC.xlsx)", "missing", result_id, "ATP_DKPC.xlsx")

        if meta.get("seller_zip_generated"):
            st.divider()
            st.caption("📮 فایل ZIP: یک اکسل برای هر فروشنده، فقط با واریانت‌های ناموجود او.")
            _download(
                "⬇ دانلود ZIP ناموجودهای هر فروشنده (ATP_DKPC_by_Seller.zip)",
                "seller-zip", result_id, "ATP_DKPC_by_Seller.zip", mime="application/zip",
            )

    with tab_tail:
        _help(
            f"""
            <b>این تب چیه؟</b> کالاهای (DKP) همه‌ی فروشنده‌ها <b>با هم</b> رتبه‌بندی می‌شوند،
            بر اساس {result_metric_fa}، جدا برای شمش و زیور. کالاهایی که ۳۰٪ اول فروش کل مارکت را
            می‌سازند <b>ST</b> می‌گیرند، تا ۷۰٪ <b>MT</b> و بقیه <b>LT</b>.
            پس یک کالا فقط وقتی ST است که در کل مارکت پرفروش باشد.
            <ul>
              <li><b>جدول کلی</b>: برای هر فروشنده، تعداد کالاهای ST/MT/LT او که الان موجود یا ناموجودند.</li>
              <li><b>لیست کالا</b> (فایل دانلودی): همه‌ی کالاهای بج‌دار همه‌ی فروشنده‌ها در یک فایل،
                  از پرفروش‌ترین به کم‌فروش‌ترین.</li>
            </ul>
            """
        )
        tail_summary_df = _to_fa_table(result["tail_summary"])
        if tail_summary_df.empty:
            st.info(no_badge_message)
        else:
            st.caption("📋 جدول کلی — تعداد کالاها (DKP) برای هر فروشنده، به تفکیک بج و وضعیت.")
            styled_tail_summary = tail_summary_df.style
            if _MATPLOTLIB_AVAILABLE:
                styled_tail_summary = styled_tail_summary.background_gradient(
                    subset=TAIL_COUNT_COLUMNS, cmap="RdYlGn"
                )
            else:
                _no_matplotlib_note()
            st.dataframe(styled_tail_summary, use_container_width=True, hide_index=True)
            _download("⬇ دانلود جدول کلی (Tail_Summary.xlsx)", "tail-summary", result_id, "Tail_Summary.xlsx")

            st.divider()
            st.caption("📦 لیست کالا — همه‌ی کالاهای بج‌دار همه‌ی فروشنده‌ها در یک فایل، از پرفروش به کم‌فروش.")
            _download("⬇ دانلود لیست کالا (Tail_DKP_List.xlsx)", "tail-dkp-list", result_id, "Tail_DKP_List.xlsx")

    with tab_seller_tail:
        _help(
            f"""
            <b>این تب چیه؟</b> همان قاعده‌ی ST/MT/LT، ولی این‌بار برای <b>هر فروشنده جدا</b>
            و فقط روی فروش خودش (بر اساس {result_metric_fa}). یعنی ۳۰٪ اول فروشِ خودِ هر فروشنده
            ST می‌گیرد، هر چقدر هم که فروشنده کوچک باشد. با این تب پرفروش‌های هر فروشنده را
            از دید خودش می‌بینید، نه در مقایسه با بقیه.
            <ul>
              <li><b>جدول کلی</b>: برای هر فروشنده، تعداد کالاهای ST/MT/LT او که الان موجود یا ناموجودند.</li>
              <li><b>لیست کالا</b> (فایل دانلودی): همه‌ی کالاهای بج‌دار در یک فایل، از پرفروش به کم‌فروش.</li>
              <li><b>فایل ZIP</b> (اگر تیکش را زده باشید): همین لیست، با یک اکسل جدا برای هر فروشنده.</li>
            </ul>
            """
        )
        seller_tail_summary_df = _to_fa_table(result["seller_tail_summary"])
        if seller_tail_summary_df.empty:
            st.info(no_badge_message)
        else:
            st.caption("📋 جدول کلی — تعداد کالاها (DKP) برای هر فروشنده، با رتبه‌بندی خود فروشنده.")
            styled_seller_tail_summary = seller_tail_summary_df.style
            if _MATPLOTLIB_AVAILABLE:
                styled_seller_tail_summary = styled_seller_tail_summary.background_gradient(
                    subset=TAIL_COUNT_COLUMNS, cmap="RdYlGn"
                )
            else:
                _no_matplotlib_note()
            st.dataframe(styled_seller_tail_summary, use_container_width=True, hide_index=True)
            _download(
                "⬇ دانلود جدول کلی (Seller_Tail_Summary.xlsx)",
                "seller-tail-summary", result_id, "Seller_Tail_Summary.xlsx",
            )

            st.divider()
            st.caption("📦 لیست کالا — همه‌ی کالاهای بج‌دار در یک فایل، از پرفروش به کم‌فروش.")
            _download(
                "⬇ دانلود لیست کالا (Seller_Tail_DKP_List.xlsx)",
                "seller-tail-dkp-list", result_id, "Seller_Tail_DKP_List.xlsx",
            )

            if meta.get("seller_tail_zip_generated"):
                st.divider()
                st.caption("📮 فایل ZIP — همین لیست، یک اکسل جدا برای هر فروشنده (SellerID-SellerName.xlsx).")
                _download(
                    "⬇ دانلود ZIP دم‌دراز هر فروشنده (Seller_Tail_DKP_List_by_Seller.zip)",
                    "seller-tail-zip", result_id, "Seller_Tail_DKP_List_by_Seller.zip", mime="application/zip",
                )

# --------------------------------------------------------------------------- #
# Footer — rendered outside the results block so it's always visible, even
# before the first calculation.
# --------------------------------------------------------------------------- #
st.markdown(
    f"""
    <div class="atp-footer">
        ساخته‌شده توسط <strong>حاج مهدی</strong> — سؤال، گزارش مشکل یا پیشنهاد دارید؟ پیام بدهید.
        <div class="atp-footer-links">
            <a href="{GITHUB_URL}" target="_blank" rel="noopener noreferrer">🐙 GitHub</a>
            <a href="{TELEGRAM_URL}" target="_blank" rel="noopener noreferrer">✈️ تلگرام {TELEGRAM_HANDLE}</a>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)
