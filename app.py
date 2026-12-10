import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
import plotly.graph_objects as go
import feedparser
from curl_cffi import requests as curl_requests
import urllib.parse
import re
import datetime
import uuid

st.set_page_config(page_title="NEPSE Stock Informer & Quant Screener", page_icon="📈", layout="wide")

# ---------- LOGIN ----------
def check_password():
    try:
        correct_user = st.secrets["auth"]["username"]
        correct_pass = st.secrets["auth"]["password"]
    except Exception:
        st.error("Secrets not set. Go to Streamlit > Settings > Secrets and add username/password.")
        st.stop()
    def password_entered():
        if st.session_state["username"] == correct_user and st.session_state["password"] == correct_pass:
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

# ---------- STOCK LIST - UPPER FIRST ----------
STOCKS = {
    "UPPER": "Upper Tamakoshi Hydropower", "NABIL": "Nabil Bank", "SCB": "Standard Chartered Bank Nepal",
    "NICA": "NIC Asia Bank", "SANIMA": "Sanima Bank", "KBL": "Kumari Bank", "GBBL": "Global IME Bank",
    "NMB": "NMB Bank", "EBL": "Everest Bank", "SBI": "Nepal SBI Bank", "PRVU": "Prabhu Bank",
    "CZBIL": "Citizens Bank", "MLBL": "Machhapuchhre Bank", "NBL": "Nepal Bank",
    "ADBL": "Agricultural Development Bank", "HIDCL": "Hydroelectricity Investment Co.",
    "NIFRA": "Nepal Infrastructure Bank", "CHCL": "Chilime Hydropower", "RADHI": "Radhi Bidyut",
    "API": "API Power", "NHPC": "National Hydro Power", "AHPC": "Arun Valley Hydropower",
    "HPPL": "Himalayan Power Partner", "MEN": "Mountain Energy Nepal", "NTC": "Nepal Telecom",
    "HDL": "Himalayan Distillery", "UNL": "Unilever Nepal", "OHL": "Oriental Hotels",
    "LICN": "Life Insurance Corporation Nepal", "NLIC": "Nepal Life Insurance",
}

# ---------- YAHOO SESSION FIX ----------
@st.cache_resource(show_spinner=False)
def get_yahoo_session():
    s = curl_requests.Session(impersonate="chrome")
    try:
        s.get("https://fc.yahoo.com", timeout=15)
    except Exception:
        pass
    return s

def get_crumb(session):
    try:
        r = session.get("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=15)
        if r.status_code == 200:
            t = r.text.strip()
            if t and len(t) < 100 and "Too Many" not in t:
                return t
    except Exception:
        pass
    return ""

@st.cache_data(ttl=120, show_spinner=False)
def fetch_data(base_symbol, period):
    base = base_symbol.replace(".NS", "").replace(".NE", "")
    candidates = [f"{base}.NE", f"{base}.NS", base]
    try:
        session = get_yahoo_session()
    except Exception:
        session = curl_requests.Session(impersonate="chrome")
    crumb = get_crumb(session)
    crumb_q = urllib.parse.quote(crumb, safe="") if crumb else ""

    for cand in candidates:
        for host in ["query2.finance.yahoo.com", "query1.finance.yahoo.com"]:
            try:
                url = f"https://{host}/v8/finance/chart/{cand}?range={period}&interval=1d&includePrePost=false"
                if crumb_q:
                    url += f"&crumb={crumb_q}"
                r = session.get(url, timeout=20)
                if r.status_code != 200:
                    continue
                data = r.json()
                result_list = (data.get("chart") or {}).get("result") or [None]
                result = result_list[0]
                if not result:
                    continue
                ts = result.get("timestamp") or []
                quotes = (result.get("indicators") or {}).get("quote") or [{}]
                q = quotes[0]
                if not ts or not q.get("close"):
                    continue
                df = pd.DataFrame({
                    "Open": q.get("open", []),
                    "High": q.get("high", []),
                    "Low": q.get("low", []),
                    "Close": q.get("close", []),
                    "Volume": q.get("volume", []),
                }, index=pd.to_datetime(ts, unit="s"))
                for col in ["Open", "High", "Low", "Close", "Volume"]:
                    df[col] = pd.to_numeric(df[col], errors="coerce")
                df = df.dropna(subset=["Open", "High", "Low", "Close"])
                df["Volume"] = df["Volume"].fillna(0)
                if not df.empty and len(df) > 5:
                    return df
            except Exception:
                continue

    for cand in candidates:
        try:
            df = yf.Ticker(cand, session=session).history(period=period, auto_adjust=True, timeout=20)
            if df is not None and not df.empty:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                if len(df) > 5:
                    return df
        except Exception:
            continue

    for cand in candidates:
        try:
            df = yf.download(cand, period=period, progress=False, auto_adjust=True, threads=False)
            if df is not None and not df.empty:
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                if len(df) > 5:
                    return df
        except Exception:
            continue
    return pd.DataFrame()

def run_debug():
    lines = []
    session = curl_requests.Session(impersonate="chrome")
    try:
        r = session.get("https://fc.yahoo.com", timeout=15)
        lines.append(f"fc.yahoo.com -> HTTP {r.status_code}")
    except Exception as e:
        lines.append(f"fc.yahoo.com ERROR {repr(e)[:200]}")
    crumb = get_crumb(session)
    lines.append(f"crumb -> {'OK len='+str(len(crumb)) if crumb else 'EMPTY'} value={crumb[:25]}")
    for cand in ["UPPER.NE", "UPPER.NS", "NABIL.NE", "NABIL.NS"]:
        try:
            url = f"https://query2.finance.yahoo.com/v8/finance/chart/{cand}?range=5d&interval=1d"
            if crumb:
                url += f"&crumb={urllib.parse.quote(crumb, safe='')}"
            r = session.get(url, timeout=15)
            lines.append(f"{cand} -> HTTP {r.status_code} len={len(r.text)} start={r.text[:150]}")
        except Exception as e:
            lines.append(f"{cand} ERROR {repr(e)[:200]}")
    return lines

# ---------- INDICATORS ----------
def add_indicators(df):
    df = df.copy()
    close = df['Close']
    df['EMA20'] = close.ewm(span=20, adjust=False).mean()
    df['EMA50'] = close.ewm(span=50, adjust=False).mean()
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    rs = gain.rolling(14).mean() / loss.rolling(14).mean().replace(0, np.nan)
    df['RSI'] = 100 - (100 / (1 + rs))
    df['MACD'] = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    df['MACD_Signal'] = df['MACD'].ewm(span=9, adjust=False).mean()
    ma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std()
    df['BB_Upper'] = ma20 + 2 * std20
    df['BB_Lower'] = ma20 - 2 * std20
    df['Daily_Return'] = close.pct_change()
    df['Volatility'] = df['Daily_Return'].rolling(30).std() * np.sqrt(252) * 100
    df['Avg_Volume_20'] = df['Volume'].rolling(20).mean()
    return df

def simple_trend(df):
    if len(df) < 50:
        return "Sideways / Not Enough Data"
    last = df.iloc[-1]
    if last['EMA20'] > last['EMA50'] and last['Close'] > last['EMA20']:
        return "Uptrend ⬆️"
    if last['EMA20'] < last['EMA50'] and last['Close'] < last['EMA20']:
        return "Downtrend ⬇️"
    return "Sideways / Mixed ➡️"

def quant_analysis(df):
    signals = []
    score = 50
    last = df.iloc[-1]
    close = float(last['Close'])
    rsi = float(last['RSI']) if pd.notna(last['RSI']) else 50
    if float(last['EMA20']) > float(last['EMA50']):
        score += 15; signals.append("✅ EMA20 above EMA50 - Medium-term uptrend")
    else:
        score -= 15; signals.append("❌ EMA20 below EMA50 - Medium-term downtrend")
    if float(last['MACD']) > float(last['MACD_Signal']):
        score += 10; signals.append("✅ MACD above Signal - Bullish momentum")
    else:
        score -= 10; signals.append("❌ MACD below Signal - Bearish momentum")
    if 40 <= rsi <= 65:
        score += 5; signals.append(f"✅ RSI {rsi:.1f} - Healthy momentum zone")
    elif rsi > 70:
        score -= 10; signals.append(f"⚠️ RSI {rsi:.1f} - Overbought, high risk")
    elif rsi < 30:
        score += 5; signals.append(f"⚠️ RSI {rsi:.1f} - Oversold, possible bounce (high risk)")
    if len(df) >= 30:
        mom30 = (float(df['Close'].iloc[-1]) / float(df['Close'].iloc[-30]) - 1) * 100
        if mom30 > 5:
            score += 10; signals.append(f"✅ 30-day momentum {mom30:.1f}% positive")
        elif mom30 < -5:
            score -= 10; signals.append(f"❌ 30-day momentum {mom30:.1f}% negative")
    else:
        mom30 = 0
    vol = float(last['Volatility']) if pd.notna(last['Volatility']) else 0
    if 0 < vol < 25:
        score += 5; signals.append(f"✅ Volatility {vol:.1f}% - Relatively stable")
    elif vol > 40:
        score -= 10; signals.append(f"⚠️ Volatility {vol:.1f}% - Very high risk")
    if pd.notna(last['BB_Upper']) and close > float(last['BB_Upper']):
        score -= 5; signals.append("⚠️ Price above Upper Bollinger Band - Overextended")
    score = max(0, min(100, score))
    if score >= 75: rating = "Strong Positive (Quant)"
    elif score >= 60: rating = "Positive (Quant)"
    elif score >= 45: rating = "Neutral (Quant)"
    elif score >= 30: rating = "Weak / Avoid (Quant)"
    else: rating = "Negative Risk (Quant)"
    return score, signals, rating, rsi, vol, mom30

# ---------- NEWS ----------
POS_WORDS = {"profit","growth","increase","increased","dividend","record","approval","approved","rise","rising","gain","positive","strong","expansion","revenue","bonus","merger","acquisition","upgrade","outperform","surge","jump","higher"}
NEG_WORDS = {"loss","decline","decrease","decreased","fall","falling","drop","negative","fraud","penalty","fine","warning","risk","default","provision","weak","poor","downturn","investigation","scam","delay","lower","halted"}

def classify_sentiment(text):
    tokens = re.findall(r"[a-z]+", text.lower())
    pos = sum(1 for t in tokens if t in POS_WORDS)
    neg = sum(1 for t in tokens if t in NEG_WORDS)
    if pos + neg == 0:
        return 0.0, "Neutral"
    score = (pos - neg) / (pos + neg)
    if score > 0.1: return score, "Favourable"
    if score < -0.1: return score, "Not Favourable"
    return score, "Neutral"

@st.cache_data(ttl=300, show_spinner=False)
def get_news(query):
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    feed = feedparser.parse(url)
    items = []
    for e in feed.entries[:20]:
        title = e.get("title", "")
        score, label = classify_sentiment(title)
        items.append({"title": title, "link": e.get("link", ""), "date": e.get("published", ""), "score": score, "label": label})
    return items

def run_monte_carlo(last_price, returns, days, simulations, sentiment_adj):
    returns = returns.dropna()
    mu = returns.mean() + sentiment_adj * 0.002
    sigma = returns.std()
    if sigma == 0 or pd.isna(sigma): sigma = 0.02
    np.random.seed(42)
    daily = np.random.normal(mu, sigma, size=(simulations, days))
    paths = last_price * np.exp(np.cumsum(daily, axis=1))
    paths = np.hstack([np.full((simulations, 1), last_price), paths])
    return paths

# ---------- SIDEBAR ----------
st.sidebar.title("📈 NEPSE Stock Informer")
symbol_input = st.sidebar.selectbox("Select NEPSE Stock", list(STOCKS.keys()))
custom_symbol = st.sidebar.text_input("Or type your own symbol (e.g. UPPER)", "")
selected_symbol = custom_symbol.upper().strip() if custom_symbol.strip() else symbol_input
company_name = STOCKS.get(selected_symbol, selected_symbol)
period = st.sidebar.selectbox("Chart Period", ["1mo", "3mo", "6mo", "1y", "2y", "5y", "max"], index=3)

if st.sidebar.button("🔄 Refresh Live Data"):
    st.cache_data.clear()
    st.rerun()

debug_clicked = st.sidebar.button("🐞 Debug Connection Test")
if debug_clicked:
    st.warning("Running debug test for UPPER.NE / NABIL.NE ...")
    for line in run_debug():
        st.text(line)

st.sidebar.info("Nepal Yahoo suffix is .NE. UPPER is default now.")

df_raw = fetch_data(selected_symbol, period)
if df_raw.empty:
    st.error(f"No data found for {selected_symbol}. Nepal suffix on Yahoo is .NE - code tries .NE first now.")
    with st.expander("🐞 Auto Debug Results - SCREENSHOT THIS AND SEND ME", expanded=True):
        for line in run_debug():
            st.text(line)
    st.stop()

df = add_indicators(df_raw)
last_price = float(df['Close'].iloc[-1])
prev_price = float(df['Close'].iloc[-2]) if len(df) > 1 else last_price
day_change_pct = ((last_price - prev_price) / prev_price) * 100 if prev_price else 0

st.title(f"🇳🇵 NEPSE Stock Informer - {selected_symbol}")
st.write(f"{company_name} | Ticker: `{selected_symbol}.NE` | Trend: **{simple_trend(df)}**")

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "📊 Live Dashboard", "📰 News & Sentiment", "🚨 Unusual Movement",
    "🎲 Monte Carlo 5000x30D", "🤖 Quant Screener", "📝 My Notes"
])

with tab1:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Last Price", f"{last_price:.2f}")
    c2.metric("Day Change", f"{day_change_pct:.2f}%")
    c3.metric("Period High", f"{float(df['High'].max()):.2f}")
    c4.metric("Period Low", f"{float(df['Low'].min()):.2f}")
    c5.metric("RSI (14)", f"{float(df['RSI'].iloc[-1]):.1f}" if pd.notna(df['RSI'].iloc[-1]) else "NA")
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=df.index, open=df['Open'], high=df['High'], low=df['Low'], close=df['Close'], name='Price'))
    fig.add_trace(go.Scatter(x=df.index, y=df['EMA20'], mode='lines', name='EMA 20', line=dict(color='orange')))
    fig.add_trace(go.Scatter(x=df.index, y=df['EMA50'], mode='lines', name='EMA 50', line=dict(color='blue')))
    fig.update_layout(height=600, xaxis_rangeslider_visible=False, title=f"{selected_symbol} Candlestick Chart")
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(df.tail(15), use_container_width=True)

with tab2:
    st.subheader("📰 Latest News & Sentiment")
    scope = st.radio("News Scope", ["Selected Stock Only", "All NEPSE Market"], horizontal=True)
    query = f"{selected_symbol} NEPSE share price" if scope == "Selected Stock Only" else "NEPSE stock market Nepal"
    news = get_news(query)
    if not news:
        st.warning("No news found right now. Try again later.")
    else:
        fav = sum(1 for n in news if n['label'] == "Favourable")
        notfav = sum(1 for n in news if n['label'] == "Not Favourable")
        a, b, c = st.columns(3)
        a.metric("Total News", len(news)); b.metric("🟢 Favourable", fav); c.metric("🔴 Not Favourable", notfav)
        for n in news:
            with st.container(border=True):
                if n['label'] == "Favourable": st.success(f"🟢 Favourable | Score: {n['score']:.2f}")
                elif n['label'] == "Not Favourable": st.error(f"🔴 Not Favourable | Score: {n['score']:.2f}")
                else: st.info(f"🟡 Neutral | Score: {n['score']:.2f}")
                st.markdown(f"**[{n['title']}]({n['link']})**" if n['link'] else f"**{n['title']}**")
                st.caption(n['date'])

with tab3:
    st.subheader("🚨 Unusual Movement Screener - All NEPSE Stocks")
    st.write("Flags: Day change ≥4%, Volume ≥2x average, RSI ≥70 / ≤30, or 3+ days same-direction trend.")
    if st.button("🚀 Run Screener Now"):
        flagged = []
        progress = st.progress(0)
        symbols = list(STOCKS.keys())
        for i, sym in enumerate(symbols):
            progress.progress((i + 1) / len(symbols))
            sdf_raw = fetch_data(sym, "3mo")
            if sdf_raw.empty: continue
            sdf = add_indicators(sdf_raw)
            if len(sdf) < 20: continue
            closes = sdf['Close'].values
            pchg = ((closes[-1] - closes[-2]) / closes[-2]) * 100
            vol_ratio = float(sdf['Volume'].iloc[-1] / sdf['Avg_Volume_20'].iloc[-1]) if pd.notna(sdf['Avg_Volume_20'].iloc[-1]) and sdf['Avg_Volume_20'].iloc[-1] != 0 else 0
            rsi_v = float(sdf['RSI'].iloc[-1]) if pd.notna(sdf['RSI'].iloc[-1]) else 50
            up_streak = 0
            for j in range(len(closes)-1, 0, -1):
                if closes[j] > closes[j-1]: up_streak += 1
                else: break
            down_streak = 0
            for j in range(len(closes)-1, 0, -1):
                if closes[j] < closes[j-1]: down_streak += 1
                else: break
            reasons = []
            if abs(pchg) >= 4: reasons.append(f"Big move {pchg:.1f}%")
            if vol_ratio >= 2: reasons.append(f"Volume {vol_ratio:.1f}x average")
            if rsi_v >= 70: reasons.append(f"RSI overbought {rsi_v:.0f}")
            if rsi_v <= 30: reasons.append(f"RSI oversold {rsi_v:.0f}")
            if up_streak >= 3: reasons.append(f"Up {up_streak} days in a row")
            if down_streak >= 3: reasons.append(f"Down {down_streak} days in a row")
            if reasons:
                flagged.append({"Symbol": sym, "Price": round(float(closes[-1]),2), "Day %": round(pchg,2), "Volume x": round(vol_ratio,2), "RSI": round(rsi_v,1), "Reason": ", ".join(reasons)})
        progress.empty()
        if flagged:
            fdf = pd.DataFrame(flagged)
            st.dataframe(fdf, use_container_width=True)
            for _, r in fdf.iterrows():
                st.warning(f"**{r['Symbol']}** - {r['Reason']}")
        else:
            st.success("No unusual movement detected in screened stocks.")

with tab4:
    st.subheader("🎲 Monte Carlo Simulation - Forecast")
    simulations = st.slider("Number of simulations", 1000, 10000, 5000, step=1000)
    days = st.slider("Forecast days", 7, 90, 30)
    use_news = st.checkbox("Adjust drift using latest news sentiment", value=True)
    if st.button("▶️ Run 5000x Simulation"):
        sentiment_adj = 0
        if use_news:
            n_items = get_news(f"{selected_symbol} NEPSE")
            if n_items: sentiment_adj = sum(x['score'] for x in n_items) / len(n_items)
        paths = run_monte_carlo(last_price, df['Daily_Return'], days, simulations, sentiment_adj)
        final_prices = paths[:, -1]
        prob_up = (final_prices > last_price).mean() * 100
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Current Price", f"{last_price:.2f}")
        m2.metric("Median (End)", f"{np.median(final_prices):.2f}")
        m3.metric("Mean (End)", f"{np.mean(final_prices):.2f}")
        m4.metric("Probability Up", f"{prob_up:.1f}%")
        m5.metric("5th %ile (Downside)", f"{np.percentile(final_prices,5):.2f}")
        fig2 = go.Figure()
        np.random.seed(42)
        sample_idx = np.random.choice(paths.shape[0], size=min(80, paths.shape[0]), replace=False)
        for idx in sample_idx:
            fig2.add_trace(go.Scatter(y=paths[idx], mode='lines', line=dict(width=0.5, color='blue'), opacity=0.15, showlegend=False))
        fig2.add_trace(go.Scatter(y=np.median(paths, axis=0), mode='lines', name='Median Path', line=dict(color='red', width=3)))
        fig2.add_trace(go.Scatter(y=np.percentile(paths,95,axis=0), mode='lines', name='95th %ile', line=dict(color='green', dash='dash')))
        fig2.add_trace(go.Scatter(y=np.percentile(paths,5,axis=0), mode='lines', name='5th %ile', line=dict(color='orange', dash='dash')))
        fig2.update_layout(height=500, title=f"{simulations} Simulated Paths - {days} Days Forecast for {selected_symbol}")
        st.plotly_chart(fig2, use_container_width=True)
        st.info(f"In {simulations} simulations, price ended higher in {prob_up:.1f}% cases. This is statistical, NOT a guarantee.")

with tab5:
    st.subheader("🤖 Quant Trader Screener")
    score, signals, rating, rsi_v, vol_v, mom_v = quant_analysis(df)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Quant Score (0-100)", score)
    c2.metric("Rating", rating)
    c3.metric("RSI", f"{rsi_v:.1f}")
    c4.metric("Volatility %", f"{vol_v:.1f}")
    for s in signals: st.write(s)
    st.markdown("---")
    st.subheader("🏆 Top Stocks by Quant Score")
    if st.button("Run Quant Screener for All Stocks"):
        rows = []
        progress = st.progress(0)
        symbols = list(STOCKS.keys())
        for i, sym in enumerate(symbols):
            progress.progress((i+1)/len(symbols))
            sdf_raw = fetch_data(sym, "1y")
            if sdf_raw.empty: continue
            sdf = add_indicators(sdf_raw)
            if len(sdf) < 50: continue
            sc, sig, rat, rsi2, vol2, mom2 = quant_analysis(sdf)
            rows.append({"Symbol": sym, "Price": round(float(sdf['Close'].iloc[-1]),2), "Score": sc, "Rating": rat, "RSI": round(rsi2,1), "30D Momentum %": round(mom2,1)})
        progress.empty()
        if rows:
            qdf = pd.DataFrame(rows).sort_values("Score", ascending=False)
            st.dataframe(qdf.head(20), use_container_width=True)

with tab6:
    st.subheader("📝 My Notes & Trade Journal")
    categories = ["Trade Journal", "Research Notes", "Watchlist Notes", "Reminders"]
    if "notes" not in st.session_state:
        st.session_state.notes = {cat: [] for cat in categories}
        st.session_state.notes["Trade Journal"].append({"id": str(uuid.uuid4())[:8], "title": "Welcome", "stock": selected_symbol, "date": str(datetime.date.today()), "text": "Add your buy/sell reason here. Download CSV regularly to backup."})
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
                    st.session_state.notes[cat].append({"id": str(uuid.uuid4())[:8], "title": title, "stock": stock_note.upper(), "date": str(note_date), "text": note_text})
                    st.success("Note saved for this session!")
                else:
                    st.error("Title and note required")
    with colB:
        for cat in categories:
            with st.expander(f"{cat} ({len(st.session_state.notes[cat])})", expanded=True):
                if not st.session_state.notes[cat]:
                    st.write("No notes yet.")
                for note in reversed(st.session_state.notes[cat]):
                    with st.container(border=True):
                        st.markdown(f"**{note['title']}** | {note['stock']} | {note['date']}")
                        st.write(note['text'])
                        if st.button("Delete", key=f"del_{note['id']}"):
                            st.session_state.notes[cat] = [n for n in st.session_state.notes[cat] if n['id'] != note['id']]
                            st.rerun()
    flat = []
    for cat, lst in st.session_state.notes.items():
        for note in lst: flat.append({"Category": cat, **note})
    if flat:
        csv_data = pd.DataFrame(flat).to_csv(index=False).encode('utf-8')
        st.download_button("⬇️ Download All Notes as CSV (Backup)", data=csv_data, file_name="nepse_my_notes.csv", mime="text/csv")

st.caption("Disclaimer: For education and research only. NEPSE data via Yahoo (.NE) may be delayed. Monte Carlo and Quant scores are statistical tools, not investment advice.")
