import datetime
import io
import re
import urllib.parse
import uuid

import feedparser
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import requests
import streamlit as st

st.set_page_config(
    page_title="NEPSE Quant Fund & Live Market Terminal",
    page_icon="🇳🇵",
    layout="wide",
)

# Rich dark quant-terminal styling for dashboard, tabs, cards, and sliders
st.markdown(
    """
    <style>
    .stApp {
        background: linear-gradient(180deg, #0b1120 0%, #0f172a 55%, #111827 100%);
    }
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0f172a 0%, #162033 100%);
        border-right: 1px solid rgba(56, 189, 248, 0.18);
    }
    /* Colorful sliders */
    div[data-baseweb="slider"] div[role="slider"] {
        background: linear-gradient(135deg, #10b981, #06b6d4) !important;
        border: 2px solid #ecfdf5 !important;
        box-shadow: 0 0 10px rgba(16, 185, 129, 0.55);
    }
    div[data-baseweb="slider"] > div > div > div:nth-child(2) {
        background: linear-gradient(90deg, #10b981, #06b6d4) !important;
    }
    /* Metric cards */
    div[data-testid="stMetric"] {
        background: linear-gradient(145deg, rgba(30, 41, 59, 0.78), rgba(15, 23, 42, 0.88));
        border: 1px solid rgba(56, 189, 248, 0.22);
        border-left: 4px solid #10b981;
        padding: 12px 14px;
        border-radius: 12px;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.28);
    }
    /* Colorful tab pills */
    button[data-baseweb="tab"] {
        background-color: rgba(30, 41, 59, 0.55) !important;
        border-radius: 10px 10px 0 0 !important;
        border: 1px solid rgba(148, 163, 184, 0.18) !important;
        margin-right: 4px !important;
        padding: 8px 14px !important;
        color: #cbd5e1 !important;
        font-weight: 600 !important;
    }
    button[data-baseweb="tab"][aria-selected="true"] {
        background: linear-gradient(90deg, rgba(16, 185, 129, 0.28), rgba(6, 182, 212, 0.28)) !important;
        border-color: #10b981 !important;
        color: #f8fafc !important;
    }
    .hero-banner {
        background: linear-gradient(90deg, rgba(6, 78, 59, 0.65), rgba(15, 23, 42, 0.9), rgba(30, 58, 138, 0.55));
        border: 1px solid rgba(16, 185, 129, 0.45);
        border-radius: 14px;
        padding: 16px 20px;
        margin-bottom: 14px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------- 1. LOGIN SYSTEM ----------
def check_password() -> bool:
    try:
        correct_user = st.secrets["auth"]["username"]
        correct_pass = st.secrets["auth"]["password"]
    except Exception:
        st.error(
            "Secrets not set. Create `.streamlit/secrets.toml` locally or go to "
            "Streamlit Cloud > Settings > Secrets and add:\n\n"
            "[auth]\nusername = \"admin\"\npassword = \"YourSecretPassword\""
        )
        st.stop()

    def password_entered():
        if (
            st.session_state.get("username") == correct_user
            and st.session_state.get("password") == correct_pass
        ):
            st.session_state["password_correct"] = True
            del st.session_state["password"]
            del st.session_state["username"]
        else:
            st.session_state["password_correct"] = False

    if "password_correct" not in st.session_state:
        st.subheader("🔒 NEPSE Quant Fund Portal Login")
        st.text_input("Username", key="username")
        st.text_input("Password", type="password", key="password")
        st.button("Login", on_click=password_entered)
        return False
    elif not st.session_state["password_correct"]:
        st.subheader("🔒 NEPSE Quant Fund Portal Login")
        st.text_input("Username", key="username")
        st.text_input("Password", type="password", key="password")
        st.button("Login", on_click=password_entered)
        st.error("❌ Invalid Username or Password")
        return False
    return True


if not check_password():
    st.stop()

# ---------- 2. NEPSE STOCK LIST ----------
STOCKS = {
    "UPPER": "Upper Tamakoshi Hydropower",
    "NABIL": "Nabil Bank",
    "SCB": "Standard Chartered Bank Nepal",
    "NICA": "NIC Asia Bank",
    "SANIMA": "Sanima Bank",
    "KBL": "Kumari Bank",
    "GBIME": "Global IME Bank",
    "GBBL": "Garima Bikas Bank",
    "NMB": "NMB Bank",
    "EBL": "Everest Bank",
    "SBI": "Nepal SBI Bank",
    "PRVU": "Prabhu Bank",
    "CZBIL": "Citizens Bank International",
    "MLBL": "Machhapuchhre Bank",
    "NBL": "Nepal Bank Limited",
    "ADBL": "Agricultural Development Bank",
    "HIDCL": "Hydroelectricity Investment & Dev. Co.",
    "NIFRA": "Nepal Infrastructure Bank",
    "CHCL": "Chilime Hydropower",
    "RADHI": "Radhi Bidyut Company",
    "API": "API Power Company",
    "NHPC": "National Hydro Power Company",
    "AHPC": "Arun Valley Hydropower",
    "HPPL": "Himalayan Power Partner",
    "MEN": "Mountain Energy Nepal",
    "NTC": "Nepal Telecom",
    "HDL": "Himalayan Distillery",
    "UNL": "Unilever Nepal",
    "OHL": "Oriental Hotels",
    "SHL": "Soaltee Hotel Limited",
    "LICN": "Life Insurance Corporation Nepal",
    "NLIC": "Nepal Life Insurance",
}

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


# ---------- 3. NEPSE UNOFFICIAL API + SCRAPER HELPERS ----------
def _to_float(val, default=np.nan):
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return default
    if isinstance(val, (int, float, np.number)):
        return float(val)
    cleaned = re.sub(r"[,%\s]", "", str(val).strip())
    if cleaned in ("", "-", "NA", "N/A", "nan", "None"):
        return default
    try:
        return float(cleaned)
    except ValueError:
        return default


def _call_nepse(method_name, *args):
    from nepse import Nepse

    client = Nepse()
    client.setTLSVerification(False)
    return getattr(client, method_name)(*args)


def _pick_key(row_dict, candidates, default=None):
    lower_map = {str(k).lower(): k for k in row_dict.keys()}
    for c in candidates:
        if c.lower() in lower_map:
            return row_dict[lower_map[c.lower()]]
    return default


def _normalize_live_records(records):
    rows = []
    for item in records:
        if not isinstance(item, dict):
            continue
        sym = _pick_key(item, ["symbol", "scrip", "securitySymbol"])
        if not sym:
            continue
        ltp = _to_float(_pick_key(item, ["lastTradedPrice", "ltp", "closePrice", "lastUpdatedPrice"]))
        prev = _to_float(_pick_key(item, ["previousClose", "prevClose"]))
        pct = _to_float(_pick_key(item, ["percentageChange", "pctChange", "percentChange", "changePercent"]))
        if np.isnan(pct) and pd.notna(ltp) and pd.notna(prev) and prev > 0:
            pct = ((ltp - prev) / prev) * 100.0
        rows.append(
            {
                "Symbol": str(sym).upper().strip(),
                "Name": str(_pick_key(item, ["securityName", "companyName", "name"], STOCKS.get(str(sym).upper(), sym))),
                "LTP": ltp,
                "Change %": pct,
                "Prev Close": prev,
                "Open": _to_float(_pick_key(item, ["openPrice", "open"])),
                "High": _to_float(_pick_key(item, ["highPrice", "high"])),
                "Low": _to_float(_pick_key(item, ["lowPrice", "low"])),
                "Volume": _to_float(_pick_key(item, ["totalTradeQuantity", "volume", "tradedQuantity", "qty"]), 0.0),
                "Turnover": _to_float(_pick_key(item, ["totalTradeValue", "turnover", "amount"]), 0.0),
            }
        )
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.dropna(subset=["Symbol", "LTP"]).drop_duplicates(subset=["Symbol"]).reset_index(drop=True)
    return df


def _normalize_merolagani_live(raw_table):
    raw_table.columns = [str(c).strip() for c in raw_table.columns]
    cols_lower = {c.lower(): c for c in raw_table.columns}

    def find_col(candidates):
        for cand in candidates:
            for lc, orig in cols_lower.items():
                if cand in lc:
                    return orig
        return None

    sym_col = find_col(["symbol", "script", "scrip"])
    ltp_col = find_col(["ltp", "last"])
    chg_col = find_col(["% change", "pct", "change"])
    high_col = find_col(["high"])
    low_col = find_col(["low"])
    open_col = find_col(["open"])
    qty_col = find_col(["qty", "quantity", "volume"])
    turn_col = find_col(["turnover", "amount"])

    if not sym_col or not ltp_col:
        return pd.DataFrame()

    df = raw_table[raw_table[sym_col].astype(str).str.match(r"^[A-Z0-9]{2,10}$")].copy()
    if df.empty:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            "Symbol": df[sym_col].astype(str).str.upper().str.strip(),
            "Name": df[sym_col].astype(str).map(lambda s: STOCKS.get(s.upper().strip(), s)),
            "LTP": df[ltp_col].map(_to_float),
            "Change %": df[chg_col].map(_to_float) if chg_col else np.nan,
            "Prev Close": np.nan,
            "Open": df[open_col].map(_to_float) if open_col else np.nan,
            "High": df[high_col].map(_to_float) if high_col else np.nan,
            "Low": df[low_col].map(_to_float) if low_col else np.nan,
            "Volume": df[qty_col].map(lambda x: _to_float(x, 0.0)) if qty_col else 0.0,
            "Turnover": df[turn_col].map(lambda x: _to_float(x, 0.0)) if turn_col else 0.0,
        }
    )
    return out.dropna(subset=["Symbol", "LTP"]).drop_duplicates(subset=["Symbol"]).reset_index(drop=True)


@st.cache_data(ttl=120, show_spinner=False)
def fetch_live_market():
    """Fetch live NEPSE market via NepseUnofficialApi first, then Merolagani fallback."""
    index_info = {"index": None, "change": None, "pct_change": None, "status": "Unknown"}

    try:
        raw_live = _call_nepse("getLiveMarket")
        if isinstance(raw_live, dict) and "content" in raw_live:
            raw_live = raw_live["content"]
        if isinstance(raw_live, list) and raw_live:
            live_df = _normalize_live_records(raw_live)
            if not live_df.empty:
                try:
                    idx_data = _call_nepse("getNepseIndex")
                    if isinstance(idx_data, list):
                        for row in idx_data:
                            if str(row.get("index", "")).upper() in ("NEPSE INDEX", "NEPSE"):
                                index_info["index"] = _to_float(row.get("currentValue"))
                                index_info["change"] = _to_float(row.get("change"))
                                index_info["pct_change"] = _to_float(row.get("perChange"))
                                break
                    elif isinstance(idx_data, dict):
                        index_info["index"] = _to_float(_pick_key(idx_data, ["currentValue", "nepseIndex", "index"]))
                        index_info["change"] = _to_float(_pick_key(idx_data, ["change"]))
                        index_info["pct_change"] = _to_float(_pick_key(idx_data, ["perChange", "percentageChange"]))
                except Exception:
                    pass
                try:
                    status = _call_nepse("getMarketStatus")
                    if isinstance(status, dict):
                        index_info["status"] = status.get("isOpen", status.get("status", "Fetched"))
                except Exception:
                    pass
                return live_df, "NepseUnofficialApi (nepalstock.com)", index_info
    except Exception:
        pass

    try:
        r = requests.get("https://merolagani.com/LatestMarket.aspx", headers=HEADERS, timeout=20)
        if r.status_code == 200:
            tables = pd.read_html(io.StringIO(r.text))
            for t in tables:
                cols = [str(c).lower() for c in t.columns]
                if any("script" in c or "symbol" in c for c in cols) and any("ltp" in c for c in cols):
                    live_df = _normalize_merolagani_live(t)
                    if not live_df.empty:
                        return live_df, "Merolagani (Fallback)", index_info
    except Exception:
        pass

    return pd.DataFrame(), "Unavailable", index_info


def _normalize_history_df(df_in):
    """Standardize any OHLCV history DataFrame to tz-naive DatetimeIndex + Open, High, Low, Close, Volume."""
    if df_in is None or df_in.empty:
        return pd.DataFrame()
    df = df_in.copy()
    if isinstance(df.index, pd.DatetimeIndex) and "Date" not in df.columns:
        df = df.reset_index()

    col_map = {str(c).lower().strip(): c for c in df.columns}

    def match_col(candidates):
        for cand in candidates:
            if cand in col_map:
                return col_map[cand]
        for cand in candidates:
            for lc, orig in col_map.items():
                if cand in lc:
                    return orig
        return None

    date_col = match_col(["date", "businessdate", "business_date", "published date", "published_date", "tradeddate"])
    close_col = match_col(["close", "closeprice", "closing price", "ltp", "lasttradedprice"])
    open_col = match_col(["open", "openprice"])
    high_col = match_col(["high", "highprice"])
    low_col = match_col(["low", "lowprice"])
    vol_col = match_col(["volume", "totaltradedquantity", "totaltradequantity", "traded quantity", "qty", "vol"])

    if not date_col or not close_col:
        return pd.DataFrame()

    out = pd.DataFrame()
    out["Date"] = pd.to_datetime(df[date_col], errors="coerce").dt.tz_localize(None)
    out["Close"] = df[close_col].map(_to_float)
    out["Open"] = df[open_col].map(_to_float) if open_col else out["Close"]
    out["High"] = df[high_col].map(_to_float) if high_col else out["Close"]
    out["Low"] = df[low_col].map(_to_float) if low_col else out["Close"]
    out["Volume"] = df[vol_col].map(lambda x: _to_float(x, 0.0)) if vol_col else 0.0

    out = out.dropna(subset=["Date", "Close"])
    if out.empty:
        return pd.DataFrame()

    out["Open"] = out["Open"].fillna(out["Close"])
    out["High"] = np.maximum(out["High"].fillna(out["Close"]), np.maximum(out["Open"], out["Close"]))
    out["Low"] = np.minimum(out["Low"].fillna(out["Close"]), np.minimum(out["Open"], out["Close"]))
    out["Volume"] = out["Volume"].fillna(0.0)

    out = out.sort_values("Date").drop_duplicates(subset=["Date"], keep="last").set_index("Date")
    return out[["Open", "High", "Low", "Close", "Volume"]]


@st.cache_data(ttl=600, show_spinner=False)
def fetch_nepse_history(symbol):
    try:
        hist = _call_nepse("getCompanyPriceVolumeHistory", symbol)
        if isinstance(hist, dict) and "content" in hist:
            hist = hist["content"]
        if isinstance(hist, list) and hist:
            norm = _normalize_history_df(pd.DataFrame(hist))
            if not norm.empty:
                return norm, "NepseUnofficialApi"
    except Exception:
        pass

    try:
        r = requests.get(f"https://merolagani.com/CompanyDetail.aspx?symbol={symbol}", headers=HEADERS, timeout=20)
        if r.status_code == 200:
            tables = pd.read_html(io.StringIO(r.text))
            for t in tables:
                norm = _normalize_history_df(t)
                if not norm.empty and len(norm) >= 5:
                    return norm, "Merolagani"
    except Exception:
        pass

    return pd.DataFrame(), "None"


def parse_uploaded_history(uploaded_file):
    name = uploaded_file.name.lower()
    raw = pd.read_excel(uploaded_file) if name.endswith((".xlsx", ".xls")) else pd.read_csv(uploaded_file)
    return _normalize_history_df(raw), raw


def demo_history(symbol, days=260):
    seed = sum(ord(ch) for ch in symbol)
    rng_gen = np.random.default_rng(seed)
    dates = pd.bdate_range(end=datetime.date.today(), periods=days)
    close = np.maximum(20.0, 350.0 + np.cumsum(rng_gen.normal(0.15, 5.0, len(dates))))
    df = pd.DataFrame(
        {
            "Open": close * (1 + rng_gen.normal(0, 0.008, len(dates))),
            "High": close * (1 + rng_gen.uniform(0.002, 0.025, len(dates))),
            "Low": close * (1 - rng_gen.uniform(0.002, 0.025, len(dates))),
            "Close": close,
            "Volume": rng_gen.integers(25000, 350000, len(dates)),
        },
        index=dates,
    )
    df["High"] = np.maximum(df["High"], np.maximum(df["Open"], df["Close"]))
    df["Low"] = np.minimum(df["Low"], np.minimum(df["Open"], df["Close"]))
    return df


# ---------- 4. INDICATORS, RISK (VAR / SORTINO / SHARPE) & UNUSUAL MOVES ----------
def add_indicators(df):
    df = df.copy()
    close = df["Close"]
    df["EMA20"] = close.ewm(span=20, adjust=False).mean()
    df["EMA50"] = close.ewm(span=50, adjust=False).mean()

    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    rs = gain.rolling(14).mean() / loss.rolling(14).mean().replace(0, np.nan)
    df["RSI"] = 100 - (100 / (1 + rs))

    df["MACD"] = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    df["MACD_Signal"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["MACD_Hist"] = df["MACD"] - df["MACD_Signal"]

    ma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std()
    df["BB_Upper"] = ma20 + 2 * std20
    df["BB_Lower"] = ma20 - 2 * std20

    # True Range / ATR (14) for Fund Manager stop-loss sizing
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    df["ATR14"] = tr.rolling(14).mean()

    df["Daily_Return"] = close.pct_change()
    df["Log_Return"] = np.log(close / prev_close)
    df["Volatility"] = df["Daily_Return"].rolling(30).std() * np.sqrt(252) * 100
    df["Avg_Volume_20"] = df["Volume"].rolling(20).mean()
    df["Cum_Peak"] = close.cummax()
    df["Drawdown_Pct"] = ((close / df["Cum_Peak"]) - 1.0) * 100.0
    return df


def simple_trend(df):
    if len(df) < 50:
        return "Sideways / Short History"
    last = df.iloc[-1]
    if last["EMA20"] > last["EMA50"] and last["Close"] > last["EMA20"]:
        return "Uptrend ⬆️"
    if last["EMA20"] < last["EMA50"] and last["Close"] < last["EMA20"]:
        return "Downtrend ⬇️"
    return "Sideways / Mixed ➡️"


def compute_var_metrics(df, portfolio_value=100000.0):
    rets = df["Daily_Return"].dropna()
    if len(rets) < 10:
        return {
            "var95_1d_pct": 0.0,
            "var99_1d_pct": 0.0,
            "param_var95_1d_pct": 0.0,
            "var95_30d_pct": 0.0,
            "cvar95_1d_pct": 0.0,
            "var95_1d_npr": 0.0,
            "var99_1d_npr": 0.0,
            "var95_30d_npr": 0.0,
            "ann_vol_pct": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "max_dd_pct": 0.0,
        }

    q05 = float(np.percentile(rets, 5))
    q01 = float(np.percentile(rets, 1))
    var95_1d = max(0.0, -q05)
    var99_1d = max(0.0, -q01)

    mu = float(rets.mean())
    sigma = float(rets.std())
    param_var95_1d = max(0.0, -(mu - 1.64485 * sigma))
    var95_30d = var95_1d * np.sqrt(30)

    tail = rets[rets <= q05]
    cvar95_1d = max(0.0, -float(tail.mean())) if len(tail) > 0 else var95_1d

    ann_vol = sigma * np.sqrt(252)
    ann_ret = mu * 252
    rf = 0.05
    sharpe = (ann_ret - rf) / ann_vol if ann_vol > 0 else 0.0

    downside = rets[rets < 0]
    downside_vol = float(downside.std()) * np.sqrt(252) if len(downside) > 2 else ann_vol
    sortino = (ann_ret - rf) / downside_vol if downside_vol > 0 else 0.0

    max_dd = float(df["Drawdown_Pct"].min()) if "Drawdown_Pct" in df.columns else 0.0

    return {
        "var95_1d_pct": var95_1d * 100.0,
        "var99_1d_pct": var99_1d * 100.0,
        "param_var95_1d_pct": param_var95_1d * 100.0,
        "var95_30d_pct": min(100.0, var95_30d * 100.0),
        "cvar95_1d_pct": cvar95_1d * 100.0,
        "var95_1d_npr": portfolio_value * var95_1d,
        "var99_1d_npr": portfolio_value * var99_1d,
        "var95_30d_npr": portfolio_value * min(1.0, var95_30d),
        "ann_vol_pct": ann_vol * 100.0,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_dd_pct": max_dd,
    }


def detect_unusual_movements(live_df, pct_thresh=3.0, vol_mult=2.0):
    if live_df is None or live_df.empty:
        return pd.DataFrame()
    df = live_df.copy()
    med_vol = float(df["Volume"][df["Volume"] > 0].median()) if (df["Volume"] > 0).any() else 0.0
    flagged_rows = []
    for _, row in df.iterrows():
        pct = row.get("Change %", np.nan)
        vol = row.get("Volume", 0.0)
        reasons = []
        if pd.notna(pct) and abs(pct) >= 9.0:
            reasons.append(f"Near Circuit ({pct:+.2f}%)")
        elif pd.notna(pct) and abs(pct) >= pct_thresh:
            reasons.append(f"Big Move ({pct:+.2f}%)")
        if med_vol > 0 and pd.notna(vol) and vol >= med_vol * vol_mult:
            reasons.append(f"Volume {vol / med_vol:.1f}x market median")
        if reasons:
            flagged_rows.append(
                {
                    "Symbol": row["Symbol"],
                    "Name": row["Name"],
                    "LTP": row["LTP"],
                    "Change %": round(pct, 2) if pd.notna(pct) else np.nan,
                    "Volume": int(vol) if pd.notna(vol) else 0,
                    "Turnover": round(row["Turnover"], 2) if pd.notna(row["Turnover"]) else 0.0,
                    "Trigger Reason": " | ".join(reasons),
                }
            )
    out = pd.DataFrame(flagged_rows)
    if not out.empty and "Change %" in out.columns:
        out = out.sort_values(by="Change %", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
    return out


# ---------- 5. VOLATILITY-SCALED BLOCK BOOTSTRAP (ZERO DRIFT) + STRESS SCENARIOS ----------
STRESS_SCENARIOS = {
    "Baseline (Vol-Scaled Zero Drift)": {
        "vol_mult": 1.0,
        "day1_shock_pct": 0.0,
        "tail_filter": None,
        "description": "Zero-drift volatility-scaled block bootstrap calibrated to current EWMA volatility.",
    },
    "Liquidity Freeze / High Volatility (2.0x Vol)": {
        "vol_mult": 2.0,
        "day1_shock_pct": 0.0,
        "tail_filter": None,
        "description": "Doubles current volatility regime (2.0x) while keeping zero drift.",
    },
    "NEPSE Market Crash Stress (-5% Shock + 1.75x Vol)": {
        "vol_mult": 1.75,
        "day1_shock_pct": -5.0,
        "tail_filter": "bear",
        "description": "Day-1 -5% gap shock followed by 1.75x volatility sampling from adverse return blocks.",
    },
    "Circuit-Down Tail Stress (-10% Circuit + 1.5x Vol)": {
        "vol_mult": 1.5,
        "day1_shock_pct": -10.0,
        "tail_filter": None,
        "description": "Immediate -10% NEPSE lower-circuit shock followed by 1.5x vol block bootstrap.",
    },
    "Bullish Catalyst Stress (+5% Breakout + 1.5x Vol)": {
        "vol_mult": 1.5,
        "day1_shock_pct": 5.0,
        "tail_filter": "bull",
        "description": "Day-1 +5% upside catalyst followed by 1.5x vol sampling from positive return blocks.",
    },
}


def run_vol_scaled_block_bootstrap(
    last_price,
    log_returns,
    days=30,
    simulations=5000,
    block_size=5,
    vol_mult=1.0,
    day1_shock_pct=0.0,
    tail_filter=None,
    fixed_seed=False,
):
    """
    Volatility-scaled Moving Block Bootstrap with strict zero drift.
    1) De-mean historical log returns -> zero drift.
    2) Estimate EWMA volatility sigma_t and standardize residuals z_t = r_t / sigma_t.
    3) Rescale residuals to current volatility regime: r_hat_t = z_t * sigma_now * vol_mult, re-centered to zero mean.
    4) Sample contiguous blocks of length `block_size` to preserve volatility clustering and fat tails.
    5) Optionally apply a Day-1 stress shock (`day1_shock_pct`) or tail-block filter.
    """
    rets = log_returns.dropna()
    rng = np.random.default_rng(42 if fixed_seed else None)

    if len(rets) < 10:
        sigma_now = 0.02 * vol_mult
        sampled = rng.normal(0.0, sigma_now, size=(simulations, days))
        sampled = sampled - sampled.mean()
    else:
        centered = rets - float(rets.mean())
        ewma_vol = centered.ewm(span=20, min_periods=5).std()
        fallback_vol = max(float(centered.std()), 1e-4)
        ewma_vol = ewma_vol.bfill().fillna(fallback_vol).clip(lower=1e-4)
        sigma_now = float(ewma_vol.iloc[-1])

        scaled = (centered / ewma_vol) * sigma_now * vol_mult
        # Enforce strict zero drift on the rescaled return pool
        scaled = (scaled - float(scaled.mean())).to_numpy(dtype=float)

        b_len = max(1, min(int(block_size), len(scaled) // 2))
        num_blocks = len(scaled) - b_len + 1
        offsets = np.arange(b_len)
        all_blocks = scaled[np.arange(num_blocks)[:, None] + offsets[None, :]]  # (num_blocks, b_len)

        # Optional stress tail filter while preserving zero-drift/stress interpretation
        if tail_filter == "bear" and num_blocks >= 10:
            block_sums = all_blocks.sum(axis=1)
            cutoff = np.percentile(block_sums, 50)
            pool = all_blocks[block_sums <= cutoff]
        elif tail_filter == "bull" and num_blocks >= 10:
            block_sums = all_blocks.sum(axis=1)
            cutoff = np.percentile(block_sums, 50)
            pool = all_blocks[block_sums >= cutoff]
        else:
            pool = all_blocks

        n_needed_blocks = int(np.ceil(days / b_len))
        chosen_idx = rng.integers(0, len(pool), size=(simulations, n_needed_blocks))
        sampled = pool[chosen_idx].reshape(simulations, n_needed_blocks * b_len)[:, :days]

        if tail_filter is None:
            # Re-center across paths so ensemble drift remains strictly zero
            sampled = sampled - float(sampled.mean())

    if day1_shock_pct != 0.0:
        shock_log = float(np.log(max(0.05, 1.0 + day1_shock_pct / 100.0)))
        sampled[:, 0] = shock_log

    paths = last_price * np.exp(np.cumsum(sampled, axis=1))
    paths = np.hstack([np.full((simulations, 1), last_price), paths])
    return paths


def summarize_bootstrap_scenarios(last_price, log_returns, days, simulations, block_size, fixed_seed):
    rows = []
    for name, cfg in STRESS_SCENARIOS.items():
        paths = run_vol_scaled_block_bootstrap(
            last_price,
            log_returns,
            days=days,
            simulations=simulations,
            block_size=block_size,
            vol_mult=cfg["vol_mult"],
            day1_shock_pct=cfg["day1_shock_pct"],
            tail_filter=cfg["tail_filter"],
            fixed_seed=fixed_seed,
        )
        end_p = paths[:, -1]
        p_up = float((end_p > last_price).mean() * 100.0)
        rows.append(
            {
                "Scenario": name,
                "Prob Up %": round(p_up, 1),
                "Prob Down %": round(100.0 - p_up, 1),
                "Median Day-N": round(float(np.median(end_p)), 2),
                "95th %ile (Bull)": round(float(np.percentile(end_p, 95)), 2),
                "5th %ile (95% Tail)": round(float(np.percentile(end_p, 5)), 2),
                "1st %ile (Extreme Tail)": round(float(np.percentile(end_p, 1)), 2),
            }
        )
    return pd.DataFrame(rows)


# ---------- 6. NEWS, MARKET MOOD & QUANT FUND MANAGER ----------
POS_WORDS = {
    "profit", "growth", "increase", "increased", "dividend", "bonus", "record",
    "approval", "approved", "rise", "rising", "gain", "positive", "strong",
    "expansion", "revenue", "merger", "acquisition", "upgrade", "outperform",
    "surge", "jump", "higher", "bullish", "rally", "soar", "boost", "eps",
    "right", "recover", "recovery", "high",
}
NEG_WORDS = {
    "loss", "decline", "decrease", "decreased", "fall", "falling", "drop",
    "negative", "fraud", "penalty", "fine", "warning", "risk", "default",
    "provision", "weak", "poor", "downturn", "investigation", "scam", "delay",
    "lower", "halted", "bearish", "crash", "slump", "npl", "npa", "suspend",
    "suspended", "selloff", "plunge",
}


def classify_sentiment(text):
    tokens = re.findall(r"[a-z]+", text.lower())
    pos = sum(1 for t in tokens if t in POS_WORDS)
    neg = sum(1 for t in tokens if t in NEG_WORDS)
    if pos + neg == 0:
        return 0.0, "Neutral"
    score = (pos - neg) / (pos + neg)
    if score > 0.1:
        return score, "Favourable"
    if score < -0.1:
        return score, "Non Favourable"
    return score, "Neutral"


@st.cache_data(ttl=300, show_spinner=False)
def get_news(query):
    urls = [
        f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query)}&hl=en-NP&gl=NP&ceid=NP:en",
        f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en",
    ]
    items = []
    seen = set()
    for url in urls:
        feed = feedparser.parse(url)
        for e in feed.entries[:20]:
            title = e.get("title", "")
            if not title or title in seen:
                continue
            seen.add(title)
            score, label = classify_sentiment(title)
            items.append(
                {
                    "title": title,
                    "link": e.get("link", ""),
                    "date": e.get("published", ""),
                    "score": score,
                    "label": label,
                }
            )
        if items:
            break
    return items


def compute_market_mood(live_df, index_info, market_news):
    adv = dec = unch = 0
    breadth_score = 50.0
    if live_df is not None and not live_df.empty and "Change %" in live_df.columns:
        chg = live_df["Change %"].dropna()
        adv = int((chg > 0).sum())
        dec = int((chg < 0).sum())
        unch = int((chg == 0).sum())
        total = adv + dec
        if total > 0:
            breadth_score = (adv / total) * 100.0

    idx_pct = index_info.get("pct_change")
    idx_score = 50.0
    if idx_pct is not None and pd.notna(idx_pct):
        idx_score = max(0.0, min(100.0, 50.0 + idx_pct * 10.0))

    news_avg = sum(n["score"] for n in market_news) / len(market_news) if market_news else 0.0
    news_score = max(0.0, min(100.0, 50.0 + news_avg * 50.0))

    mood_score = 0.50 * breadth_score + 0.25 * idx_score + 0.25 * news_score
    if mood_score >= 68:
        mood_label = "Risk-On / Bullish 🟢"
    elif mood_score >= 55:
        mood_label = "Constructive / Mild Bullish 🟢"
    elif mood_score >= 45:
        mood_label = "Neutral / Selective 🟡"
    elif mood_score >= 32:
        mood_label = "Defensive / Weak 🔴"
    else:
        mood_label = "Risk-Off / Bearish 🔴"

    return {
        "score": round(mood_score, 1),
        "label": mood_label,
        "advancers": adv,
        "decliners": dec,
        "unchanged": unch,
        "ad_ratio": round(adv / dec, 2) if dec > 0 else float(adv),
        "news_avg": round(news_avg, 2),
    }


def quant_fund_manager_memo(df, mood_info, stock_news_score, var_metrics, boot_paths, portfolio_npr):
    """
    Institutional Quantitative Fund Manager decision engine combining:
    - Trend & Momentum alpha factors
    - Tail risk (Historical VaR, CVaR, Volatility-Scaled Block Bootstrap downside)
    - Risk-adjusted quality (Sharpe, Sortino, Drawdown)
    - NEPSE Market Mood & News Sentiment
    Outputs: PURCHASE / HOLD / SALE decision, conviction, position sizing, stop-loss & target.
    """
    last = df.iloc[-1]
    close = float(last["Close"])
    rsi = float(last["RSI"]) if pd.notna(last["RSI"]) else 50.0
    atr = float(last["ATR14"]) if pd.notna(last["ATR14"]) else close * 0.025

    # 1. Trend & Momentum Alpha Score (0-100)
    alpha_score = 50.0
    rationale = []
    if float(last["EMA20"]) > float(last["EMA50"]):
        alpha_score += 14
        rationale.append("✅ **Trend Structure:** EMA20 > EMA50 confirms primary medium-term uptrend.")
    else:
        alpha_score -= 14
        rationale.append("❌ **Trend Structure:** EMA20 < EMA50 indicates primary downtrend pressure.")

    if close > float(last["EMA20"]):
        alpha_score += 7
        rationale.append("✅ **Price Action:** Spot price holding above 20-day EMA support.")
    else:
        alpha_score -= 7
        rationale.append("❌ **Price Action:** Trading below 20-day EMA dynamic resistance.")

    if float(last["MACD"]) > float(last["MACD_Signal"]):
        alpha_score += 10
        rationale.append("✅ **Momentum:** Positive MACD spread above signal line.")
    else:
        alpha_score -= 10
        rationale.append("❌ **Momentum:** Negative MACD spread below signal line.")

    if 42 <= rsi <= 65:
        alpha_score += 7
        rationale.append(f"✅ **RSI Regime ({rsi:.1f}):** Institutional accumulation band without exhaustion.")
    elif rsi > 72:
        alpha_score -= 10
        rationale.append(f"⚠️ **RSI Regime ({rsi:.1f}):** Overbought territory — high mean-reversion pullback risk.")
    elif rsi < 30:
        alpha_score += 4
        rationale.append(f"💡 **RSI Regime ({rsi:.1f}):** Deeply oversold — contrarian bounce potential, scale carefully.")

    mom30 = 0.0
    if len(df) >= 30:
        mom30 = (close / float(df["Close"].iloc[-30]) - 1.0) * 100.0
        if mom30 > 5:
            alpha_score += 8
            rationale.append(f"✅ **30D Relative Strength:** +{mom30:.1f}% positive trailing momentum.")
        elif mom30 < -5:
            alpha_score -= 8
            rationale.append(f"❌ **30D Relative Strength:** {mom30:.1f}% negative trailing momentum.")

    alpha_score = max(0.0, min(100.0, alpha_score))

    # 2. Risk & Tail Quality Score (0-100)
    risk_score = 55.0
    var95 = var_metrics["var95_1d_pct"]
    cvar95 = var_metrics["cvar95_1d_pct"]
    sharpe = var_metrics["sharpe"]
    sortino = var_metrics["sortino"]

    if sharpe >= 1.0:
        risk_score += 15
        rationale.append(f"✅ **Risk-Adjusted Alpha:** Strong Sharpe ({sharpe:.2f}) and Sortino ({sortino:.2f}).")
    elif sharpe < 0:
        risk_score -= 12
        rationale.append(f"❌ **Risk-Adjusted Alpha:** Negative Sharpe ({sharpe:.2f}) — return not compensating risk.")

    if var95 > 4.0 or cvar95 > 5.5:
        risk_score -= 15
        rationale.append(f"⚠️ **Tail Risk Alert:** 1D 95% VaR is -{var95:.2f}% (CVaR -{cvar95:.2f}%). Size down.")
    elif 0 < var95 <= 2.5:
        risk_score += 10
        rationale.append(f"✅ **Tail Control:** Contained 1D 95% VaR at -{var95:.2f}%.")

    end_prices = boot_paths[:, -1]
    boot_p5_loss = ((np.percentile(end_prices, 5) / close) - 1.0) * 100.0
    boot_p95_gain = ((np.percentile(end_prices, 95) / close) - 1.0) * 100.0
    risk_score = max(0.0, min(100.0, risk_score))

    # 3. Sentiment & Market Mood Blend
    mood_score = mood_info["score"]
    news_score = max(0.0, min(100.0, 50.0 + stock_news_score * 50.0))

    # Institutional Weighting: 45% Alpha/Trend, 25% Risk/VaR Quality, 20% Market Mood, 10% Stock News
    composite = round(0.45 * alpha_score + 0.25 * risk_score + 0.20 * mood_score + 0.10 * news_score, 1)

    if composite >= 72:
        action = "PURCHASE (STRONG BUY / OVERWEIGHT)"
        short_call = "PURCHASE"
        badge = "success"
        conviction = "High Conviction"
        target_alloc_pct = min(20.0, max(8.0, round(18.0 - var95 * 1.5, 1)))
    elif composite >= 58:
        action = "PURCHASE (ACCUMULATE)"
        short_call = "PURCHASE"
        badge = "success"
        conviction = "Moderate-High Conviction"
        target_alloc_pct = min(14.0, max(5.0, round(12.0 - var95 * 1.0, 1)))
    elif composite >= 44:
        action = "HOLD (NEUTRAL / MONITOR)"
        short_call = "HOLD"
        badge = "warning"
        conviction = "Neutral / Wait for Confirmation"
        target_alloc_pct = 5.0
    elif composite >= 32:
        action = "SALE (REDUCE / TRIM)"
        short_call = "SALE"
        badge = "error"
        conviction = "Defensive / Trim Exposure"
        target_alloc_pct = 0.0
    else:
        action = "SALE (EXIT / AVOID)"
        short_call = "SALE"
        badge = "error"
        conviction = "High Conviction Exit"
        target_alloc_pct = 0.0

    # Volatility-budgeted Stop-Loss (2 * ATR14 or 2.5 * 1D VaR) & Target (20D high / 3 * ATR14)
    stop_dist = max(atr * 1.8, close * (var95 / 100.0) * 2.0)
    stop_loss = max(0.0, close - stop_dist)
    recent_res = float(df.tail(20)["High"].max())
    target_price = max(recent_res, close + stop_dist * 2.0)
    rr_ratio = (target_price - close) / max(1e-6, (close - stop_loss))
    alloc_npr = portfolio_npr * (target_alloc_pct / 100.0)
    est_shares = int(alloc_npr // close) if close > 0 else 0

    return {
        "composite": composite,
        "alpha_score": round(alpha_score, 1),
        "risk_score": round(risk_score, 1),
        "action": action,
        "short_call": short_call,
        "badge": badge,
        "conviction": conviction,
        "target_alloc_pct": target_alloc_pct,
        "alloc_npr": alloc_npr,
        "est_shares": est_shares,
        "stop_loss": stop_loss,
        "target_price": target_price,
        "rr_ratio": rr_ratio,
        "boot_p5_loss": boot_p5_loss,
        "boot_p95_gain": boot_p95_gain,
        "rationale": rationale,
    }


def compute_auto_entry_target(df, spot_price, var_metrics):
    """Disciplined Fund Manager auto buy-entry target (pullback to EMA20 or 1D VaR dip)."""
    if df is not None and not df.empty and "EMA20" in df.columns and pd.notna(df["EMA20"].iloc[-1]):
        ema20 = float(df["EMA20"].iloc[-1])
        if 0 < ema20 < spot_price:
            return round(max(ema20, spot_price * 0.96), 2)
    dip_pct = max(0.012, min(0.04, var_metrics.get("var95_1d_pct", 2.0) / 150.0))
    return round(spot_price * (1.0 - dip_pct), 2)


@st.cache_data(ttl=600, show_spinner=False)
def scan_top_buy_recommendations(live_df, mood_score, advancers, decliners, portfolio_npr, candidate_symbols):
    """Analyze NEPSE stocks using full quant history where available, else live market breadth & liquidity."""
    mood_stub = {
        "score": mood_score,
        "advancers": advancers,
        "decliners": decliners,
        "label": "Market",
        "unchanged": 0,
        "ad_ratio": 1.0,
        "news_avg": 0.0,
    }
    live_map = {}
    max_turn = 1.0
    if live_df is not None and not live_df.empty:
        max_turn = max(1.0, float(live_df["Turnover"].max()))
        for _, lr in live_df.iterrows():
            live_map[str(lr["Symbol"]).upper().strip()] = lr

    # Prioritize core watchlist + top liquid live symbols (cap at 30 for responsive scans)
    ordered_syms = list(dict.fromkeys(list(candidate_symbols)))[:30]
    rows = []

    for sym in ordered_syms:
        lr = live_map.get(sym)
        hist_df, _ = fetch_nepse_history(sym)

        if not hist_df.empty and len(hist_df) >= 30:
            if lr is not None and pd.notna(lr["LTP"]):
                today_ts = pd.Timestamp(datetime.date.today())
                if hist_df.index.max() < today_ts:
                    ltp_v = float(lr["LTP"])
                    bar = pd.DataFrame(
                        {
                            "Open": [float(lr["Open"]) if pd.notna(lr["Open"]) else ltp_v],
                            "High": [float(lr["High"]) if pd.notna(lr["High"]) else ltp_v],
                            "Low": [float(lr["Low"]) if pd.notna(lr["Low"]) else ltp_v],
                            "Close": [ltp_v],
                            "Volume": [float(lr["Volume"]) if pd.notna(lr["Volume"]) else 0.0],
                        },
                        index=[today_ts],
                    )
                    hist_df = pd.concat([hist_df, bar])

            ind_df = add_indicators(hist_df)
            spot = float(ind_df["Close"].iloc[-1])
            vm = compute_var_metrics(ind_df, portfolio_value=float(portfolio_npr))
            boot = run_vol_scaled_block_bootstrap(spot, ind_df["Log_Return"], days=30, simulations=1000, block_size=5, fixed_seed=True)
            memo = quant_fund_manager_memo(ind_df, mood_stub, 0.0, vm, boot, float(portfolio_npr))
            entry_p = compute_auto_entry_target(ind_df, spot, vm)
            rows.append(
                {
                    "Symbol": sym,
                    "Name": str(lr["Name"]) if lr is not None else STOCKS.get(sym, sym),
                    "Live LTP": round(spot, 2),
                    "Day %": round(float(lr["Change %"]), 2) if lr is not None and pd.notna(lr["Change %"]) else 0.0,
                    "Composite Score": memo["composite"],
                    "Call": memo["short_call"],
                    "Auto Buy Target": entry_p,
                    "Auto Sell Target": round(memo["target_price"], 2),
                    "Stop-Loss": round(memo["stop_loss"], 2),
                    "1D VaR (95%)": f"-{vm['var95_1d_pct']:.2f}%",
                    "Sharpe": round(vm["sharpe"], 2),
                    "Basis": "Full Quant + History",
                }
            )
        elif lr is not None and pd.notna(lr["LTP"]):
            ltp = float(lr["LTP"])
            chg = float(lr["Change %"]) if pd.notna(lr["Change %"]) else 0.0
            high = float(lr["High"]) if pd.notna(lr["High"]) and float(lr["High"]) > 0 else ltp
            low = float(lr["Low"]) if pd.notna(lr["Low"]) and float(lr["Low"]) > 0 else ltp
            turn = float(lr["Turnover"]) if pd.notna(lr["Turnover"]) else 0.0

            intraday_pos = (ltp - low) / max(0.01, high - low) if high > low else 0.5
            liq_score = min(1.0, np.log1p(turn) / max(1.0, np.log1p(max_turn)))
            # Balanced momentum score: steady positive gain (0.5% to 6%) + strong close near high + liquidity
            mom_pts = 18.0 if 0.5 <= chg <= 6.0 else (10.0 if chg > 6.0 else (5.0 if chg >= -1.0 else -12.0))
            live_score = round(
                max(0.0, min(100.0, 0.45 * (45.0 + mom_pts + intraday_pos * 18.0) + 0.35 * (45.0 + liq_score * 45.0) + 0.20 * mood_score)),
                1,
            )
            call = "PURCHASE" if live_score >= 58 else ("HOLD" if live_score >= 44 else "SALE")
            rows.append(
                {
                    "Symbol": sym,
                    "Name": str(lr["Name"]),
                    "Live LTP": round(ltp, 2),
                    "Day %": round(chg, 2),
                    "Composite Score": live_score,
                    "Call": call,
                    "Auto Buy Target": round(ltp * 0.985, 2),
                    "Auto Sell Target": round(max(high, ltp * 1.08), 2),
                    "Stop-Loss": round(min(low * 0.98, ltp * 0.94), 2),
                    "1D VaR (95%)": "N/A (Live)",
                    "Sharpe": np.nan,
                    "Basis": "Live Market Flow",
                }
            )

    if not rows:
        return pd.DataFrame()

    out = pd.DataFrame(rows)
    out["_hist_prio"] = (out["Basis"] == "Full Quant + History").astype(int)
    out = out.sort_values(by=["Composite Score", "_hist_prio"], ascending=[False, False]).drop(columns=["_hist_prio"]).reset_index(drop=True)
    out.insert(0, "Rank", range(1, len(out) + 1))
    return out


def process_target_buy_orders(live_df):
    """Auto-buy into My Portfolio when live NEPSE LTP hits any pending target buy rule."""
    if "target_buy_orders" not in st.session_state or live_df is None or live_df.empty:
        return []
    if "portfolio_holdings" not in st.session_state:
        st.session_state.portfolio_holdings = {}

    live_map = {str(r["Symbol"]).upper().strip(): r for _, r in live_df.iterrows()}
    executed_now = []
    for order in st.session_state.target_buy_orders:
        if order.get("Status") != "Pending":
            continue
        sym = order["Symbol"]
        lr = live_map.get(sym)
        if lr is None or pd.isna(lr["LTP"]):
            continue
        ltp = float(lr["LTP"])
        target = float(order["Target_Price"])
        trig = order.get("Trigger", "<= Target (Dip Buy)")
        hit = (ltp <= target) if trig.startswith("<=") else (ltp >= target)
        if hit and target > 0:
            qty = int(order["Qty"])
            existing = st.session_state.portfolio_holdings.get(sym)
            if existing:
                old_q = int(existing["Qty"])
                old_bp = float(existing["Buy_Price"])
                new_q = old_q + qty
                new_bp = ((old_q * old_bp) + (qty * ltp)) / new_q if old_bp > 0 else ltp
                existing["Qty"] = new_q
                existing["Buy_Price"] = round(new_bp, 2)
            else:
                st.session_state.portfolio_holdings[sym] = {
                    "Qty": qty,
                    "Buy_Price": round(ltp, 2),
                    "Target_Mode": "Auto (Fund Manager)",
                    "Sell_Target": 0.0,
                    "Stop_Loss": 0.0,
                }
            order["Status"] = "Executed"
            order["Fill_Price"] = round(ltp, 2)
            order["Filled_At"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            executed_now.append(order)
    return executed_now


def evaluate_portfolio_sell_alerts(holdings, live_df, mood_info, portfolio_npr):
    """Evaluate every holding in My Portfolio for Fund Manager Sell Signals, Target Hit, or Stop-Loss Hit."""
    if not holdings:
        return [], pd.DataFrame()
    live_map = {str(r["Symbol"]).upper().strip(): r for _, r in live_df.iterrows()} if (live_df is not None and not live_df.empty) else {}
    alerts = []
    monitor_rows = []

    for sym, info in holdings.items():
        qty = int(info.get("Qty", 0))
        buy_p = float(info.get("Buy_Price", 0.0))
        mode = info.get("Target_Mode", "Auto (Fund Manager)")
        manual_sell = float(info.get("Sell_Target", 0.0))
        manual_stop = float(info.get("Stop_Loss", 0.0))

        lr = live_map.get(sym)
        ltp = float(lr["LTP"]) if (lr is not None and pd.notna(lr["LTP"])) else buy_p

        # Compute Fund Manager auto target/stop & quant rating when history exists
        auto_sell = round((buy_p if buy_p > 0 else ltp) * 1.10, 2) if (buy_p > 0 or ltp > 0) else 0.0
        auto_stop = round((buy_p if buy_p > 0 else ltp) * 0.94, 2) if (buy_p > 0 or ltp > 0) else 0.0
        fm_call = "HOLD"
        fm_score = np.nan

        hist_df, _ = fetch_nepse_history(sym)
        if not hist_df.empty and len(hist_df) >= 20:
            ind = add_indicators(hist_df)
            vm = compute_var_metrics(ind, portfolio_value=float(portfolio_npr))
            boot = run_vol_scaled_block_bootstrap(float(ind["Close"].iloc[-1]), ind["Log_Return"], days=30, simulations=500, block_size=5, fixed_seed=True)
            memo = quant_fund_manager_memo(ind, mood_info, 0.0, vm, boot, float(portfolio_npr))
            auto_sell = round(memo["target_price"], 2)
            auto_stop = round(memo["stop_loss"], 2)
            fm_call = memo["short_call"]
            fm_score = memo["composite"]

        active_sell = manual_sell if (mode == "Manual" and manual_sell > 0) else auto_sell
        active_stop = manual_stop if (mode == "Manual" and manual_stop > 0) else auto_stop
        unreal_pnl = (ltp - buy_p) * qty if (buy_p > 0 and ltp > 0) else 0.0

        reasons = []
        if ltp > 0 and active_sell > 0 and ltp >= active_sell:
            reasons.append(f"🎯 Take-Profit Target Hit (LTP {ltp:,.2f} ≥ {active_sell:,.2f})")
        if ltp > 0 and active_stop > 0 and ltp <= active_stop:
            reasons.append(f"🛑 Stop-Loss Hit (LTP {ltp:,.2f} ≤ {active_stop:,.2f})")
        if fm_call == "SALE":
            reasons.append(f"📉 Fund Manager Quant Downgrade to SALE (Score {fm_score}/100)")

        status = "SELL ALERT 🔴" if reasons else "HOLD / OK 🟢"
        monitor_rows.append(
            {
                "Symbol": sym,
                "Qty": qty,
                "Live LTP": round(ltp, 2),
                "Target Mode": mode,
                "Sell Target": round(active_sell, 2),
                "Stop-Loss": round(active_stop, 2),
                "FM Call": fm_call,
                "Status": status,
            }
        )
        if reasons:
            alerts.append(
                {
                    "Symbol": sym,
                    "Qty": qty,
                    "Live LTP": round(ltp, 2),
                    "Sell Target": round(active_sell, 2),
                    "Stop-Loss": round(active_stop, 2),
                    "Unrealized P&L": round(unreal_pnl, 2),
                    "Reason": " | ".join(reasons),
                }
            )

    return alerts, pd.DataFrame(monitor_rows)


# ---------- 7. TRADINGVIEW-STYLE CHART ----------
def build_tradingview_chart(df, symbol, show_bb=True, lower_pane="RSI"):
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.62, 0.18, 0.20],
    )

    fig.add_trace(
        go.Candlestick(
            x=df.index,
            open=df["Open"],
            high=df["High"],
            low=df["Low"],
            close=df["Close"],
            increasing_line_color="#26a69a",
            increasing_fillcolor="#26a69a",
            decreasing_line_color="#ef5350",
            decreasing_fillcolor="#ef5350",
            name="Price",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(go.Scatter(x=df.index, y=df["EMA20"], mode="lines", name="EMA 20", line=dict(color="#f59e0b", width=1.5)), row=1, col=1)
    fig.add_trace(go.Scatter(x=df.index, y=df["EMA50"], mode="lines", name="EMA 50", line=dict(color="#38bdf8", width=1.5)), row=1, col=1)

    if show_bb and "BB_Upper" in df.columns:
        fig.add_trace(
            go.Scatter(x=df.index, y=df["BB_Upper"], mode="lines", name="BB Upper", line=dict(color="rgba(148,163,184,0.5)", width=1, dash="dot")),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=df.index, y=df["BB_Lower"], mode="lines", name="BB Lower",
                line=dict(color="rgba(148,163,184,0.5)", width=1, dash="dot"),
                fill="tonexty", fillcolor="rgba(148,163,184,0.06)",
            ),
            row=1,
            col=1,
        )

    vol_colors = np.where(df["Close"] >= df["Open"], "rgba(38,166,154,0.7)", "rgba(239,83,80,0.7)")
    fig.add_trace(go.Bar(x=df.index, y=df["Volume"], marker_color=vol_colors, name="Volume", showlegend=False), row=2, col=1)

    if lower_pane == "RSI":
        fig.add_trace(go.Scatter(x=df.index, y=df["RSI"], mode="lines", name="RSI (14)", line=dict(color="#a855f7", width=1.5)), row=3, col=1)
        fig.add_hline(y=70, line_dash="dash", line_color="rgba(239,83,80,0.6)", row=3, col=1)
        fig.add_hline(y=30, line_dash="dash", line_color="rgba(38,166,154,0.6)", row=3, col=1)
    else:
        hist_colors = np.where(df["MACD_Hist"] >= 0, "#26a69a", "#ef5350")
        fig.add_trace(go.Bar(x=df.index, y=df["MACD_Hist"], marker_color=hist_colors, name="MACD Hist"), row=3, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df["MACD"], mode="lines", name="MACD", line=dict(color="#38bdf8", width=1.3)), row=3, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df["MACD_Signal"], mode="lines", name="Signal", line=dict(color="#f59e0b", width=1.3)), row=3, col=1)

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#131722",
        plot_bgcolor="#131722",
        height=680,
        title=f"{symbol} — TradingView-Style Live Market Chart",
        xaxis_rangeslider_visible=False,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=10, r=10, t=55, b=10),
    )
    fig.update_xaxes(showspikes=True, spikemode="across", spikesnap="cursor", gridcolor="#1e293b")
    fig.update_yaxes(showspikes=True, spikemode="across", gridcolor="#1e293b")
    return fig


# ---------- 8. SIDEBAR & LIVE DATA LOAD ----------
st.sidebar.title("🇳🇵 NEPSE Quant Fund")
live_df, live_source, index_info = fetch_live_market()

all_symbols = list(STOCKS.keys())
if not live_df.empty:
    all_symbols = sorted(list(set(all_symbols) | set(live_df["Symbol"].unique().tolist())))

default_idx = all_symbols.index("UPPER") if "UPPER" in all_symbols else 0
symbol_input = st.sidebar.selectbox("Select NEPSE Stock", all_symbols, index=default_idx)
custom_symbol = st.sidebar.text_input("Or type symbol (e.g. NABIL)", "")
selected_symbol = custom_symbol.upper().strip() if custom_symbol.strip() else symbol_input
company_name = STOCKS.get(selected_symbol, selected_symbol)

if not live_df.empty:
    matched_name = live_df.loc[live_df["Symbol"] == selected_symbol, "Name"]
    if not matched_name.empty:
        company_name = str(matched_name.iloc[0])

st.sidebar.markdown("### 🚨 Alert Sensitivity")
pct_threshold = st.sidebar.slider("Unusual Move % Threshold", 1.5, 9.0, 3.0, 0.5)
vol_mult = st.sidebar.slider("Volume Spike Multiplier", 1.5, 5.0, 2.0, 0.5)

st.sidebar.markdown("### 📂 Upload Price History")
uploaded_file = st.sidebar.file_uploader("Upload CSV or Excel (.csv, .xlsx)", type=["csv", "xlsx", "xls"])
use_demo = st.sidebar.checkbox("Use demo history if API/CSV unavailable", value=True)
include_live_bar = st.sidebar.checkbox("Append live price as today's bar", value=True)
portfolio_npr = st.sidebar.number_input("Fund Capital / VaR Base (NPR)", min_value=10000, value=100000, step=10000)

if st.sidebar.button("🔄 Refresh Live Market & Data"):
    st.cache_data.clear()
    st.session_state.pop("notified_unusual", None)
    st.session_state.pop("notified_sell_alerts", None)
    st.rerun()

unusual_df = detect_unusual_movements(live_df, pct_thresh=pct_threshold, vol_mult=vol_mult)

# Load Price History
uploaded_df = pd.DataFrame()
history_source = "None"
if uploaded_file is not None:
    try:
        uploaded_df, _ = parse_uploaded_history(uploaded_file)
        if not uploaded_df.empty:
            df_raw = uploaded_df.copy()
            history_source = f"Uploaded File ({uploaded_file.name})"
        else:
            st.sidebar.error("Uploaded file must contain Date and Close/LTP columns.")
            df_raw = pd.DataFrame()
    except Exception as e:
        st.sidebar.error(f"Upload error: {e}")
        df_raw = pd.DataFrame()
else:
    df_raw, history_source = fetch_nepse_history(selected_symbol)

if df_raw.empty:
    if use_demo:
        df_raw = demo_history(selected_symbol)
        history_source = "Demo Simulated History"
    else:
        st.error("No historical data available. Upload CSV/Excel or enable demo history.")
        st.stop()

live_row = None
if not live_df.empty:
    match_row = live_df[live_df["Symbol"] == selected_symbol]
    if not match_row.empty:
        live_row = match_row.iloc[0]

if include_live_bar and live_row is not None and pd.notna(live_row["LTP"]):
    today_ts = pd.Timestamp(datetime.date.today())
    ltp_val = float(live_row["LTP"])
    if df_raw.index.max() < today_ts:
        new_bar = pd.DataFrame(
            {
                "Open": [float(live_row["Open"]) if pd.notna(live_row["Open"]) else ltp_val],
                "High": [float(live_row["High"]) if pd.notna(live_row["High"]) else ltp_val],
                "Low": [float(live_row["Low"]) if pd.notna(live_row["Low"]) else ltp_val],
                "Close": [ltp_val],
                "Volume": [float(live_row["Volume"]) if pd.notna(live_row["Volume"]) else 0.0],
            },
            index=[today_ts],
        )
        df_raw = pd.concat([df_raw, new_bar])

df = add_indicators(df_raw)
last_price = float(df["Close"].iloc[-1])
prev_price = float(df["Close"].iloc[-2]) if len(df) > 1 else last_price
day_change_pct = ((last_price - prev_price) / prev_price) * 100.0 if prev_price else 0.0

# ---------- 9. TOP HEADER, AUTO-BUY ENGINE & STARTUP NOTIFICATIONS ----------
if "portfolio_holdings" not in st.session_state:
    st.session_state.portfolio_holdings = {}
if "target_buy_orders" not in st.session_state:
    st.session_state.target_buy_orders = []

auto_buys_executed = process_target_buy_orders(live_df)

st.markdown(
    f"""
    <div class="hero-banner">
        <h2 style="margin:0; color:#f8fafc;">🇳🇵 NEPSE Quant Fund Terminal — <span style="color:#34d399;">{selected_symbol}</span></h2>
        <p style="margin:4px 0 0 0; color:#cbd5e1;">
            <b>{company_name}</b> &nbsp;|&nbsp; Trend: <b>{simple_trend(df)}</b> &nbsp;|&nbsp;
            Live Feed: <code>{live_source}</code> &nbsp;|&nbsp; History: <code>{history_source}</code>
        </p>
    </div>
    """,
    unsafe_allow_html=True,
)
if index_info.get("index"):
    idx_chg = index_info.get("pct_change")
    idx_str = f"NEPSE Index: **{index_info['index']:.2f}** ({idx_chg:+.2f}%)" if idx_chg is not None else f"NEPSE Index: **{index_info['index']:.2f}**"
    st.markdown(idx_str)

# Shared calculations for Quant Fund Manager, News, and Portfolio
market_news = get_news("NEPSE stock market Nepal")
stock_news = get_news(f"{selected_symbol} NEPSE share price")
mood_info = compute_market_mood(live_df, index_info, market_news)
var_metrics = compute_var_metrics(df, portfolio_value=float(portfolio_npr))
baseline_boot = run_vol_scaled_block_bootstrap(
    last_price, df["Log_Return"], days=30, simulations=2000, block_size=5, fixed_seed=True
)
stock_news_avg = sum(n["score"] for n in stock_news) / len(stock_news) if stock_news else 0.0
fund_memo = quant_fund_manager_memo(df, mood_info, stock_news_avg, var_metrics, baseline_boot, float(portfolio_npr))
sell_alerts, portfolio_monitor_df = evaluate_portfolio_sell_alerts(
    st.session_state.portfolio_holdings, live_df, mood_info, float(portfolio_npr)
)

for ab in auto_buys_executed:
    st.toast(f"🟢 AUTO-BUY EXECUTED: {ab['Qty']} {ab['Symbol']} @ NPR {ab['Fill_Price']:,.2f}", icon="✅")
    st.success(
        f"🟢 **AUTO-BUY TARGET HIT & EXECUTED:** Bought **{ab['Qty']} shares** of **{ab['Symbol']}** "
        f"at **NPR {ab['Fill_Price']:,.2f}** (Target: {ab['Target_Price']:,.2f} [{ab['Mode']}]) into My Portfolio!"
    )

if sell_alerts:
    sell_syms = ", ".join(a["Symbol"] for a in sell_alerts)
    if "notified_sell_alerts" not in st.session_state:
        st.toast(f"🔴 FUND MANAGER SELL ALERT: {sell_syms}", icon="🔴")
        st.session_state["notified_sell_alerts"] = True
    st.error(f"🔴 **FUND MANAGER SELL ALERT ({len(sell_alerts)} holding(s)):** {sell_syms} — Check **Quant Fund Manager** or **My Portfolio** tab for details.")

if not unusual_df.empty:
    top_preview = ", ".join(
        f"{r['Symbol']} ({r['Change %']:+.2f}%)" if pd.notna(r["Change %"]) else str(r["Symbol"])
        for _, r in unusual_df.head(5).iterrows()
    )
    if "notified_unusual" not in st.session_state:
        st.toast(f"🚨 {len(unusual_df)} Unusual NEPSE Movers: {top_preview}", icon="🚨")
        st.session_state["notified_unusual"] = True

    with st.expander(f"🚨 LIVE UNUSUAL MOVEMENT ALERT: {len(unusual_df)} Stocks Flagged ({top_preview})", expanded=True):
        st.dataframe(unusual_df.head(10), use_container_width=True, hide_index=True)
elif not live_df.empty:
    st.info(f"✅ Live market scanned ({len(live_df)} stocks): No unusual moves above ±{pct_threshold:.1f}% or {vol_mult:.1f}x median volume.")
else:
    st.warning("⚠️ Live NEPSE feed unavailable right now (nepalstock.com may block cloud IPs or market is offline).")

# ---------- 10. TABS ----------
tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8 = st.tabs(
    [
        "📊 Live Market & TradingView",
        "💼 My Portfolio",
        "🚨 Unusual Movement",
        "📂 Price History Analyzer",
        "🎲 Block Bootstrap & Stress",
        "🏛️ Quant Fund Manager & VaR",
        "📰 News & Sentiment",
        "📝 My Notes",
    ]
)

with tab1:
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    display_ltp = float(live_row["LTP"]) if live_row is not None and pd.notna(live_row["LTP"]) else last_price
    display_chg = float(live_row["Change %"]) if live_row is not None and pd.notna(live_row["Change %"]) else day_change_pct
    c1.metric("Live / Last Price", f"{display_ltp:,.2f}", f"{display_chg:+.2f}%")
    c2.metric("Period High", f"{float(df['High'].max()):,.2f}")
    c3.metric("Period Low", f"{float(df['Low'].min()):,.2f}")
    c4.metric("Fund Manager Call", fund_memo["short_call"], f"{fund_memo['composite']}/100")
    c5.metric("Market Mood", mood_info["label"].split()[0], f"{mood_info['score']}/100")
    c6.metric("1D VaR (95%)", f"-{var_metrics['var95_1d_pct']:.2f}%")

    ctrl1, ctrl2, ctrl3 = st.columns([1, 1, 2])
    show_bb = ctrl1.checkbox("Show Bollinger Bands", value=True)
    lower_pane = ctrl2.radio("Lower Chart Pane", ["RSI", "MACD"], horizontal=True)
    lookback_opts = {"1M": 22, "3M": 65, "6M": 130, "1Y": 252, "ALL": len(df)}
    tf = ctrl3.radio("Chart Range", list(lookback_opts.keys()), index=3, horizontal=True)
    chart_df = df.tail(lookback_opts[tf])

    st.plotly_chart(build_tradingview_chart(chart_df, selected_symbol, show_bb=show_bb, lower_pane=lower_pane), use_container_width=True)

    st.subheader("📡 Live NEPSE Market Board")
    if not live_df.empty:
        search_sym = st.text_input("Filter Live Market by Symbol or Name", "")
        view_live = live_df
        if search_sym.strip():
            q = search_sym.strip().upper()
            view_live = live_df[
                live_df["Symbol"].str.contains(q, na=False)
                | live_df["Name"].str.upper().str.contains(q, na=False)
            ]
        st.dataframe(view_live, use_container_width=True, hide_index=True)
    else:
        st.info("Live market table unavailable right now. Click Refresh or check again during NEPSE hours.")

with tab2:
    st.subheader("💼 My Portfolio — Live NEPSE Auto-Valuation & Target Buy/Sell Automation")
    st.caption(
        "Enter your quantities manually (prices update automatically with live NEPSE data), or set Target Buy Orders "
        "(Auto by Fund Manager or Manual) that automatically purchase into your portfolio when live LTP hits your target."
    )

    if sell_alerts:
        st.markdown("#### 🔔 Active Portfolio Sell Notifications")
        for sa in sell_alerts:
            st.error(
                f"🔴 **SELL ALERT — {sa['Symbol']}** ({sa['Qty']} shares @ Live LTP {sa['Live LTP']:,.2f}) | "
                f"{sa['Reason']} | P&L: NPR {sa['Unrealized P&L']:+,.2f}"
            )

    p_col1, p_col2 = st.columns([1, 2])
    with p_col1:
        with st.form("add_holding_form", clear_on_submit=False):
            st.markdown("#### ➕ Add / Update Holding")
            h_sym_select = st.selectbox("Select Symbol", all_symbols, index=all_symbols.index(selected_symbol) if selected_symbol in all_symbols else 0)
            h_sym_custom = st.text_input("Or Type Symbol", "")
            h_qty = st.number_input("Quantity (Shares)", min_value=1, value=100, step=10)
            h_buy = st.number_input("Avg Buy Price (NPR, 0 if unknown)", min_value=0.0, value=0.0, step=10.0)
            h_tmode = st.radio("Sell Target & Stop-Loss Mode", ["Auto (Fund Manager)", "Manual"], horizontal=True)
            h_sell_target = st.number_input("Manual Sell Target (NPR, if Manual)", min_value=0.0, value=0.0, step=10.0)
            h_stop_loss = st.number_input("Manual Stop-Loss (NPR, if Manual)", min_value=0.0, value=0.0, step=10.0)
            if st.form_submit_button("💾 Save Holding"):
                sym_key = h_sym_custom.upper().strip() if h_sym_custom.strip() else h_sym_select
                st.session_state.portfolio_holdings[sym_key] = {
                    "Qty": int(h_qty),
                    "Buy_Price": float(h_buy),
                    "Target_Mode": h_tmode,
                    "Sell_Target": float(h_sell_target),
                    "Stop_Loss": float(h_stop_loss),
                }
                st.success(f"Saved {sym_key}: {int(h_qty)} shares ({h_tmode}).")
                st.rerun()

        with st.form("add_target_buy_form", clear_on_submit=False):
            st.markdown("#### 🎯 Auto-Buy Target Order")
            tb_sym = st.selectbox("Target Stock", all_symbols, index=all_symbols.index(selected_symbol) if selected_symbol in all_symbols else 0, key="tb_sym")
            tb_custom = st.text_input("Or Type Target Symbol", "", key="tb_custom")
            tb_qty = st.number_input("Buy Quantity When Hit", min_value=1, value=50, step=10, key="tb_qty")
            tb_mode = st.radio("Target Price Source", ["Auto (Fund Manager)", "Manual (Set by Myself)"], horizontal=True, key="tb_mode")
            tb_trigger = st.selectbox("Trigger Condition", ["<= Target (Dip Buy)", ">= Target (Breakout)"], key="tb_trig")
            tb_manual_price = st.number_input("Manual Buy Target Price (NPR)", min_value=0.0, value=round(last_price * 0.98, 2), step=5.0, key="tb_man")
            if st.form_submit_button("🎯 Arm Auto-Buy Target"):
                t_sym = tb_custom.upper().strip() if tb_custom.strip() else tb_sym
                if tb_mode == "Auto (Fund Manager)":
                    # Compute from real history if available, else live LTP * 0.985
                    h_df_t, _ = fetch_nepse_history(t_sym)
                    live_match_t = live_df[live_df["Symbol"] == t_sym] if not live_df.empty else pd.DataFrame()
                    spot_t = float(live_match_t["LTP"].iloc[0]) if not live_match_t.empty and pd.notna(live_match_t["LTP"].iloc[0]) else last_price
                    if not h_df_t.empty and len(h_df_t) >= 20:
                        ind_t = add_indicators(h_df_t)
                        vm_t = compute_var_metrics(ind_t, float(portfolio_npr))
                        target_p = compute_auto_entry_target(ind_t, float(ind_t["Close"].iloc[-1]), vm_t)
                    else:
                        target_p = round(spot_t * 0.985, 2)
                else:
                    target_p = float(tb_manual_price)

                if target_p <= 0:
                    st.error("Target price must be greater than 0.")
                else:
                    st.session_state.target_buy_orders.append(
                        {
                            "id": str(uuid.uuid4())[:8],
                            "Symbol": t_sym,
                            "Qty": int(tb_qty),
                            "Mode": tb_mode,
                            "Target_Price": round(target_p, 2),
                            "Trigger": tb_trigger,
                            "Status": "Pending",
                            "Created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                            "Filled_At": "",
                            "Fill_Price": 0.0,
                        }
                    )
                    st.success(f"Armed Auto-Buy for {t_sym}: {int(tb_qty)} shares at NPR {target_p:,.2f} ({tb_mode}).")
                    st.rerun()

        uploaded_port = st.file_uploader("Restore Portfolio Backup (.csv / .xlsx)", type=["csv", "xlsx", "xls"], key="port_upload")
        if uploaded_port is not None:
            try:
                p_in = pd.read_excel(uploaded_port) if uploaded_port.name.lower().endswith((".xlsx", ".xls")) else pd.read_csv(uploaded_port)
                p_in.columns = [str(c).strip() for c in p_in.columns]
                if "Symbol" in p_in.columns and "Qty" in p_in.columns:
                    restored = {}
                    for _, pr in p_in.iterrows():
                        s = str(pr["Symbol"]).upper().strip()
                        q = int(_to_float(pr["Qty"], 0))
                        bp = float(_to_float(pr.get("Buy_Price", pr.get("Avg Buy Price", 0.0)), 0.0))
                        tm = str(pr.get("Target_Mode", "Auto (Fund Manager)"))
                        st_p = float(_to_float(pr.get("Sell_Target", 0.0), 0.0))
                        sl_p = float(_to_float(pr.get("Stop_Loss", 0.0), 0.0))
                        if s and q > 0:
                            restored[s] = {"Qty": q, "Buy_Price": bp, "Target_Mode": tm, "Sell_Target": st_p, "Stop_Loss": sl_p}
                    if restored:
                        st.session_state.portfolio_holdings.update(restored)
                        st.success(f"Loaded {len(restored)} holdings from {uploaded_port.name}.")
                else:
                    st.error("Backup file must have `Symbol` and `Qty` columns.")
            except Exception as e:
                st.error(f"Could not read portfolio file: {e}")

    with p_col2:
        if not st.session_state.portfolio_holdings:
            st.info("Your portfolio is empty. Add a stock and quantity on the left, or arm an Auto-Buy Target Order.")
        else:
            live_lookup = {}
            if not live_df.empty:
                for _, lr in live_df.iterrows():
                    live_lookup[str(lr["Symbol"]).upper().strip()] = lr

            port_rows = []
            for sym_k, info in st.session_state.portfolio_holdings.items():
                qty = info["Qty"]
                buy_p = info["Buy_Price"]
                lr = live_lookup.get(sym_k)
                if lr is not None and pd.notna(lr["LTP"]):
                    ltp = float(lr["LTP"])
                    chg_pct = float(lr["Change %"]) if pd.notna(lr["Change %"]) else 0.0
                    prev_c = float(lr["Prev Close"]) if pd.notna(lr["Prev Close"]) else (
                        ltp / (1.0 + chg_pct / 100.0) if (1.0 + chg_pct / 100.0) != 0 else ltp
                    )
                    price_src = "Live NEPSE"
                else:
                    ltp = buy_p if buy_p > 0 else 0.0
                    chg_pct = 0.0
                    prev_c = ltp
                    price_src = "Cost / Offline"

                mkt_val = qty * ltp
                today_pnl = qty * (ltp - prev_c)
                invested = qty * buy_p if buy_p > 0 else 0.0
                total_pnl = (mkt_val - invested) if buy_p > 0 else 0.0
                total_pnl_pct = ((ltp / buy_p) - 1.0) * 100.0 if buy_p > 0 else 0.0

                port_rows.append(
                    {
                        "Symbol": sym_k,
                        "Qty": qty,
                        "Avg Buy Price": round(buy_p, 2),
                        "Live LTP": round(ltp, 2),
                        "Day Change %": round(chg_pct, 2),
                        "Today P&L (NPR)": round(today_pnl, 2),
                        "Invested (NPR)": round(invested, 2),
                        "Current Value (NPR)": round(mkt_val, 2),
                        "Total P&L (NPR)": round(total_pnl, 2),
                        "Total P&L %": round(total_pnl_pct, 2),
                        "Source": price_src,
                    }
                )

            port_df = pd.DataFrame(port_rows)
            total_val = float(port_df["Current Value (NPR)"].sum())
            total_inv = float(port_df["Invested (NPR)"].sum())
            total_today = float(port_df["Today P&L (NPR)"].sum())
            total_unreal = float(port_df["Total P&L (NPR)"].sum())
            total_unreal_pct = (total_unreal / total_inv * 100.0) if total_inv > 0 else 0.0
            port_df["Weight %"] = np.where(total_val > 0, (port_df["Current Value (NPR)"] / total_val * 100.0).round(1), 0.0)

            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Total Portfolio Value", f"NPR {total_val:,.2f}")
            k2.metric("Today's Live P&L", f"NPR {total_today:+,.2f}")
            k3.metric("Total Invested", f"NPR {total_inv:,.2f}")
            k4.metric("Unrealized P&L", f"NPR {total_unreal:+,.2f}", f"{total_unreal_pct:+.2f}%")

            st.dataframe(port_df, use_container_width=True, hide_index=True)

            rc1, rc2, rc3 = st.columns(3)
            del_sym = rc1.selectbox("Remove Symbol", list(st.session_state.portfolio_holdings.keys()))
            if rc1.button("🗑️ Remove Selected"):
                st.session_state.portfolio_holdings.pop(del_sym, None)
                st.rerun()

            backup_df = pd.DataFrame(
                [
                    {
                        "Symbol": k,
                        "Qty": v["Qty"],
                        "Buy_Price": v["Buy_Price"],
                        "Target_Mode": v.get("Target_Mode", "Auto (Fund Manager)"),
                        "Sell_Target": v.get("Sell_Target", 0.0),
                        "Stop_Loss": v.get("Stop_Loss", 0.0),
                    }
                    for k, v in st.session_state.portfolio_holdings.items()
                ]
            )
            rc2.download_button(
                "⬇️ Export Portfolio CSV",
                data=backup_df.to_csv(index=False).encode("utf-8"),
                file_name="nepse_portfolio.csv",
                mime="text/csv",
            )
            p_xlsx = io.BytesIO()
            port_df.to_excel(p_xlsx, index=False, engine="openpyxl")
            rc3.download_button(
                "⬇️ Export Valuation Excel",
                data=p_xlsx.getvalue(),
                file_name="nepse_portfolio_valuation.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            if total_val > 0:
                vc1, vc2 = st.columns(2)
                with vc1:
                    fig_alloc = go.Figure(go.Pie(labels=port_df["Symbol"], values=port_df["Current Value (NPR)"], hole=0.45))
                    fig_alloc.update_layout(template="plotly_dark", paper_bgcolor="#0f172a", height=320, title="Portfolio Allocation by Live Value")
                    st.plotly_chart(fig_alloc, use_container_width=True)
                with vc2:
                    pnl_colors = np.where(port_df["Total P&L (NPR)"] >= 0, "#10b981", "#ef4444")
                    fig_pnl = go.Figure(go.Bar(x=port_df["Symbol"], y=port_df["Total P&L (NPR)"], marker_color=pnl_colors))
                    fig_pnl.update_layout(template="plotly_dark", paper_bgcolor="#0f172a", plot_bgcolor="#0f172a", height=320, title="Unrealized P&L by Stock (NPR)")
                    st.plotly_chart(fig_pnl, use_container_width=True)

        st.markdown("---")
        st.markdown("#### 🎯 Auto-Buy Target Watchlist Orders")
        if not st.session_state.target_buy_orders:
            st.info("No Target Buy Orders armed yet. Arm one on the left or from the Top 5 Recommendations under Quant Fund Manager.")
        else:
            tb_df = pd.DataFrame(st.session_state.target_buy_orders)
            st.dataframe(tb_df[["Symbol", "Qty", "Mode", "Trigger", "Target_Price", "Status", "Fill_Price", "Filled_At"]], use_container_width=True, hide_index=True)
            if st.button("🧹 Clear Executed / All Target Buy Orders"):
                st.session_state.target_buy_orders = []
                st.rerun()

with tab3:
    st.subheader("🚨 Unusual Movement Screener & Notification Center")
    st.write(
        f"Automatically screens live NEPSE data on startup. Triggers: **|Change| ≥ {pct_threshold:.1f}%**, "
        f"**Near Circuit (≥9%)**, or **Volume ≥ {vol_mult:.1f}x market median**."
    )
    if unusual_df.empty:
        st.success("No stocks currently meet the unusual movement thresholds.")
    else:
        m1, m2, m3 = st.columns(3)
        m1.metric("Flagged Stocks", len(unusual_df))
        gainers = int((unusual_df["Change %"] > 0).sum()) if "Change %" in unusual_df.columns else 0
        losers = int((unusual_df["Change %"] < 0).sum()) if "Change %" in unusual_df.columns else 0
        m2.metric("🟢 Unusual Gainers", gainers)
        m3.metric("🔴 Unusual Losers", losers)
        st.dataframe(unusual_df, use_container_width=True, hide_index=True)
        for _, r in unusual_df.head(15).iterrows():
            if pd.notna(r["Change %"]) and r["Change %"] >= 0:
                st.success(f"🟢 **{r['Symbol']}** (LTP: {r['LTP']:,.2f}) — {r['Trigger Reason']}")
            else:
                st.error(f"🔴 **{r['Symbol']}** (LTP: {r['LTP']:,.2f}) — {r['Trigger Reason']}")

with tab4:
    st.subheader("📂 Price History Analyzer (Uploaded CSV / Excel & Active Dataset)")
    if uploaded_file is not None and not uploaded_df.empty:
        st.success(f"Analyzing uploaded file: **{uploaded_file.name}** ({len(df)} trading days)")
    else:
        st.info(
            "Upload a NEPSE historical CSV/Excel file in the left sidebar (`Date, Open, High, Low, Close, Volume`) "
            "to analyze your own dataset, or inspect the currently loaded history below."
        )

    total_ret = ((df["Close"].iloc[-1] / df["Close"].iloc[0]) - 1.0) * 100.0 if len(df) > 1 else 0.0
    green_days = int((df["Daily_Return"] > 0).sum())
    red_days = int((df["Daily_Return"] < 0).sum())
    win_rate = (green_days / (green_days + red_days) * 100.0) if (green_days + red_days) > 0 else 0.0
    best_day = float(df["Daily_Return"].max() * 100.0) if df["Daily_Return"].notna().any() else 0.0
    worst_day = float(df["Daily_Return"].min() * 100.0) if df["Daily_Return"].notna().any() else 0.0

    a1, a2, a3, a4, a5 = st.columns(5)
    a1.metric("Trading Days", len(df))
    a2.metric("Total Return", f"{total_ret:+.2f}%")
    a3.metric("Win Rate (Up Days)", f"{win_rate:.1f}%")
    a4.metric("Best / Worst Day", f"{best_day:+.2f}%", f"{worst_day:+.2f}%")
    a5.metric("Max Drawdown", f"{var_metrics['max_dd_pct']:.2f}%")

    recent20 = df.tail(20)
    res20 = float(recent20["High"].max())
    sup20 = float(recent20["Low"].min())
    pivot = (float(df["High"].iloc[-1]) + float(df["Low"].iloc[-1]) + float(df["Close"].iloc[-1])) / 3.0
    st.markdown(
        f"**Key Levels:** 20D Support: `{sup20:,.2f}` | Classic Pivot: `{pivot:,.2f}` | 20D Resistance: `{res20:,.2f}` | "
        f"Date Range: `{df.index.min().date()}` → `{df.index.max().date()}`"
    )

    col_d1, col_d2 = st.columns(2)
    with col_d1:
        rets_pct = df["Daily_Return"].dropna() * 100.0
        fig_dist = go.Figure()
        fig_dist.add_trace(go.Histogram(x=rets_pct[rets_pct >= 0], name="Up Days", marker_color="#10b981", opacity=0.8))
        fig_dist.add_trace(go.Histogram(x=rets_pct[rets_pct < 0], name="Down Days", marker_color="#ef4444", opacity=0.8))
        fig_dist.update_layout(template="plotly_dark", barmode="overlay", height=360, title="Daily Return Distribution (%)", xaxis_title="Return %", yaxis_title="Days")
        st.plotly_chart(fig_dist, use_container_width=True)

    with col_d2:
        fig_dd = go.Figure()
        fig_dd.add_trace(
            go.Scatter(x=df.index, y=df["Drawdown_Pct"], mode="lines", fill="tozeroy", line=dict(color="#ef4444"), fillcolor="rgba(239,68,68,0.25)", name="Drawdown %")
        )
        fig_dd.update_layout(template="plotly_dark", height=360, title="Historical Drawdown Curve (%)", yaxis_title="Drawdown %")
        st.plotly_chart(fig_dd, use_container_width=True)

    st.dataframe(df.tail(30).sort_index(ascending=False), use_container_width=True)
    st.download_button(
        "⬇️ Download Analyzed History with Indicators (CSV)",
        data=df.to_csv().encode("utf-8"),
        file_name=f"{selected_symbol}_analyzed_history.csv",
        mime="text/csv",
    )

with tab5:
    st.subheader("🎲 Volatility-Scaled Block Bootstrap (Zero Drift) & Stress Scenarios")
    st.caption(
        "Replaces Gaussian Monte Carlo with Volatility-Scaled Moving Block Bootstrap (strict zero drift), "
        "preserving volatility clustering, fat tails, and multi-day autocorrelation."
    )

    bc1, bc2, bc3, bc4 = st.columns(4)
    simulations = bc1.slider("Bootstrap Paths", 1000, 10000, 5000, step=1000)
    days = bc2.slider("Forecast Horizon (Days)", 7, 90, 30)
    block_size = bc3.slider("Block Length (Days)", 2, 10, 5)
    fixed_seed = bc4.checkbox("Reproducible Seed", value=False)

    sc_col1, sc_col2 = st.columns([2, 1])
    scenario_name = sc_col1.selectbox("Select Active Scenario to Plot", list(STRESS_SCENARIOS.keys()))
    manual_target_price = sc_col2.number_input(
        "🎯 Enter Your Manual Target Price (NPR)",
        min_value=0.01,
        value=round(last_price * 1.05, 2),
        step=5.0,
    )
    sc_cfg = STRESS_SCENARIOS[scenario_name]
    st.info(f"**Active Model:** {sc_cfg['description']}")

    paths = run_vol_scaled_block_bootstrap(
        last_price,
        df["Log_Return"],
        days=days,
        simulations=simulations,
        block_size=block_size,
        vol_mult=sc_cfg["vol_mult"],
        day1_shock_pct=sc_cfg["day1_shock_pct"],
        tail_filter=sc_cfg["tail_filter"],
        fixed_seed=fixed_seed,
    )
    final_prices = paths[:, -1]
    prob_up = float((final_prices > last_price).mean() * 100.0)
    prob_down = 100.0 - prob_up

    # Manual Target Price Achievement Probabilities
    is_upside_target = manual_target_price >= last_price
    if is_upside_target:
        prob_hit_any = float((paths[:, 1:].max(axis=1) >= manual_target_price).mean() * 100.0)
        prob_end_hit = float((final_prices >= manual_target_price).mean() * 100.0)
        dir_label = f"≥ NPR {manual_target_price:,.2f} (Upside)"
    else:
        prob_hit_any = float((paths[:, 1:].min(axis=1) <= manual_target_price).mean() * 100.0)
        prob_end_hit = float((final_prices <= manual_target_price).mean() * 100.0)
        dir_label = f"≤ NPR {manual_target_price:,.2f} (Downside)"
    prob_not_hit_any = 100.0 - prob_hit_any
    prob_not_end_hit = 100.0 - prob_end_hit

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Current Price", f"{last_price:,.2f}")
    m2.metric("🟢 Probability Up", f"{prob_up:.1f}%")
    m3.metric("🔴 Probability Down", f"{prob_down:.1f}%")
    m4.metric(f"Median (Day {days})", f"{np.median(final_prices):,.2f}")
    m5.metric("95th %ile (Upside)", f"{np.percentile(final_prices, 95):,.2f}")
    m6.metric("5th %ile (Stress Tail)", f"{np.percentile(final_prices, 5):,.2f}")

    st.markdown(f"#### 🎯 Manual Target Probability Analysis (`{dir_label}` within {days} Days)")
    tp1, tp2, tp3, tp4 = st.columns(4)
    tp1.metric("🟢 Achieve Target (Anytime)", f"{prob_hit_any:.1f}%")
    tp2.metric("🔴 NOT Achieve (Anytime)", f"{prob_not_hit_any:.1f}%")
    tp3.metric(f"🟢 Finish at Target (Day {days})", f"{prob_end_hit:.1f}%")
    tp4.metric(f"🔴 NOT Finish at Target (Day {days})", f"{prob_not_end_hit:.1f}%")

    # Harmonious Emerald / Crimson / Gold / Violet / Cyan fan chart
    fig_boot = go.Figure()
    x_days = list(range(days + 1))

    # Shaded confidence bands (5th-95th)
    p95_curve = np.percentile(paths, 95, axis=0)
    p75_curve = np.percentile(paths, 75, axis=0)
    p50_curve = np.median(paths, axis=0)
    p25_curve = np.percentile(paths, 25, axis=0)
    p05_curve = np.percentile(paths, 5, axis=0)
    p01_curve = np.percentile(paths, 1, axis=0)

    sample_rng = np.random.default_rng(7)
    sample_idx = sample_rng.choice(paths.shape[0], size=min(100, paths.shape[0]), replace=False)
    shown_up = shown_down = False
    for idx in sample_idx:
        is_up = paths[idx, -1] >= last_price
        color = "rgba(16, 185, 129, 0.22)" if is_up else "rgba(239, 68, 68, 0.22)"
        name = "Bullish Path (Emerald)" if is_up else "Bearish Path (Crimson)"
        show_leg = (is_up and not shown_up) or ((not is_up) and not shown_down)
        if is_up:
            shown_up = True
        else:
            shown_down = True
        fig_boot.add_trace(go.Scatter(x=x_days, y=paths[idx], mode="lines", line=dict(width=0.9, color=color), name=name, showlegend=show_leg))

    fig_boot.add_trace(go.Scatter(x=x_days, y=p95_curve, mode="lines", name="95th %ile (Upside)", line=dict(color="#10b981", width=2.5, dash="dash")))
    fig_boot.add_trace(go.Scatter(x=x_days, y=p75_curve, mode="lines", name="75th %ile", line=dict(color="#34d399", width=1.4, dash="dot")))
    fig_boot.add_trace(go.Scatter(x=x_days, y=p50_curve, mode="lines", name="Median Path (Zero Drift)", line=dict(color="#f59e0b", width=3.5)))
    fig_boot.add_trace(go.Scatter(x=x_days, y=p25_curve, mode="lines", name="25th %ile", line=dict(color="#f87171", width=1.4, dash="dot")))
    fig_boot.add_trace(go.Scatter(x=x_days, y=p05_curve, mode="lines", name="5th %ile (Downside)", line=dict(color="#ef4444", width=2.5, dash="dash")))
    fig_boot.add_trace(go.Scatter(x=x_days, y=p01_curve, mode="lines", name="1st %ile (Extreme Tail)", line=dict(color="#a855f7", width=2.0, dash="dashdot")))
    fig_boot.add_hline(y=last_price, line_dash="dot", line_color="#38bdf8", annotation_text="Spot Price")
    fig_boot.add_hline(y=manual_target_price, line_dash="dash", line_color="#fde047", annotation_text=f"Manual Target: {manual_target_price:,.2f}")

    fig_boot.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0f172a",
        plot_bgcolor="#0f172a",
        height=540,
        title=f"{simulations:,} Paths — {scenario_name} ({days}D, Block={block_size}D)",
        xaxis_title="Forecast Trading Day",
        yaxis_title="Projected Price (NPR)",
    )
    st.plotly_chart(fig_boot, use_container_width=True)

    fig_term = go.Figure()
    fig_term.add_trace(go.Histogram(x=final_prices[final_prices >= last_price], name=f"Up ({prob_up:.1f}%)", marker_color="#10b981", opacity=0.82))
    fig_term.add_trace(go.Histogram(x=final_prices[final_prices < last_price], name=f"Down ({prob_down:.1f}%)", marker_color="#ef4444", opacity=0.82))
    fig_term.add_vline(x=last_price, line_dash="dot", line_color="#38bdf8")
    fig_term.add_vline(x=manual_target_price, line_dash="dash", line_color="#fde047", annotation_text="Manual Target")
    fig_term.update_layout(
        template="plotly_dark", paper_bgcolor="#0f172a", plot_bgcolor="#0f172a",
        barmode="overlay", height=300,
        title=f"Day {days} Terminal Price Distribution — {scenario_name}",
        xaxis_title="Projected Price (NPR)", yaxis_title="Frequency",
    )
    st.plotly_chart(fig_term, use_container_width=True)

    st.markdown("### ⚡ Stress Scenario Matrix Comparison")
    stress_df = summarize_bootstrap_scenarios(last_price, df["Log_Return"], days, min(simulations, 5000), block_size, fixed_seed)
    st.dataframe(stress_df, use_container_width=True, hide_index=True)

with tab6:
    st.subheader("🏛️ Quant Fund Manager Research Desk & Value at Risk (VaR)")

    # Executive Fund Manager Recommendation Card
    verdict_header = (
        f"### Fund Manager Call for `{selected_symbol}`: **{fund_memo['action']}**\n"
        f"**Composite Quant Score:** `{fund_memo['composite']} / 100` | **Conviction:** `{fund_memo['conviction']}` | "
        f"**Alpha Score:** `{fund_memo['alpha_score']}/100` | **Risk Quality:** `{fund_memo['risk_score']}/100` | "
        f"**Market Mood:** `{mood_info['score']}/100`"
    )
    if fund_memo["badge"] == "success":
        st.success(verdict_header)
    elif fund_memo["badge"] == "warning":
        st.warning(verdict_header)
    else:
        st.error(verdict_header)

    st.markdown("### 📋 Fund Manager Execution Plan & Position Sizing")
    fm1, fm2, fm3, fm4, fm5 = st.columns(5)
    fm1.metric("Action Mandate", fund_memo["short_call"])
    fm2.metric("Target Allocation", f"{fund_memo['target_alloc_pct']:.1f}%", f"NPR {fund_memo['alloc_npr']:,.0f}")
    fm3.metric("Suggested Size", f"{fund_memo['est_shares']:,} shares", f"@ {last_price:,.2f}")
    fm4.metric("Risk Stop-Loss", f"{fund_memo['stop_loss']:,.2f}", f"{((fund_memo['stop_loss']/last_price)-1)*100:+.1f}%")
    fm5.metric("Upside Target / R:R", f"{fund_memo['target_price']:,.2f}", f"R:R {fund_memo['rr_ratio']:.2f}x")

    st.markdown("### 🌡️ NEPSE Macro Market Mood")
    mm1, mm2, mm3, mm4, mm5 = st.columns(5)
    mm1.metric("Market Regime", mood_info["label"])
    mm2.metric("Mood Index", f"{mood_info['score']} / 100")
    mm3.metric("Advancers / Decliners", f"{mood_info['advancers']} / {mood_info['decliners']}")
    mm4.metric("A/D Breadth Ratio", f"{mood_info['ad_ratio']:.2f}")
    mm5.metric("Market News Bias", f"{mood_info['news_avg']:+.2f}")

    st.markdown(f"### 🛡️ Value at Risk (VaR) & Tail Metrics (Capital Base: NPR {portfolio_npr:,.0f})")
    v1, v2, v3, v4, v5, v6 = st.columns(6)
    v1.metric("1D Hist. VaR (95%)", f"-{var_metrics['var95_1d_pct']:.2f}%", f"-NPR {var_metrics['var95_1d_npr']:,.0f}", delta_color="off")
    v2.metric("1D Hist. VaR (99%)", f"-{var_metrics['var99_1d_pct']:.2f}%", f"-NPR {var_metrics['var99_1d_npr']:,.0f}", delta_color="off")
    v3.metric("1D Param. VaR (95%)", f"-{var_metrics['param_var95_1d_pct']:.2f}%")
    v4.metric("30D VaR (95%)", f"-{var_metrics['var95_30d_pct']:.2f}%", f"-NPR {var_metrics['var95_30d_npr']:,.0f}", delta_color="off")
    v5.metric("CVaR (95% Tail)", f"-{var_metrics['cvar95_1d_pct']:.2f}%")
    v6.metric("Sharpe / Sortino", f"{var_metrics['sharpe']:.2f} / {var_metrics['sortino']:.2f}", f"MaxDD {var_metrics['max_dd_pct']:.1f}%", delta_color="off")

    st.markdown(
        f"**Zero-Drift Bootstrap 30D Range (5th–95th %ile):** `{fund_memo['boot_p5_loss']:+.1f}%` downside tail vs `{fund_memo['boot_p95_gain']:+.1f}%` upside tail."
    )

    st.markdown("### 🧠 Fund Manager Research Rationale")
    for line in fund_memo["rationale"]:
        st.write(line)

    # --- Fund Manager Portfolio Sell Notifications ---
    st.markdown("---")
    st.markdown("### 🔔 Fund Manager Sell Notifications & Portfolio Target Monitor")
    if not st.session_state.portfolio_holdings:
        st.info("Add stocks in **My Portfolio** to receive live Fund Manager Sell Alerts and Auto/Manual Target monitoring here.")
    else:
        if sell_alerts:
            for sa in sell_alerts:
                st.error(
                    f"🔴 **SELL NOTIFICATION — {sa['Symbol']}** ({sa['Qty']} shares @ Live LTP {sa['Live LTP']:,.2f}) | "
                    f"{sa['Reason']} | Unrealized P&L: NPR {sa['Unrealized P&L']:+,.2f}"
                )
        else:
            st.success("🟢 No active Fund Manager Sell Alerts across your current portfolio holdings.")
        if not portfolio_monitor_df.empty:
            st.dataframe(portfolio_monitor_df, use_container_width=True, hide_index=True)

    # --- Top 5 Fund Manager Buy Recommendations ---
    st.markdown("---")
    st.markdown("### 🏆 Top 5 Stock Buy Recommendations (Fund Manager Full-Market Scan)")
    st.caption(
        "Analyzes NEPSE core watchlist & top liquid stocks across Trend, Momentum, VaR, Sharpe, Block Bootstrap tail risk, "
        "and live Market Mood. Auto Buy Target is set by the Fund Manager if you arm it without a manual override."
    )
    cand_list = list(STOCKS.keys())
    if not live_df.empty and "Turnover" in live_df.columns:
        top_liquid = live_df.sort_values("Turnover", ascending=False)["Symbol"].head(15).tolist()
        cand_list = list(dict.fromkeys(cand_list + top_liquid))

    if st.button("🔍 Refresh Top 5 Buy Scan Now"):
        scan_top_buy_recommendations.clear()

    with st.spinner("Scanning NEPSE stocks for Top 5 Buy opportunities..."):
        ranked_df = scan_top_buy_recommendations(
            live_df,
            mood_info["score"],
            mood_info["advancers"],
            mood_info["decliners"],
            float(portfolio_npr),
            tuple(cand_list),
        )

    if ranked_df.empty:
        st.warning("Unable to rank stocks right now (live NEPSE feed and historical endpoints unavailable).")
    else:
        top5_df = ranked_df.head(5)
        st.dataframe(top5_df, use_container_width=True, hide_index=True)

        arm_c1, arm_c2, arm_c3 = st.columns([1, 1, 1])
        pick_top = arm_c1.selectbox("Select Recommended Stock to Auto-Buy Watch", top5_df["Symbol"].tolist())
        pick_qty = arm_c2.number_input("Watch Qty", min_value=1, value=50, step=10, key="top5_qty")
        if arm_c3.button("🎯 Arm Auto-Buy (Fund Manager Target)"):
            row_sel = top5_df[top5_df["Symbol"] == pick_top].iloc[0]
            st.session_state.target_buy_orders.append(
                {
                    "id": str(uuid.uuid4())[:8],
                    "Symbol": pick_top,
                    "Qty": int(pick_qty),
                    "Mode": "Auto (Fund Manager)",
                    "Target_Price": float(row_sel["Auto Buy Target"]),
                    "Trigger": "<= Target (Dip Buy)",
                    "Status": "Pending",
                    "Created": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "Filled_At": "",
                    "Fill_Price": 0.0,
                }
            )
            st.success(
                f"Armed Auto-Buy for {pick_top}: {int(pick_qty)} shares when Live LTP ≤ NPR {float(row_sel['Auto Buy Target']):,.2f}."
            )
            st.rerun()

    st.caption(
        "Quantitative fund management model for educational & research purposes only — not regulated investment advice."
    )

with tab7:
    st.subheader("📰 News & Sentiment (Favourable = Green | Non Favourable = Red)")
    n_col1, n_col2 = st.columns([1, 1])
    scope = n_col1.radio("News Scope", ["Selected Stock Only", "All NEPSE Market"], horizontal=True)
    sent_filter = n_col2.radio("Filter Category", ["All", "Favourable (Green)", "Non Favourable (Red)", "Neutral"], horizontal=True)

    news_list = stock_news if scope == "Selected Stock Only" else market_news
    if not news_list:
        st.warning("No news found right now. Try again later.")
    else:
        fav_count = sum(1 for n in news_list if n["label"] == "Favourable")
        nonfav_count = sum(1 for n in news_list if n["label"] == "Non Favourable")
        neu_count = len(news_list) - fav_count - nonfav_count

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Total News", len(news_list))
        s2.metric("🟢 Favourable", fav_count)
        s3.metric("🔴 Non Favourable", nonfav_count)
        s4.metric("🟡 Neutral", neu_count)

        filtered = news_list
        if sent_filter == "Favourable (Green)":
            filtered = [n for n in news_list if n["label"] == "Favourable"]
        elif sent_filter == "Non Favourable (Red)":
            filtered = [n for n in news_list if n["label"] == "Non Favourable"]
        elif sent_filter == "Neutral":
            filtered = [n for n in news_list if n["label"] == "Neutral"]

        for n in filtered:
            if n["label"] == "Favourable":
                st.success(f"🟢 **FAVOURABLE** (Score: {n['score']:+.2f}) — [{n['title']}]({n['link']})\n\n_{n['date']}_")
            elif n["label"] == "Non Favourable":
                st.error(f"🔴 **NON FAVOURABLE** (Score: {n['score']:+.2f}) — [{n['title']}]({n['link']})\n\n_{n['date']}_")
            else:
                st.info(f"🟡 **NEUTRAL** (Score: {n['score']:.2f}) — [{n['title']}]({n['link']})\n\n_{n['date']}_")

with tab8:
    st.subheader("📝 My Notes & Trade Journal")
    categories = ["Trade Journal", "Research Notes", "Watchlist Notes", "Reminders"]
    if "notes" not in st.session_state:
        st.session_state.notes = {cat: [] for cat in categories}
        st.session_state.notes["Trade Journal"].append(
            {
                "id": str(uuid.uuid4())[:8],
                "title": "Welcome",
                "stock": selected_symbol,
                "date": str(datetime.date.today()),
                "text": "Log your Purchase/Hold/Sale rationale here and download CSV/Excel regularly as backup.",
            }
        )

    colA, colB = st.columns([1, 2])
    with colA:
        with st.form("add_note", clear_on_submit=True):
            cat = st.selectbox("Note Type", categories)
            title = st.text_input("Title")
            stock_note = st.text_input("Stock Symbol", value=selected_symbol)
            note_date = st.date_input("Date", datetime.date.today())
            note_text = st.text_area("Your Note")
            if st.form_submit_button("💾 Save Note"):
                if title.strip() and note_text.strip():
                    st.session_state.notes[cat].append(
                        {
                            "id": str(uuid.uuid4())[:8],
                            "title": title.strip(),
                            "stock": stock_note.upper().strip(),
                            "date": str(note_date),
                            "text": note_text.strip(),
                        }
                    )
                    st.success("Note saved for this session!")
                else:
                    st.error("Title and note are required.")

    with colB:
        for cat in categories:
            with st.expander(f"{cat} ({len(st.session_state.notes[cat])})", expanded=True):
                if not st.session_state.notes[cat]:
                    st.write("No notes yet.")
                for note in reversed(st.session_state.notes[cat]):
                    with st.container(border=True):
                        st.markdown(f"**{note['title']}** | `{note['stock']}` | {note['date']}")
                        st.write(note["text"])
                        if st.button("Delete", key=f"del_{note['id']}"):
                            st.session_state.notes[cat] = [
                                n for n in st.session_state.notes[cat] if n["id"] != note["id"]
                            ]
                            st.rerun()

    flat = [{"Category": cat, **note} for cat, lst in st.session_state.notes.items() for note in lst]
    if flat:
        notes_df = pd.DataFrame(flat)
        b1, b2 = st.columns(2)
        b1.download_button(
            "⬇️ Download Notes as CSV",
            data=notes_df.to_csv(index=False).encode("utf-8"),
            file_name="nepse_my_notes.csv",
            mime="text/csv",
        )
        xlsx_buf = io.BytesIO()
        notes_df.to_excel(xlsx_buf, index=False, engine="openpyxl")
        b2.download_button(
            "⬇️ Download Notes as Excel (.xlsx)",
            data=xlsx_buf.getvalue(),
            file_name="nepse_my_notes.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

st.caption(
    "Disclaimer: For education and research only. Live data via NepseUnofficialApi / Merolagani may be delayed or unavailable "
    "outside trading hours. Quant Fund Manager calls, VaR, and Block Bootstrap stress simulations are statistical tools, not financial advice."
)
