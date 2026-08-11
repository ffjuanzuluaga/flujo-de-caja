from __future__ import annotations

import datetime as dt

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from cashflow import CashFlowResult, build_cash_flow
from odoo_client import OdooError, get_company_info

BLUE = "#2a78d6"
GREEN = "#0ca30c"
RED = "#d03b3b"
MUTED = "#898781"
GRID = "#e1e0d9"

st.set_page_config(page_title="Flujo de Caja", page_icon="💰", layout="wide")


@st.cache_data(show_spinner=False, ttl=300)
def _cached_cash_flow(date_from: dt.date, date_to: dt.date, include_overdue: bool) -> CashFlowResult:
    return build_cash_flow(date_from, date_to, include_overdue=include_overdue)


def fmt_money(value: float, symbol: str) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}{symbol} {abs(value):,.0f}"


def default_month_range() -> tuple[dt.date, dt.date]:
    today = dt.date.today()
    start = today.replace(day=1)
    next_month = (start + dt.timedelta(days=32)).replace(day=1)
    end = next_month - dt.timedelta(days=1)
    return start, end


st.title("💰 Flujo de caja proyectado")

try:
    company = get_company_info()
except OdooError as exc:
    st.error(f"No se pudo conectar con Odoo.\n\n{exc}")
    st.info("Revisa `.streamlit/secrets.toml` (o los Secrets de la app en Streamlit Cloud).")
    st.stop()

currency = company.get("currency_symbol") or "$"
st.caption(
    f"Conectado a **{company.get('company_name', '')}** como {company.get('user_name', '')}"
)

with st.sidebar:
    st.header("Parámetros")
    default_start, default_end = default_month_range()
    date_range = st.date_input(
        "Rango de fechas",
        value=(default_start, default_end),
        help="Define el período del flujo de caja proyectado.",
    )
    include_overdue = st.checkbox(
        "Incluir cartera vencida antes del rango",
        value=True,
        help=(
            "Suma en el primer día del rango las facturas de cliente y proveedor "
            "ya vencidas (no conciliadas) con fecha de vencimiento anterior al inicio."
        ),
    )
    if st.button("🔄 Actualizar datos"):
        _cached_cash_flow.clear()
        st.rerun()

if not isinstance(date_range, tuple) or len(date_range) != 2:
    st.info("Selecciona una fecha inicial y una fecha final en el panel lateral.")
    st.stop()

date_from, date_to = date_range
if date_from > date_to:
    st.error("La fecha inicial debe ser anterior o igual a la fecha final.")
    st.stop()

try:
    with st.spinner("Consultando Odoo..."):
        result = _cached_cash_flow(date_from, date_to, include_overdue)
except OdooError as exc:
    st.error(f"Error consultando Odoo.\n\n{exc}")
    st.stop()

daily = result.daily
total_in = daily["projected_in"].sum() + daily["actual"].clip(lower=0).sum()
total_out = daily["projected_out"].sum() + daily["actual"].clip(upper=0).sum()

col1, col2, col3, col4 = st.columns(4)
col1.metric("Saldo inicial", fmt_money(result.opening_balance, currency))
col2.metric("Entradas del período", fmt_money(total_in, currency))
col3.metric("Salidas del período", fmt_money(total_out, currency))
col4.metric(
    "Saldo final proyectado",
    fmt_money(result.closing_balance, currency),
    delta=fmt_money(result.closing_balance - result.opening_balance, currency),
)

if result.overdue_receivable or result.overdue_payable:
    st.caption(
        f"Incluye cartera vencida antes de {date_from:%d/%m/%Y}: "
        f"{fmt_money(result.overdue_receivable, currency)} por cobrar, "
        f"{fmt_money(result.overdue_payable, currency)} por pagar."
    )

today = dt.date.today()
show_today_marker = date_from <= today <= date_to

st.subheader("Saldo proyectado")
fig_balance = go.Figure()
fig_balance.add_trace(
    go.Scatter(
        x=daily["date"],
        y=daily["balance"],
        mode="lines",
        line=dict(color=BLUE, width=2, shape="linear"),
        name="Saldo",
        hovertemplate=f"%{{x|%d %b %Y}}<br>Saldo: {currency} %{{y:,.0f}}<extra></extra>",
    )
)
fig_balance.add_hline(y=0, line=dict(color=MUTED, width=1, dash="dash"))
if show_today_marker:
    fig_balance.add_vline(
        x=pd.Timestamp(today), line=dict(color=MUTED, width=1, dash="dot")
    )
    fig_balance.add_annotation(
        x=pd.Timestamp(today), y=1, yref="paper", showarrow=False,
        text="Hoy", font=dict(color=MUTED, size=11), yanchor="bottom",
    )
fig_balance.update_layout(
    height=340,
    margin=dict(l=10, r=10, t=10, b=10),
    plot_bgcolor="#fcfcfb",
    paper_bgcolor="#fcfcfb",
    xaxis=dict(gridcolor=GRID, showgrid=False),
    yaxis=dict(gridcolor=GRID, tickprefix=f"{currency} "),
    showlegend=False,
)
st.plotly_chart(fig_balance, use_container_width=True)

if daily["balance"].min() < 0:
    min_row = daily.loc[daily["balance"].idxmin()]
    st.warning(
        f"El saldo proyectado se vuelve negativo. Mínimo: "
        f"{fmt_money(min_row['balance'], currency)} el {min_row['date']:%d/%m/%Y}."
    )

st.subheader("Entradas y salidas por período")
span_days = (date_to - date_from).days + 1
freq = "W" if span_days > 62 else "D"
bar_df = daily.copy()
bar_df["bucket"] = pd.to_datetime(bar_df["date"]).dt.to_period("W" if freq == "W" else "D").apply(
    lambda p: p.start_time
)
bar_agg = bar_df.groupby("bucket", as_index=False)[["actual", "projected_in", "projected_out"]].sum()
bar_agg["inflow"] = bar_agg["projected_in"] + bar_agg["actual"].clip(lower=0)
bar_agg["outflow"] = bar_agg["projected_out"] + bar_agg["actual"].clip(upper=0)

fig_flow = go.Figure()
fig_flow.add_trace(
    go.Bar(
        x=bar_agg["bucket"], y=bar_agg["inflow"], name="Entradas",
        marker_color=GREEN,
        hovertemplate=f"%{{x|%d %b %Y}}<br>Entradas: {currency} %{{y:,.0f}}<extra></extra>",
    )
)
fig_flow.add_trace(
    go.Bar(
        x=bar_agg["bucket"], y=bar_agg["outflow"], name="Salidas",
        marker_color=RED,
        hovertemplate=f"%{{x|%d %b %Y}}<br>Salidas: {currency} %{{y:,.0f}}<extra></extra>",
    )
)
fig_flow.add_hline(y=0, line=dict(color=MUTED, width=1))
if show_today_marker:
    fig_flow.add_vline(x=pd.Timestamp(today), line=dict(color=MUTED, width=1, dash="dot"))
fig_flow.update_layout(
    height=320,
    margin=dict(l=10, r=10, t=10, b=10),
    plot_bgcolor="#fcfcfb",
    paper_bgcolor="#fcfcfb",
    barmode="relative",
    xaxis=dict(showgrid=False),
    yaxis=dict(gridcolor=GRID, tickprefix=f"{currency} "),
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
)
st.plotly_chart(fig_flow, use_container_width=True)

with st.expander("Detalle: cartera por cobrar (CxC) proyectada"):
    if result.receivables.empty:
        st.caption("Sin facturas de cliente pendientes con vencimiento en el rango.")
    else:
        st.dataframe(
            result.receivables.rename(
                columns={"date": "Vencimiento", "amount_residual": "Monto", "partner": "Cliente", "document": "Documento"}
            ).sort_values("Vencimiento"),
            use_container_width=True,
            hide_index=True,
            column_config={"Monto": st.column_config.NumberColumn(format="%.0f")},
        )

with st.expander("Detalle: cartera por pagar (CxP) proyectada"):
    if result.payables.empty:
        st.caption("Sin facturas de proveedor pendientes con vencimiento en el rango.")
    else:
        st.dataframe(
            result.payables.rename(
                columns={"date": "Vencimiento", "amount_residual": "Monto", "partner": "Proveedor", "document": "Documento"}
            ).sort_values("Vencimiento"),
            use_container_width=True,
            hide_index=True,
            column_config={"Monto": st.column_config.NumberColumn(format="%.0f")},
        )

with st.expander("Detalle: movimientos reales de bancos y efectivo"):
    if result.movements.empty:
        st.caption("Sin movimientos contabilizados en el rango.")
    else:
        st.dataframe(
            result.movements.rename(
                columns={
                    "date": "Fecha", "balance": "Monto", "partner": "Contraparte",
                    "document": "Asiento", "journal": "Diario", "label": "Descripción",
                }
            ).sort_values("Fecha"),
            use_container_width=True,
            hide_index=True,
            column_config={"Monto": st.column_config.NumberColumn(format="%.0f")},
        )
