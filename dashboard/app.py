"""
Wingu Dalili — Streamlit Dashboard

Visualises the full pipeline: climate data, risk scores, predictions,
alert history, and SMS previews for Khairat Hospital staff.

Run:
    streamlit run dashboard/app.py
"""

import os
from datetime import date, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import create_engine, text

# ── Page config ────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Wingu Dalili — Kilifi County",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── DB connection ───────────────────────────────────────────────────────────

DB_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://kiliclinic:password@localhost:5432/kiliclinic",
)


@st.cache_resource
def get_engine():
    return create_engine(DB_URL)


@st.cache_data(ttl=300)
def query(sql: str, params: dict = None) -> pd.DataFrame:
    with get_engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


# ── Sidebar ─────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("### 🏥 Wingu Dalili")
    st.caption("Kilifi County, Kenya — Khairat Hospital")
    st.divider()

    lookback = st.slider("History window (days)", 30, 365 * 5, 180, step=30)
    since = date.today() - timedelta(days=lookback)

    malaria_threshold = st.slider("Malaria alert threshold", 0, 100, 65)

    st.divider()
    st.caption(f"Data from: {since}")
    st.caption("Model: malaria_rf_v1")
    if st.button("🔄 Refresh data"):
        st.cache_data.clear()
        st.rerun()

# ── Load data ───────────────────────────────────────────────────────────────

preds_df = query("""
    SELECT prediction_date, disease, risk_score, surge_predicted, model_version
    FROM predictions
    WHERE prediction_date >= :since
    ORDER BY prediction_date
""", {"since": since})

climate_df = query("""
    SELECT observed_date, rainfall_mm, temp_max_c, humidity_pct
    FROM climate_observations
    WHERE observed_date >= :since
    ORDER BY observed_date
""", {"since": since})

features_df = query("""
    SELECT feature_date, rain_7d_sum, rain_14d_sum, humidity_7d_mean,
           temp_anomaly, flood_flag
    FROM daily_features
    WHERE feature_date >= :since
    ORDER BY feature_date
""", {"since": since})

alerts_df = query("""
    SELECT id, alert_timestamp::date AS alert_date, disease,
           risk_score, threshold_used, sms_sent, acknowledged_by
    FROM alert_log
    ORDER BY alert_timestamp DESC
    LIMIT 50
""")

malaria_df = preds_df[preds_df["disease"] == "malaria"].copy()
latest_malaria = malaria_df.iloc[-1] if not malaria_df.empty else None
latest_score = int(latest_malaria["risk_score"]) if latest_malaria is not None else 0
surge_today = bool(latest_malaria["surge_predicted"]) if latest_malaria is not None else False


def risk_colour(score: int) -> str:
    if score >= 65:
        return "#e53e3e"   # red
    if score >= 50:
        return "#dd6b20"   # amber
    return "#38a169"       # green


def risk_label(score: int) -> str:
    if score >= 65:
        return "HIGH RISK"
    if score >= 50:
        return "MODERATE"
    return "LOW RISK"


# ── Header ──────────────────────────────────────────────────────────────────

col_title, col_date = st.columns([4, 1])
with col_title:
    st.title("🏥 Wingu Dalili Early Warning Dashboard")
    st.caption("Climate-triggered disease surveillance · Kilifi County, Kenya")
with col_date:
    st.metric("Today", date.today().strftime("%d %b %Y"))

st.divider()

# ── Current risk gauges ──────────────────────────────────────────────────────

st.subheader("Current Risk Scores")
g1, g2, g3, g4 = st.columns(4)

colour = risk_colour(latest_score)
label  = risk_label(latest_score)

with g1:
    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=latest_score,
        title={"text": "Malaria Risk", "font": {"size": 16}},
        gauge={
            "axis": {"range": [0, 100]},
            "bar":  {"color": colour},
            "steps": [
                {"range": [0, 50],  "color": "#c6f6d5"},
                {"range": [50, 65], "color": "#fefcbf"},
                {"range": [65, 100],"color": "#fed7d7"},
            ],
            "threshold": {
                "line": {"color": "red", "width": 3},
                "thickness": 0.85,
                "value": malaria_threshold,
            },
        },
        number={"suffix": "/100", "font": {"size": 28}},
    ))
    fig.update_layout(height=220, margin=dict(t=40, b=10, l=20, r=20))
    st.plotly_chart(fig, use_container_width=True)

with g2:
    st.metric("Status", label, delta="ALERT ACTIVE" if surge_today else "No surge predicted",
              delta_color="inverse")
    st.metric("Alert threshold", f"{malaria_threshold}/100")
    flood_days = int(features_df["flood_flag"].sum()) if not features_df.empty else 0
    st.metric("Flood days in window", flood_days)

with g3:
    if not malaria_df.empty:
        recent = malaria_df.tail(7)
        avg_7d = recent["risk_score"].mean()
        st.metric("7-day avg risk", f"{avg_7d:.0f}/100")
        peak_7d = recent["risk_score"].max()
        st.metric("7-day peak", f"{peak_7d}/100")
    total_alerts = len(alerts_df)
    st.metric("Total alerts logged", total_alerts)

with g4:
    if not climate_df.empty:
        rain_7d = climate_df["rainfall_mm"].tail(7).sum()
        st.metric("Rainfall last 7 days", f"{rain_7d:.1f} mm")
        avg_temp = climate_df["temp_max_c"].tail(7).mean()
        st.metric("Avg max temp (7d)", f"{avg_temp:.1f} °C")

st.divider()

# ── Risk score trend ────────────────────────────────────────────────────────

st.subheader("📈 Malaria Risk Score — Historical Trend")

if not malaria_df.empty:
    fig = go.Figure()

    # Risk score line
    fig.add_trace(go.Scatter(
        x=malaria_df["prediction_date"],
        y=malaria_df["risk_score"],
        name="Risk score",
        line=dict(color="#3182ce", width=2),
        fill="tozeroy",
        fillcolor="rgba(49,130,206,0.08)",
    ))

    # Threshold line
    fig.add_hline(y=malaria_threshold, line_dash="dash", line_color="red",
                  annotation_text=f"Alert threshold ({malaria_threshold})",
                  annotation_position="bottom right")

    # Surge markers
    surges = malaria_df[malaria_df["surge_predicted"]]
    if not surges.empty:
        fig.add_trace(go.Scatter(
            x=surges["prediction_date"],
            y=surges["risk_score"],
            mode="markers",
            name="Surge predicted",
            marker=dict(color="red", size=8, symbol="triangle-up"),
        ))

    fig.update_layout(
        height=320,
        xaxis_title="Date",
        yaxis_title="Risk score (0–100)",
        yaxis_range=[0, 105],
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        margin=dict(t=10, b=40, l=50, r=20),
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True)

st.divider()

# ── Rainfall + risk correlation ──────────────────────────────────────────────

st.subheader("🌧 Rainfall vs Risk Score")

if not features_df.empty and not malaria_df.empty:
    merged = features_df.merge(
        malaria_df[["prediction_date", "risk_score"]],
        left_on="feature_date", right_on="prediction_date", how="inner",
    )

    col_rain, col_scatter = st.columns([3, 2])

    with col_rain:
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=features_df["feature_date"],
            y=features_df["rain_7d_sum"],
            name="7-day rainfall (mm)",
            marker_color="#63b3ed",
        ))
        fig.add_hline(y=150, line_dash="dot", line_color="orange",
                      annotation_text="Flood threshold (150mm)")
        fig.update_layout(
            height=280, xaxis_title="Date",
            yaxis_title="7-day rainfall (mm)",
            margin=dict(t=10, b=40, l=50, r=20),
        )
        st.plotly_chart(fig, use_container_width=True)

    with col_scatter:
        fig = px.scatter(
            merged, x="rain_7d_sum", y="risk_score",
            color="flood_flag",
            color_discrete_map={True: "red", False: "#63b3ed"},
            labels={"rain_7d_sum": "7-day rainfall (mm)", "risk_score": "Risk score",
                    "flood_flag": "Flood event"},
            title="Rain → Risk correlation",
            height=280,
        )
        fig.update_traces(marker=dict(size=5, opacity=0.7))
        fig.update_layout(margin=dict(t=40, b=40, l=50, r=20))
        st.plotly_chart(fig, use_container_width=True)

st.divider()

# ── Climate detail ───────────────────────────────────────────────────────────

st.subheader("🌡 Climate Observations")

if not climate_df.empty:
    c1, c2 = st.columns(2)

    with c1:
        fig = px.line(climate_df, x="observed_date", y="temp_max_c",
                      title="Daily max temperature (°C)",
                      labels={"observed_date": "Date", "temp_max_c": "Temp (°C)"})
        fig.update_traces(line_color="#e53e3e")
        fig.update_layout(height=240, margin=dict(t=40, b=30, l=50, r=10))
        st.plotly_chart(fig, use_container_width=True)

    with c2:
        fig = px.line(climate_df, x="observed_date", y="humidity_pct",
                      title="Daily mean humidity (%)",
                      labels={"observed_date": "Date", "humidity_pct": "Humidity (%)"})
        fig.update_traces(line_color="#38a169")
        fig.update_layout(height=240, margin=dict(t=40, b=30, l=50, r=10))
        st.plotly_chart(fig, use_container_width=True)

st.divider()

# ── Alert log ────────────────────────────────────────────────────────────────

st.subheader("🔔 Alert Log")

if alerts_df.empty:
    st.info("No alerts have fired yet. The alert engine runs daily at 06:00 EAT.")
else:
    display_df = alerts_df.rename(columns={
        "alert_date": "Date", "disease": "Disease",
        "risk_score": "Score", "threshold_used": "Threshold",
        "sms_sent": "SMS sent", "acknowledged_by": "Acknowledged by",
    })
    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Score": st.column_config.ProgressColumn(
                "Score", min_value=0, max_value=100, format="%d",
            ),
            "SMS sent": st.column_config.CheckboxColumn("SMS sent"),
        },
    )

st.divider()

# ── SMS preview ──────────────────────────────────────────────────────────────

st.subheader("📱 SMS Preview")
st.caption("Preview what would be sent to Khairat Hospital staff when an alert fires.")

col_en, col_sw = st.columns(2)

preview_score = st.slider("Preview risk score", 0, 100, latest_score, key="sms_preview")

en_msg = f"""Wingu Dalili: HIGH malaria risk for Kilifi.
Score: {preview_score}/100. Surge predicted in next 7 days.
Recommend: Check AL stock, brief clinical staff.
Dashboard: https://dashboard.kiliclinic.ke"""

sw_msg = f"""Onyo la Wingu Dalili: Hatari YA JUU ya malaria Kilifi.
Alama: {preview_score}/100. Mlipuko unatarajiwa ndani ya siku 7.
Pendekezo: Angalia dawa za AL, arifu wafanyakazi."""

border_color = risk_colour(preview_score)
_sms_style = (
    f"border-left:4px solid {border_color};"
    "padding:12px 16px;"
    "border-radius:4px;"
    "font-family:monospace;"
    "font-size:0.9rem;"
    "white-space:pre-wrap;"
    "line-height:1.6;"
)

with col_en:
    st.markdown("**English**")
    st.code(en_msg, language=None)
    st.caption(f"Status: {'⚠️ Would fire' if preview_score >= malaria_threshold else '✅ Below threshold'}")

with col_sw:
    st.markdown("**Swahili**")
    st.code(sw_msg, language=None)
    st.caption(f"Char count: {len(sw_msg)} / 160")

st.divider()

# ── Public metrics (UNICEF) ──────────────────────────────────────────────────

st.subheader("📊 Public Metrics (UNICEF Reporting)")
st.caption("Data exposed via `/public/metrics` API endpoint — unauthenticated, real-time.")

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Current malaria risk", f"{latest_score}/100")
alerts_30d = 0
if not alerts_df.empty and "alert_date" in alerts_df.columns:
    cutoff = date.today() - timedelta(days=30)
    alerts_30d = int((pd.to_datetime(alerts_df["alert_date"]).dt.date >= cutoff).sum())
m2.metric("Alerts fired (30d)", alerts_30d)
m3.metric("CHW visits (30d)", 0, help="Populates when CHW app is deployed")
m4.metric("Children screened (30d)", 0, help="Populates when CHW app is deployed")
m5.metric("Model version", "v1 · 2026-04-10")

st.caption("Built with ❤ for Kilifi County · MIT licence · UNICEF Venture Fund application")
