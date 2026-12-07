"""
PulseCrypto — animated Streamlit market dashboard with a simple RAG chatbot.

Run:   streamlit run app.py
Needs: pip install streamlit pandas plotly databricks-sql-connector groq python-dotenv
.env:  DATABRICKS_SERVER_HOSTNAME, DATABRICKS_HTTP_PATH, DATABRICKS_TOKEN, GROQ_API_KEY
"""
import os
import re
import html
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st
import streamlit.components.v1 as components
from databricks import sql
from groq import Groq
from dotenv import load_dotenv

load_dotenv()
st.set_page_config(page_title="PulseCrypto", page_icon="⚡", layout="wide")

# ---------------------------------------------------------------- THEME
INK, PANEL, LINE = "#0E1726", "#152238", "rgba(255,255,255,0.08)"
GOLD, UP, DOWN, TEXT, MUTED, BLUE = "#F5B942", "#3DD68C", "#FF6B6B", "#E8EDF5", "#8A97AD", "#5B8CFF"

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;600;800&display=swap');
html, body, .stApp, [class*="css"] {{ font-family: 'Manrope', system-ui, sans-serif; }}
.stApp {{ background: radial-gradient(1200px 600px at 10% -10%, #1B2A4A 0%, {INK} 55%); color: {TEXT}; }}
.block-container {{ padding-top: 2rem; max-width: 1400px; }}
h1, h2, h3 {{ color: {TEXT}; letter-spacing: -0.02em; }}

.brand {{ display:flex; align-items:center; gap:12px; margin-bottom:4px; }}
.brand h1 {{ font-size:2rem; font-weight:800; margin:0; }}
.live {{ width:10px; height:10px; border-radius:50%; background:{UP}; box-shadow:0 0 0 0 {UP};
        animation:pulse 1.8s infinite; }}
@keyframes pulse {{ 0% {{box-shadow:0 0 0 0 rgba(61,214,140,.6);}} 100% {{box-shadow:0 0 0 12px rgba(61,214,140,0);}} }}
.sub {{ color:{MUTED}; margin-bottom:14px; }}

/* Ticker tape: the one continuous motion on the page */
.tape {{ overflow:hidden; border-top:1px solid {LINE}; border-bottom:1px solid {LINE};
        padding:8px 0; margin-bottom:18px; white-space:nowrap; }}
.tape-inner {{ display:inline-block; animation:scroll 60s linear infinite; }}
.tape:hover .tape-inner {{ animation-play-state:paused; }}
.tape span {{ margin-right:34px; font-variant-numeric:tabular-nums; font-size:.9rem; }}
@keyframes scroll {{ from {{transform:translateX(0);}} to {{transform:translateX(-50%);}} }}
@media (prefers-reduced-motion: reduce) {{ .tape-inner, .live {{ animation:none; }} }}

.stTabs [data-baseweb="tab-list"] {{ gap:6px; }}
.stTabs [data-baseweb="tab"] {{ background:{PANEL}; border-radius:10px 10px 0 0; padding:8px 18px; color:{MUTED}; }}
.stTabs [aria-selected="true"] {{ color:{GOLD} !important; }}
div[data-testid="stChatMessage"] {{ background:{PANEL}; border:1px solid {LINE}; border-radius:14px; }}
.stButton > button {{ border:1px solid {LINE}; background:{PANEL}; color:{TEXT}; border-radius:20px; }}
.stButton > button:hover {{ border-color:{GOLD}; color:{GOLD}; }}
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------- ENV CHECK
missing = [v for v in ["DATABRICKS_SERVER_HOSTNAME", "DATABRICKS_HTTP_PATH",
                       "DATABRICKS_TOKEN", "GROQ_API_KEY"] if not os.getenv(v)]
if missing:
    st.error(f"Add these to your .env file, then restart: {', '.join(missing)}")
    st.stop()


# ---------------------------------------------------------------- DATA
@st.cache_resource
def get_conn():
    return sql.connect(server_hostname=os.getenv("DATABRICKS_SERVER_HOSTNAME"),
                       http_path=os.getenv("DATABRICKS_HTTP_PATH"),
                       access_token=os.getenv("DATABRICKS_TOKEN"))


@st.cache_data(ttl=300, show_spinner="Loading market data…")
def load_data() -> pd.DataFrame:
    q = """
        SELECT f.coin_id, f.symbol, d.name, d.market_cap_rank, f.market_date,
               f.price_usd, f.price_change_24h_pct, f.market_cap, f.total_volume,
               f.sma_7d_price, f.volatility_7d, f.volume_to_mcap_ratio, f.trend_signal
        FROM crypto_project.crypto.fact_crypto_daily f
        JOIN crypto_project.crypto.dim_coins d ON f.coin_id = d.coin_id
    """
    with get_conn().cursor() as cur:
        cur.execute(q)
        df = pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])
    num = ["market_cap_rank", "price_usd", "price_change_24h_pct", "market_cap", "total_volume",
           "sma_7d_price", "volatility_7d", "volume_to_mcap_ratio"]
    df[num] = df[num].apply(pd.to_numeric, errors="coerce")
    df["market_date"] = pd.to_datetime(df["market_date"])
    return df


df = load_data()
if df.empty:
    st.warning("No market records found. Check that the pipeline has loaded fact_crypto_daily.")
    st.stop()

latest_date = df["market_date"].max()
today = df[df["market_date"] == latest_date].sort_values("market_cap_rank").reset_index(drop=True)

# ---------------------------------------------------------------- HEADER + TICKER
st.markdown(f"""
<div class="brand"><div class="live"></div><h1>PulseCrypto</h1></div>
<div class="sub">Top {len(today)} assets, updated {latest_date:%d %b %Y}</div>
""", unsafe_allow_html=True)

items = ""
for _, r in today.head(30).iterrows():
    c = UP if r["price_change_24h_pct"] >= 0 else DOWN
    items += (f'<span><b>{html.escape(str(r["symbol"]))}</b> ${r["price_usd"]:,.2f} '
              f'<span style="color:{c}">{r["price_change_24h_pct"]:+.2f}%</span></span>')
st.markdown(f'<div class="tape"><div class="tape-inner">{items}{items}</div></div>',
            unsafe_allow_html=True)

# ---------------------------------------------------------------- KPIs (animated count-up)
total_mcap = today["market_cap"].sum()
total_vol = today["total_volume"].sum()
btc = today[today["symbol"] == "BTC"]
btc_dom = float(btc["market_cap"].iloc[0]) / total_mcap * 100 if not btc.empty else 0
breadth = (today["trend_signal"] == "ABOVE_7D_SMA").mean() * 100


def kpi_row(cards):
    """cards: list of (label, value, prefix, suffix, decimals, note, accent)"""
    body = "".join(
        f'<div class="k" style="border-top:3px solid {a}"><div class="l">{l}</div>'
        f'<div class="v" data-to="{v}" data-pre="{p}" data-suf="{s}" data-dec="{d}">0</div>'
        f'<div class="n">{n}</div></div>' for l, v, p, s, d, n, a in cards)
    css = f"""<style>
      body{{margin:0;font-family:Manrope,system-ui,sans-serif;color:{TEXT}}}
      .g{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}}
      .k{{background:{PANEL};border-radius:14px;padding:16px 18px;border:1px solid {LINE}}}
      .l{{font-size:13px;color:{MUTED}}} .n{{font-size:12px;color:{MUTED}}}
      .v{{font-size:30px;font-weight:800;margin:6px 0;font-variant-numeric:tabular-nums}}
      @media(max-width:700px){{.g{{grid-template-columns:1fr 1fr}}}}
    </style>"""
    js = """<script>
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
      document.querySelectorAll('.v').forEach(el => {
        const to = +el.dataset.to, d = +el.dataset.dec, t0 = performance.now(), dur = still ? 0 : 1400;
        const fmt = x => el.dataset.pre + x.toLocaleString(undefined,
              {minimumFractionDigits:d, maximumFractionDigits:d}) + el.dataset.suf;
        (function step(t){ const p = dur ? Math.min((t-t0)/dur,1) : 1;
          el.textContent = fmt(to*(1-Math.pow(1-p,3))); if (p<1) requestAnimationFrame(step); })(t0);
      });
    </script>"""
    components.html(css + f'<div class="g">{body}</div>' + js, height=135)


kpi_row([
    ("Total market cap", total_mcap / 1e9, "$", "B", 1, "Sum of tracked assets", GOLD),
    ("24h volume", total_vol / 1e9, "$", "B", 1, f"{total_vol / total_mcap * 100:.2f}% of market cap", BLUE),
    ("BTC dominance", btc_dom, "", "%", 2,
     f"BTC at ${float(btc['price_usd'].iloc[0]):,.0f}" if not btc.empty else "BTC not found", "#F7931A"),
    ("Coins above 7-day average", breadth, "", "%", 1,
     "Bullish" if breadth >= 55 else "Bearish" if breadth <= 40 else "Mixed", UP if breadth >= 50 else DOWN),
])


# ---------------------------------------------------------------- CHART HELPERS
def style(fig, h=340):
    fig.update_layout(height=h, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      font=dict(family="Manrope", color=TEXT), margin=dict(l=10, r=10, t=40, b=10),
                      legend=dict(orientation="h", y=-0.15),
                      xaxis=dict(gridcolor=LINE), yaxis=dict(gridcolor=LINE))
    return fig


# ---------------------------------------------------------------- TABS
tab_overview, tab_coin, tab_chat, tab_table = st.tabs(["Overview", "Coin trend", "Ask the analyst", "All coins"])

with tab_overview:
    c1, c2 = st.columns(2)
    with c1:
        gauge = go.Figure(go.Indicator(
            mode="gauge+number", value=breadth, number={"suffix": "%"},
            title={"text": "Share of coins above their 7-day average"},
            gauge={"axis": {"range": [0, 100]}, "bar": {"color": GOLD},
                   "steps": [{"range": [0, 40], "color": "rgba(255,107,107,.25)"},
                             {"range": [40, 55], "color": "rgba(255,255,255,.06)"},
                             {"range": [55, 100], "color": "rgba(61,214,140,.25)"}]}))
        st.plotly_chart(style(gauge, 300), use_container_width=True)
    with c2:
        tiers = pd.cut(today["market_cap_rank"], [0, 10, 50, 10_000], labels=["Top 10", "Rank 11–50", "Rank 51+"])
        tier_df = today.groupby(tiers, observed=True)["market_cap"].sum().reset_index()
        donut = px.pie(tier_df, names="market_cap_rank", values="market_cap", hole=0.6,
                       title="Where the market cap sits", color_discrete_sequence=[GOLD, BLUE, "#A78BFA"])
        st.plotly_chart(style(donut, 300), use_container_width=True)

    view = st.radio("Movers", ["Gainers", "Losers"], horizontal=True, label_visibility="collapsed")
    movers = today.dropna(subset=["price_change_24h_pct"]).sort_values(
        "price_change_24h_pct", ascending=(view == "Losers")).head(10)
    bar = px.bar(movers, x="symbol", y="price_change_24h_pct", text_auto="+.2f",
                 title=f"Top 10 {view.lower()} in the last 24h",
                 color_discrete_sequence=[UP if view == "Gainers" else DOWN])
    st.plotly_chart(style(bar), use_container_width=True)

    bubble = px.scatter(today, x="volatility_7d", y="price_change_24h_pct", size="market_cap",
                        color="trend_signal", hover_name="name", size_max=48,
                        title="Risk vs return (bubble size = market cap)",
                        color_discrete_map={"ABOVE_7D_SMA": UP, "BELOW_7D_SMA": DOWN, "NEUTRAL": MUTED})
    st.plotly_chart(style(bubble, 420), use_container_width=True)

with tab_coin:
    labels = {f'{r["name"]} ({r["symbol"]})': r["coin_id"] for _, r in today.iterrows()}
    pick = st.selectbox("Choose a coin", list(labels))
    hist = df[df["coin_id"] == labels[pick]].sort_values("market_date").tail(30)
    last = hist.iloc[-1]
    m1, m2, m3 = st.columns(3)
    m1.metric("Price", f"${last['price_usd']:,.4f}", f"{last['price_change_24h_pct']:+.2f}%")
    m2.metric("7-day average", f"${last['sma_7d_price']:,.4f}")
    m3.metric("7-day volatility", f"{last['volatility_7d']:.4f}")

    line = go.Figure()
    line.add_trace(go.Scatter(x=hist["market_date"], y=hist["price_usd"], name="Price",
                              line=dict(color=GOLD, width=3), fill="tozeroy",
                              fillcolor="rgba(245,185,66,.08)"))
    line.add_trace(go.Scatter(x=hist["market_date"], y=hist["sma_7d_price"], name="7-day average",
                              line=dict(color=BLUE, width=2, dash="dot")))
    line.update_yaxes(range=[hist[["price_usd", "sma_7d_price"]].min().min() * 0.97,
                             hist[["price_usd", "sma_7d_price"]].max().max() * 1.03])
    st.plotly_chart(style(line, 420), use_container_width=True)


# ---------------------------------------------------------------- SIMPLE RAG CHATBOT
def retrieve(question: str, data: pd.DataFrame, k: int = 10) -> pd.DataFrame:
    """Retrieval step: rows whose symbol or name appears in the question, else top coins."""
    q = question.lower()
    words = set(re.findall(r"[a-z0-9]+", q))
    hits = data[data["symbol"].str.lower().isin(words) |
                data["name"].str.lower().apply(lambda n: n in q)]
    return (hits if not hits.empty else data).head(k)


def build_context(data: pd.DataFrame, hits: pd.DataFrame) -> str:
    """Augment step: a short market summary plus the retrieved rows as CSV."""
    cols = ["symbol", "name", "market_cap_rank", "price_usd", "price_change_24h_pct",
            "sma_7d_price", "volatility_7d", "volume_to_mcap_ratio", "trend_signal"]
    movers = pd.concat([data.nlargest(3, "price_change_24h_pct"), data.nsmallest(3, "price_change_24h_pct")])
    return (f"Date: {latest_date:%Y-%m-%d}\n"
            f"Total market cap: ${total_mcap / 1e9:,.1f}B | 24h volume: ${total_vol / 1e9:,.1f}B | "
            f"BTC dominance: {btc_dom:.2f}% | Coins above 7-day avg: {breadth:.1f}%\n\n"
            f"Relevant coins:\n{hits[cols].to_csv(index=False, float_format='%.4f')}\n"
            f"Biggest movers:\n{movers[cols].to_csv(index=False, float_format='%.4f')}")


def ask_llm(question: str, context: str, history: list) -> str:
    """Generate step: one Groq call, with a fallback model."""
    system = ("You are a crypto market analyst. Answer only from the data provided. "
              "If a coin is not in the data, say so. Be brief and use exact numbers.\n\nDATA:\n" + context)
    messages = [{"role": "system", "content": system}] + history[-6:] + [{"role": "user", "content": question}]
    client = Groq(api_key=os.getenv("GROQ_API_KEY"))
    for model in ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]:
        try:
            out = client.chat.completions.create(model=model, messages=messages,
                                                 temperature=0.2, max_tokens=800)
            return out.choices[0].message.content.strip()
        except Exception as err:
            last_err = err
    return f"The analyst couldn't respond ({last_err}). Check your GROQ_API_KEY and try again."


with tab_chat:
    if "chat" not in st.session_state:
        st.session_state.chat = []

    suggestions = ["How is BTC doing vs its 7-day average?", "Compare ETH and SOL",
                   "Which coins have the highest volume ratio?", "Summarise today's market"]
    picked = None
    for col, s in zip(st.columns(len(suggestions)), suggestions):
        if col.button(s, use_container_width=True):
            picked = s

    for msg in st.session_state.chat:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    question = st.chat_input("Ask about any coin or the market…") or picked
    if question:
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Reading the market data…"):
                hits = retrieve(question, today)
                answer = ask_llm(question, build_context(today, hits), st.session_state.chat)
            st.markdown(answer)
        st.session_state.chat += [{"role": "user", "content": question},
                                  {"role": "assistant", "content": answer}]

    if st.session_state.chat and st.button("Clear chat"):
        st.session_state.chat = []
        st.rerun()

with tab_table:
    f1, f2 = st.columns([2, 1])
    signals = f1.multiselect("Trend signal", sorted(today["trend_signal"].dropna().unique()),
                             default=sorted(today["trend_signal"].dropna().unique()))
    term = f2.text_input("Search", placeholder="BTC, Ethereum…").strip().lower()
    view_df = today[today["trend_signal"].isin(signals)]
    if term:
        view_df = view_df[view_df["symbol"].str.lower().str.contains(term, regex=False) |
                          view_df["name"].str.lower().str.contains(term, regex=False)]
    st.dataframe(
        view_df[["market_cap_rank", "symbol", "name", "price_usd", "price_change_24h_pct",
                 "sma_7d_price", "volume_to_mcap_ratio", "market_cap", "trend_signal"]],
        hide_index=True, use_container_width=True, height=520,
        column_config={
            "market_cap_rank": st.column_config.NumberColumn("Rank"),
            "symbol": "Symbol", "name": "Name", "trend_signal": "Trend",
            "price_usd": st.column_config.NumberColumn("Price", format="$%.4f"),
            "price_change_24h_pct": st.column_config.NumberColumn("24h %", format="%+.2f%%"),
            "sma_7d_price": st.column_config.NumberColumn("7-day avg", format="$%.4f"),
            "volume_to_mcap_ratio": st.column_config.ProgressColumn(
                "Volume / cap", min_value=0, max_value=float(today["volume_to_mcap_ratio"].max() or 1),
                format="%.3f"),
            "market_cap": st.column_config.NumberColumn("Market cap", format="$%,.0f"),
        })