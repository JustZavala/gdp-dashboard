import math
import time
from typing import List, Dict, Any, Optional

import streamlit as st
import pandas as pd
import numpy as np
import requests
from requests.adapters import HTTPAdapter, Retry
import altair as alt
import plotly.express as px

# -----------------------------
# Configuración de página
# -----------------------------
st.set_page_config(
    page_title="Top Criptomonedas – Live",
    page_icon="🪙",
    layout="wide"
)

# -----------------------------
# Sesión de requests con reintentos
# -----------------------------
def make_session() -> requests.Session:
    s = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"]
    )
    s.mount("https://", HTTPAdapter(max_retries=retries))
    s.headers.update({"User-Agent": "streamlit-crypto-dashboard/1.0"})
    return s

SESSION = make_session()
CG_BASE = "https://api.coingecko.com/api/v3"

# -----------------------------
# Utilidades
# -----------------------------
def human_format(num: Optional[float]) -> str:
    if num is None or (isinstance(num, float) and (math.isnan(num) or math.isinf(num))):
        return "—"
    for unit in ["", "K", "M", "B", "T"]:
        if abs(num) < 1000.0:
            return f"{num:,.2f}{unit}"
        num /= 1000.0
    return f"{num:,.2f}P"

def pct(x: Optional[float]) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:+.2f}%"

def safe_get(url: str, params: Dict[str, Any] = None, timeout: int = 15) -> Dict[str, Any]:
    r = SESSION.get(url, params=params or {}, timeout=timeout)
    r.raise_for_status()
    return r.json()

# -----------------------------
# API wrappers (con caché)
# -----------------------------
@st.cache_data(ttl=300, show_spinner=False)
def cg_global() -> Dict[str, Any]:
    return safe_get(f"{CG_BASE}/global")

@st.cache_data(ttl=300, show_spinner=False)
def cg_markets(vs_currency: str, per_page: int = 100, page: int = 1) -> List[Dict[str, Any]]:
    params = {
        "vs_currency": vs_currency,
        "order": "market_cap_desc",
        "per_page": per_page,
        "page": page,
        "sparkline": "true",
        "price_change_percentage": "1h,24h,7d,30d,1y"
    }
    return safe_get(f"{CG_BASE}/coins/markets", params=params)

@st.cache_data(ttl=300, show_spinner=False)
def cg_supported_vs_currencies() -> List[str]:
    return safe_get(f"{CG_BASE}/simple/supported_vs_currencies")

# -----------------------------
# Sidebar (controles)
# -----------------------------
st.sidebar.title("⚙️ Controles")
all_currencies = cg_supported_vs_currencies()
# Algunas monedas típicas de LATAM/EU/US primero
priority = ["usd", "pen", "eur", "ars", "clp", "mxn", "brl", "cop"]
ordered = priority + [c for c in all_currencies if c not in priority]
vs = st.sidebar.selectbox("Moneda base", ordered, index=ordered.index("usd") if "usd" in ordered else 0)
top_n = st.sidebar.slider("Top N por market cap", min_value=10, max_value=250, value=50, step=10)
st.sidebar.caption("Los datos se actualizan cada ~5 minutos (caché).")
show_sparklines = st.sidebar.checkbox("Mostrar sparkline 7d", value=True)
show_download = st.sidebar.checkbox("Botón para descargar CSV", value=True)

# -----------------------------
# Título
# -----------------------------
st.title("🪙 Top Criptomonedas (live)")
st.caption("Fuente: CoinGecko (sin API key). Incluye KPIs, tabla, gráficos y descarga.")

# -----------------------------
# Carga de datos
# -----------------------------
try:
    markets = cg_markets(vs, per_page=min(top_n, 250), page=1)
    # Si top_n > 250, traer en varias páginas (CoinGecko limita 250 por página)
    if top_n > 250:
        needed = top_n - 250
        pages_more = math.ceil(needed / 250)
        for p in range(2, 2 + pages_more):
            time.sleep(0.15)  # ser gentiles con el rate limit
            markets += cg_markets(vs, per_page=250, page=p)
            if len(markets) >= top_n:
                break
    markets = markets[:top_n]
except Exception as e:
    st.error(f"Error al obtener datos de CoinGecko: {e}")
    st.stop()

df = pd.DataFrame(markets)

# -----------------------------
# KPIs globales
# -----------------------------
try:
    g = cg_global()
    data = g.get("data", {})
    total_mcap = data.get("total_market_cap", {}).get(vs)
    total_volume = data.get("total_volume", {}).get(vs)
    mcap_change_24h = data.get("market_cap_change_percentage_24h_usd")  # en USD únicamente
    market_cap_pct = data.get("market_cap_percentage", {})  # {'btc': 50.1, 'eth': 17.2, ...}
    btc_dom = market_cap_pct.get("btc")
    eth_dom = market_cap_pct.get("eth")
except Exception:
    total_mcap = total_volume = mcap_change_24h = btc_dom = eth_dom = None

k1, k2, k3, k4 = st.columns(4)
k1.metric(f"Market Cap Total ({vs.upper()})", human_format(total_mcap), pct(mcap_change_24h))
k2.metric(f"Volumen 24h ({vs.upper()})", human_format(total_volume))
k3.metric("Dominancia BTC", pct(btc_dom))
k4.metric("Dominancia ETH", pct(eth_dom))

st.divider()

# -----------------------------
# Tabla principal
# -----------------------------
# Selección y orden de columnas amigable
cols = {
    "market_cap_rank": "Rank",
    "name": "Nombre",
    "symbol": "Ticker",
    "current_price": f"Precio ({vs.upper()})",
    "market_cap": f"Market Cap ({vs.upper()})",
    "total_volume": f"Vol 24h ({vs.upper()})",
    "circulating_supply": "Suministro Circulante",
    "price_change_percentage_1h_in_currency": "1h %",
    "price_change_percentage_24h_in_currency": "24h %",
    "price_change_percentage_7d_in_currency": "7d %",
    "price_change_percentage_30d_in_currency": "30d %",
    "price_change_percentage_1y_in_currency": "1y %",
}
present_cols = [c for c in cols.keys() if c in df.columns]
df_view = df[present_cols].rename(columns=cols)

# Formateos
for c in [k for k in df_view.columns if "Precio" in k or "Market Cap" in k or "Vol" in k]:
    df_view[c] = df_view[c].apply(lambda x: human_format(x) if pd.notna(x) else "—")
for c in ["1h %", "24h %", "7d %", "30d %", "1y %"]:
    if c in df_view.columns:
        df_view[c] = df_view[c].apply(lambda x: pct(x) if pd.notna(x) else "—")

# Nombre + ticker
if "Nombre" in df_view.columns and "Ticker" in df_view.columns:
    df_view["Nombre"] = df_view["Nombre"] + " (" + df_view["Ticker"].str.upper() + ")"
    df_view = df_view.drop(columns=["Ticker"])

st.subheader("📊 Tabla de mercado (ordenable)")
st.dataframe(df_view, use_container_width=True, height=600)

# CSV para descargar (sin formateo)
if show_download:
    raw_cols = [
        "market_cap_rank","id","symbol","name","current_price","market_cap","total_volume",
        "circulating_supply","price_change_percentage_1h_in_currency",
        "price_change_percentage_24h_in_currency","price_change_percentage_7d_in_currency",
        "price_change_percentage_30d_in_currency","price_change_percentage_1y_in_currency"
    ]
    export_df = df[[c for c in raw_cols if c in df.columns]].copy()
    csv = export_df.to_csv(index=False).encode("utf-8")
    st.download_button("⬇️ Descargar CSV (raw)", data=csv, file_name=f"top_{top_n}_{vs}.csv", mime="text/csv")

st.divider()

# -----------------------------
# Gráfico: participación de mercado (Top N)
# -----------------------------
st.subheader("🏆 Participación de mercado (Top N)")
pie_df = df[["name", "market_cap"]].dropna().sort_values("market_cap", ascending=False).head(top_n)
if not pie_df.empty:
    fig = px.pie(pie_df, names="name", values="market_cap", hole=0.35)
    fig.update_traces(textposition="inside")
    fig.update_layout(margin=dict(l=0, r=0, t=10, b=10))
    st.plotly_chart(fig, use_container_width=True)
else:
    st.info("No hay datos de market cap para graficar.")

# -----------------------------
# Sparklines 7d por cripto
# -----------------------------
if show_sparklines and "sparkline_in_7d" in df.columns:
    st.subheader("📈 Evolución 7 días (sparkline)")
    # Expandir spakrlines a filas
    def expand_spark(coin_row: pd.Series) -> pd.DataFrame:
        prices = coin_row["sparkline_in_7d"]["price"] if isinstance(coin_row["sparkline_in_7d"], dict) else []
        # CoinGecko devuelve ~168 puntos (24*7)
        return pd.DataFrame({
            "name": coin_row["name"],
            "time_idx": np.arange(len(prices)),
            "price": prices
        })

    spark_frames = []
    for _, row in df.iterrows():
        try:
            spark_frames.append(expand_spark(row))
        except Exception:
            pass

    if spark_frames:
        sdata = pd.concat(spark_frames, ignore_index=True)
        # Normalizar por cada cripto (rebasing = 100 al primer punto), para comparar tendencias
        sdata["rebase"] = sdata.groupby("name")["price"].transform(lambda x: (x / x.iloc[0]) * 100 if x.iloc[0] else np.nan)

        # Selector de cuántas mostrar
        names_sorted = df.sort_values("market_cap", ascending=False)["name"].tolist()
        sel = st.multiselect("Selecciona criptos a mostrar", names_sorted[:20], default=names_sorted[:10])
        plot_df = sdata[sdata["name"].isin(sel)]

        if not plot_df.empty:
            line = alt.Chart(plot_df).mark_line().encode(
                x=alt.X("time_idx:Q", title="Índice temporal (7d)"),
                y=alt.Y("rebase:Q", title="Precio (rebase=100)"),
                color=alt.Color("name:N", title="Cripto"),
                tooltip=["name", alt.Tooltip("rebase:Q", format=".2f"), "time_idx"]
            ).properties(height=400)
            st.altair_chart(line, use_container_width=True)
        else:
            st.info("Selecciona al menos una cripto para ver el sparkline.")
    else:
        st.info("Sin datos de sparkline 7d.")

# -----------------------------
# Notas
# -----------------------------
with st.expander("ℹ️ Notas"):
    st.markdown(
        """
- **Fuente:** [CoinGecko](https://www.coingecko.com/). El app usa `coins/markets`, `global` y `supported_vs_currencies`.
- **Actualización:** resultados cacheados 5 min para evitar límites (HTTP 429).
- **Orden:** por *market cap* descendente.
- **Consejo:** si ves “—”, puede ser dato ausente o NaN del proveedor.
        """
    )
