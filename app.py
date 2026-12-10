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
    page_title="NEPSE Stock Informer & Quant Research",
    page_icon="🇳🇵",
    layout="wide",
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
        st.subheader("🔒 NEPSE Trader Portal Login")
        st.text_input("Username", key="username")
        st.text_input("Password", type="password", key="password")
        st.button("Login", on_click=password_entered)
        return False
    elif not st.session_state["password_correct"]:
        st.subheader("🔒 NEPSE Trader Portal Login")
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


def _get_nepse_client():
    from nepse import Nepse

    client = Nepse()
    client.setTLSVerification(False)
    return client


def _call_nepse(method_name, *args):
    client = _get_nepse_client()
    fn = getattr(client, method_name)
    return fn(*args)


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

    # 1) Try NepseUnofficialApi (official nepalstock.com endpoints)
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

    # 2) Fallback: Merolagani LatestMarket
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
    """Standardize any OHLCV history DataFrame to DatetimeIndex + Open, High, Low, Close, Volume."""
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
    """Try NepseUnofficialApi historical endpoint, then Merolagani fallback."""
    # 1) NepseUnofficialApi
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

    # 2) Merolagani CompanyDetail fallback (note: Merolagani often renders history via JS)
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
    if name.endswith((".xlsx", ".xls")):
        raw = pd.read_excel(uploaded_file)
    else:
        raw = pd.read_csv(uploaded_file)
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


# ---------- 4. INDICATORS, VAR, QUANT & MARKET MOOD ----------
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

    df["Daily_Return"] = close.pct_change()
    df["Log_Return"] = np.log(close / close.shift(1))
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
            "max_dd_pct": 0.0,
        }

    # Losses expressed as positive magnitudes for intuitive VaR reporting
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
    rf = 0.05  # 5% annual reference rate
    sharpe = (ann_ret - rf) / ann_vol if ann_vol > 0 else 0.0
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


# ---------- 5. NEWS & SENTIMENT ----------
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

    news_avg = 0.0
    if market_news:
        news_avg = sum(n["score"] for n in market_news) / len(market_news)
    news_score = max(0.0, min(100.0, 50.0 + news_avg * 50.0))

    mood_score = 0.50 * breadth_score + 0.25 * idx_score + 0.25 * news_score
    if mood_score >= 68:
        mood_label = "Bullish / Risk-On 🟢"
    elif mood_score >= 55:
        mood_label = "Moderately Bullish 🟢"
    elif mood_score >= 45:
        mood_label = "Neutral / Balanced 🟡"
    elif mood_score >= 32:
        mood_label = "Cautious / Weak 🔴"
    else:
        mood_label = "Bearish / Fear 🔴"

    return {
        "score": round(mood_score, 1),
        "label": mood_label,
        "advancers": adv,
        "decliners": dec,
        "unchanged": unch,
        "ad_ratio": round(adv / dec, 2) if dec > 0 else float(adv),
        "news_avg": round(news_avg, 2),
    }


def quant_research_decision(df, mood_info, stock_news_score, var_metrics):
    signals = []
    tech_score = 50.0
    last = df.iloc[-1]
    close = float(last["Close"])
    rsi = float(last["RSI"]) if pd.notna(last["RSI"]) else 50.0

    if float(last["EMA20"]) > float(last["EMA50"]):
        tech_score += 14
        signals.append("✅ EMA20 above EMA50 — Medium-term uptrend")
    else:
        tech_score -= 14
        signals.append("❌ EMA20 below EMA50 — Medium-term downtrend")

    if close > float(last["EMA20"]):
        tech_score += 6
        signals.append("✅ Price trading above EMA20 support")
    else:
        tech_score -= 6
        signals.append("❌ Price below EMA20 resistance")

    if float(last["MACD"]) > float(last["MACD_Signal"]):
        tech_score += 10
        signals.append("✅ MACD above Signal line — Bullish momentum")
    else:
        tech_score -= 10
        signals.append("❌ MACD below Signal line — Bearish momentum")

    if 40 <= rsi <= 65:
        tech_score += 6
        signals.append(f"✅ RSI {rsi:.1f} — Healthy accumulation zone")
    elif rsi > 70:
        tech_score -= 10
        signals.append(f"⚠️ RSI {rsi:.1f} — Overbought, pullback risk")
    elif rsi < 30:
        tech_score += 4
        signals.append(f"⚠️ RSI {rsi:.1f} — Oversold, bounce candidate (higher risk)")

    mom30 = 0.0
    if len(df) >= 30:
        mom30 = (float(df["Close"].iloc[-1]) / float(df["Close"].iloc[-30]) - 1.0) * 100.0
        if mom30 > 5:
            tech_score += 8
            signals.append(f"✅ 30-day momentum +{mom30:.1f}%")
        elif mom30 < -5:
            tech_score -= 8
            signals.append(f"❌ 30-day momentum {mom30:.1f}%")

    if pd.notna(last["BB_Upper"]) and close > float(last["BB_Upper"]):
        tech_score -= 4
        signals.append("⚠️ Above Upper Bollinger Band — Short-term stretched")
    elif pd.notna(last["BB_Lower"]) and close < float(last["BB_Lower"]):
        tech_score += 4
        signals.append("💡 Below Lower Bollinger Band — Mean-reversion zone")

    var95 = var_metrics["var95_1d_pct"]
    if var95 > 4.0:
        tech_score -= 8
        signals.append(f"⚠️ High 1-Day 95% VaR ({var95:.2f}%) — Elevated downside tail risk")
    elif 0 < var95 <= 2.5:
        tech_score += 4
        signals.append(f"✅ Controlled 1-Day 95% VaR ({var95:.2f}%)")

    tech_score = max(0.0, min(100.0, tech_score))
    mood_score = mood_info["score"]
    news_component = max(0.0, min(100.0, 50.0 + stock_news_score * 50.0))

    # Weighted blend: 60% Technicals & Risk, 25% Overall NEPSE Market Mood, 15% Stock News Sentiment
    final_score = round(0.60 * tech_score + 0.25 * mood_score + 0.15 * news_component, 1)

    if final_score >= 72:
        decision = "PURCHASE / BUY"
        badge = "success"
    elif final_score >= 58:
        decision = "ACCUMULATE / BUY"
        badge = "success"
    elif final_score >= 44:
        decision = "HOLD / WATCH"
        badge = "warning"
    elif final_score >= 32:
        decision = "REDUCE / SELL"
        badge = "error"
    else:
        decision = "SELL / AVOID"
        badge = "error"

    return {
        "final_score": final_score,
        "tech_score": round(tech_score, 1),
        "decision": decision,
        "badge": badge,
        "signals": signals,
        "rsi": rsi,
        "mom30": mom30,
    }


def run_monte_carlo(last_price, log_returns, days=30, simulations=5000, sentiment_adj=0.0, fixed_seed=False):
    rets = log_returns.dropna()
    if len(rets) < 2:
        mu, sigma = 0.0, 0.02
    else:
        mu = float(rets.mean()) + sentiment_adj * 0.0015
        sigma = float(rets.std())
        if sigma == 0 or np.isnan(sigma):
            sigma = 0.02

    rng = np.random.default_rng(42 if fixed_seed else None)
    drift = mu - 0.5 * (sigma ** 2)
    daily = rng.normal(drift, sigma, size=(simulations, days))
    paths = last_price * np.exp(np.cumsum(daily, axis=1))
    paths = np.hstack([np.full((simulations, 1), last_price), paths])
    return paths


# ---------- 6. TRADINGVIEW-STYLE CHART BUILDER ----------
def build_tradingview_chart(df, symbol, show_bb=True, lower_pane="RSI"):
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.62, 0.18, 0.20],
    )

    # Candles (TradingView colors)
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
    fig.add_trace(
        go.Scatter(x=df.index, y=df["EMA20"], mode="lines", name="EMA 20", line=dict(color="#f59e0b", width=1.5)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["EMA50"], mode="lines", name="EMA 50", line=dict(color="#3b82f6", width=1.5)),
        row=1,
        col=1,
    )
    if show_bb and "BB_Upper" in df.columns:
        fig.add_trace(
            go.Scatter(
                x=df.index, y=df["BB_Upper"], mode="lines", name="BB Upper",
                line=dict(color="rgba(148,163,184,0.5)", width=1, dash="dot"),
            ),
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

    # Volume
    vol_colors = np.where(df["Close"] >= df["Open"], "rgba(38,166,154,0.7)", "rgba(239,83,80,0.7)")
    fig.add_trace(
        go.Bar(x=df.index, y=df["Volume"], marker_color=vol_colors, name="Volume", showlegend=False),
        row=2,
        col=1,
    )

    # Bottom Oscillator (RSI or MACD)
    if lower_pane == "RSI":
        fig.add_trace(
            go.Scatter(x=df.index, y=df["RSI"], mode="lines", name="RSI (14)", line=dict(color="#a855f7", width=1.5)),
            row=3,
            col=1,
        )
        fig.add_hline(y=70, line_dash="dash", line_color="rgba(239,83,80,0.6)", row=3, col=1)
        fig.add_hline(y=30, line_dash="dash", line_color="rgba(38,166,154,0.6)", row=3, col=1)
    else:
        hist_colors = np.where(df["MACD_Hist"] >= 0, "#26a69a", "#ef5350")
        fig.add_trace(go.Bar(x=df.index, y=df["MACD_Hist"], marker_color=hist_colors, name="MACD Hist"), row=3, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df["MACD"], mode="lines", name="MACD", line=dict(color="#3b82f6", width=1.3)), row=3, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df["MACD_Signal"], mode="lines", name="Signal", line=dict(color="#f59e0b", width=1.3)), row=3, col=1)

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#131722",
        plot_bgcolor="#131722",
        height=680,
        title=f"{symbol} — TradingView-Style Interactive Chart",
        xaxis_rangeslider_visible=False,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=10, r=10, t=55, b=10),
    )
    fig.update_xaxes(showspikes=True, spikemode="across", spikesnap="cursor", gridcolor="#1e293b")
    fig.update_yaxes(showspikes=True, spikemode="across", gridcolor="#1e293b")
    return fig


# ---------- 7. SIDEBAR & DATA LOADING ----------
st.sidebar.title("🇳🇵 NEPSE Stock Informer")
live_df, live_source, index_info = fetch_live_market()

all_symbols = list(STOCKS.keys())
if not live_df.empty:
    live_syms = sorted(live_df["Symbol"].unique().tolist())
    all_symbols = sorted(list(set(all_symbols) | set(live_syms)))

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
uploaded_file = st.sidebar.file_uploader(
    "Upload CSV or Excel (.csv, .xlsx)", type=["csv", "xlsx", "xls"]
)
use_demo = st.sidebar.checkbox("Use demo history if API/CSV unavailable", value=True)
include_live_bar = st.sidebar.checkbox("Append live price as today's bar", value=True)
portfolio_npr = st.sidebar.number_input("Portfolio Size for VaR (NPR)", min_value=10000, value=100000, step=10000)

if st.sidebar.button("🔄 Refresh Live Market & Data"):
    st.cache_data.clear()
    st.session_state.pop("notified_unusual", None)
    st.rerun()

# Detect unusual movements immediately when app opens
unusual_df = detect_unusual_movements(live_df, pct_thresh=pct_threshold, vol_mult=vol_mult)

# Load history (Priority: Uploaded file -> NepseUnofficialApi / Merolagani -> Demo)
uploaded_df = pd.DataFrame()
uploaded_raw = pd.DataFrame()
history_source = "None"
if uploaded_file is not None:
    try:
        uploaded_df, uploaded_raw = parse_uploaded_history(uploaded_file)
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

# Live row for selected stock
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

# ---------- 8. HEADER & AUTO UNUSUAL MOVEMENT NOTIFICATION ON OPEN ----------
st.title(f"🇳🇵 NEPSE Stock Informer — {selected_symbol}")
meta_parts = [f"**{company_name}**", f"Trend: **{simple_trend(df)}**", f"Live Feed: `{live_source}`", f"History: `{history_source}`"]
if index_info.get("index"):
    idx_chg = index_info.get("pct_change")
    idx_str = f"NEPSE Index: **{index_info['index']:.2f}** ({idx_chg:+.2f}%)" if idx_chg is not None else f"NEPSE Index: **{index_info['index']:.2f}**"
    meta_parts.append(idx_str)
st.markdown(" | ".join(meta_parts))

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
    st.warning("⚠️ Live NEPSE feed could not be reached right now (official NEPSE server may block cloud IPs or market is offline).")

# Precompute news & market mood for Quant Research & News tabs
market_news = get_news("NEPSE stock market Nepal")
stock_news = get_news(f"{selected_symbol} NEPSE share price")
mood_info = compute_market_mood(live_df, index_info, market_news)
var_metrics = compute_var_metrics(df, portfolio_value=float(portfolio_npr))

# ---------- 9. TABS ----------
tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs(
    [
        "📊 Live Market & TradingView",
        "🚨 Unusual Movement",
        "📂 Price History Analyzer",
        "🎲 Monte Carlo (5000x30D)",
        "🤖 Quant Research & VaR",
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
    c4.metric("RSI (14)", f"{float(df['RSI'].iloc[-1]):.1f}" if pd.notna(df["RSI"].iloc[-1]) else "NA")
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
        st.info("Live market table unavailable right now. Upload historical files or retry Refresh.")

with tab2:
    st.subheader("🚨 Unusual Movement Screener & Notification Center")
    st.write(
        f"Automatically screens live NEPSE data on startup. Current triggers: **|Change| ≥ {pct_threshold:.1f}%**, "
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

with tab3:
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

    # Support & Resistance levels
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
        rets_pct = (df["Daily_Return"].dropna() * 100.0)
        fig_dist = go.Figure()
        fig_dist.add_trace(go.Histogram(x=rets_pct[rets_pct >= 0], name="Up Days", marker_color="#22c55e", opacity=0.75))
        fig_dist.add_trace(go.Histogram(x=rets_pct[rets_pct < 0], name="Down Days", marker_color="#ef4444", opacity=0.75))
        fig_dist.update_layout(
            template="plotly_dark", barmode="overlay", height=360,
            title="Daily Return Distribution (%)", xaxis_title="Daily Return %", yaxis_title="Days"
        )
        st.plotly_chart(fig_dist, use_container_width=True)

    with col_d2:
        fig_dd = go.Figure()
        fig_dd.add_trace(
            go.Scatter(
                x=df.index, y=df["Drawdown_Pct"], mode="lines",
                fill="tozeroy", line=dict(color="#ef4444"), fillcolor="rgba(239,68,68,0.25)",
                name="Drawdown %"
            )
        )
        fig_dd.update_layout(
            template="plotly_dark", height=360,
            title="Historical Drawdown Curve (%)", yaxis_title="Drawdown %"
        )
        st.plotly_chart(fig_dd, use_container_width=True)

    st.dataframe(df.tail(30).sort_index(ascending=False), use_container_width=True)
    analyzed_csv = df.to_csv().encode("utf-8")
    st.download_button(
        "⬇️ Download Analyzed History with Indicators (CSV)",
        data=analyzed_csv,
        file_name=f"{selected_symbol}_analyzed_history.csv",
        mime="text/csv",
    )

with tab4:
    st.subheader("🎲 Monte Carlo Simulation — 5,000 Runs × 30-Day Forecast")
    mc1, mc2, mc3, mc4 = st.columns(4)
    simulations = mc1.slider("Simulations", 1000, 10000, 5000, step=1000)
    days = mc2.slider("Forecast Days", 7, 90, 30)
    use_news_drift = mc3.checkbox("Adjust drift with news sentiment", value=True)
    fixed_seed = mc4.checkbox("Reproducible seed", value=False)

    sentiment_adj = 0.0
    if use_news_drift and stock_news:
        sentiment_adj = sum(n["score"] for n in stock_news) / len(stock_news)

    paths = run_monte_carlo(
        last_price,
        df["Log_Return"],
        days=days,
        simulations=simulations,
        sentiment_adj=sentiment_adj,
        fixed_seed=fixed_seed,
    )
    final_prices = paths[:, -1]
    prob_up = float((final_prices > last_price).mean() * 100.0)
    prob_down = 100.0 - prob_up

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Current Price", f"{last_price:,.2f}")
    m2.metric("🟢 Probability Up", f"{prob_up:.1f}%", f"{prob_up - 50:+.1f}% vs 50%")
    m3.metric("🔴 Probability Down", f"{prob_down:.1f}%", f"{-(prob_down - 50):+.1f}% vs 50%")
    m4.metric(f"Median (Day {days})", f"{np.median(final_prices):,.2f}")
    m5.metric("95th %ile (Bull)", f"{np.percentile(final_prices, 95):,.2f}")
    m6.metric("5th %ile (Bear)", f"{np.percentile(final_prices, 5):,.2f}")

    # Color-coded paths: Green for paths ending higher, Red for paths ending lower
    fig_mc = go.Figure()
    sample_rng = np.random.default_rng(7)
    sample_idx = sample_rng.choice(paths.shape[0], size=min(120, paths.shape[0]), replace=False)
    x_days = list(range(days + 1))

    shown_up = shown_down = False
    for idx in sample_idx:
        is_up = paths[idx, -1] >= last_price
        color = "rgba(34, 197, 94, 0.22)" if is_up else "rgba(239, 68, 68, 0.22)"
        name = "Simulated Up Path" if is_up else "Simulated Down Path"
        show_leg = (is_up and not shown_up) or ((not is_up) and not shown_down)
        if is_up:
            shown_up = True
        else:
            shown_down = True
        fig_mc.add_trace(
            go.Scatter(
                x=x_days, y=paths[idx], mode="lines",
                line=dict(width=0.9, color=color), name=name, showlegend=show_leg
            )
        )

    fig_mc.add_trace(
        go.Scatter(
            x=x_days, y=np.percentile(paths, 95, axis=0), mode="lines",
            name="95th %ile (Upside)", line=dict(color="#16a34a", width=2.5, dash="dash")
        )
    )
    fig_mc.add_trace(
        go.Scatter(
            x=x_days, y=np.median(paths, axis=0), mode="lines",
            name="Median Path (50th)", line=dict(color="#f59e0b", width=3.5)
        )
    )
    fig_mc.add_trace(
        go.Scatter(
            x=x_days, y=np.percentile(paths, 5, axis=0), mode="lines",
            name="5th %ile (Downside)", line=dict(color="#dc2626", width=2.5, dash="dash")
        )
    )
    fig_mc.add_hline(y=last_price, line_dash="dot", line_color="#38bdf8", annotation_text="Current Price")
    fig_mc.update_layout(
        template="plotly_dark", height=520,
        title=f"{simulations:,} Monte Carlo Paths — {days}-Day Forecast ({selected_symbol})",
        xaxis_title="Forecast Day", yaxis_title="Simulated Price",
    )
    st.plotly_chart(fig_mc, use_container_width=True)

    # Color-coded Day-N terminal distribution
    fig_term = go.Figure()
    fig_term.add_trace(go.Histogram(x=final_prices[final_prices >= last_price], name="Ending Higher (Green)", marker_color="#22c55e", opacity=0.8))
    fig_term.add_trace(go.Histogram(x=final_prices[final_prices < last_price], name="Ending Lower (Red)", marker_color="#ef4444", opacity=0.8))
    fig_term.add_vline(x=last_price, line_dash="dot", line_color="#38bdf8")
    fig_term.update_layout(
        template="plotly_dark", barmode="overlay", height=320,
        title=f"Day {days} Simulated Price Distribution ({prob_up:.1f}% Up / {prob_down:.1f}% Down)",
        xaxis_title="Projected Price", yaxis_title="Simulation Count",
    )
    st.plotly_chart(fig_term, use_container_width=True)

with tab5:
    st.subheader("🤖 Quant Research, Market Mood, Decision & Value at Risk (VaR)")

    stock_news_avg = sum(n["score"] for n in stock_news) / len(stock_news) if stock_news else 0.0
    q_res = quant_research_decision(df, mood_info, stock_news_avg, var_metrics)

    # Decision Banner
    dec_text = f"**Quant Research Verdict for {selected_symbol}: `{q_res['decision']}`** | Composite Score: **{q_res['final_score']} / 100** (Technicals: {q_res['tech_score']}/100 | Market Mood: {mood_info['score']}/100)"
    if q_res["badge"] == "success":
        st.success(dec_text)
    elif q_res["badge"] == "warning":
        st.warning(dec_text)
    else:
        st.error(dec_text)

    # Market Mood section
    st.markdown("### 🌡️ NEPSE Market Mood")
    mm1, mm2, mm3, mm4, mm5 = st.columns(5)
    mm1.metric("Market Mood", mood_info["label"])
    mm2.metric("Mood Score", f"{mood_info['score']} / 100")
    mm3.metric("Advancers / Decliners", f"{mood_info['advancers']} / {mood_info['decliners']}")
    mm4.metric("Advance/Decline Ratio", f"{mood_info['ad_ratio']:.2f}")
    mm5.metric("Market News Sentiment", f"{mood_info['news_avg']:+.2f}")

    # VaR Value section
    st.markdown(f"### 🛡️ Value at Risk (VaR) & Risk Metrics (Portfolio: NPR {portfolio_npr:,.0f})")
    v1, v2, v3, v4, v5, v6 = st.columns(6)
    v1.metric("1D Hist. VaR (95%)", f"-{var_metrics['var95_1d_pct']:.2f}%", f"-NPR {var_metrics['var95_1d_npr']:,.0f}", delta_color="off")
    v2.metric("1D Hist. VaR (99%)", f"-{var_metrics['var99_1d_pct']:.2f}%", f"-NPR {var_metrics['var99_1d_npr']:,.0f}", delta_color="off")
    v3.metric("1D Param. VaR (95%)", f"-{var_metrics['param_var95_1d_pct']:.2f}%")
    v4.metric("30D VaR (95%)", f"-{var_metrics['var95_30d_pct']:.2f}%", f"-NPR {var_metrics['var95_30d_npr']:,.0f}", delta_color="off")
    v5.metric("CVaR / Expected Shortfall", f"-{var_metrics['cvar95_1d_pct']:.2f}%")
    v6.metric("Sharpe / Max DD", f"{var_metrics['sharpe']:.2f}", f"DD {var_metrics['max_dd_pct']:.1f}%", delta_color="off")

    st.markdown("### 📌 Technical & Risk Signal Breakdown")
    for s in q_res["signals"]:
        st.write(s)

    st.caption(
        "Educational & quantitative research model only — not personalized financial advice. "
        "VaR estimates historical/parametric downside risk under normal conditions."
    )

with tab6:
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

with tab7:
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
                "text": "Log your buy/hold/sell rationale here and export CSV/Excel regularly as backup.",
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
    "outside trading hours. Quant decisions, VaR, and Monte Carlo simulations are statistical tools, not financial advice."
)
