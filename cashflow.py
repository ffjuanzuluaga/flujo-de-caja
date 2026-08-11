"""Cálculo del flujo de caja proyectado a partir de datos de Odoo.

Saldo inicial: suma histórica de los apuntes contables en cuentas de tipo
"Bancos y efectivo" (asset_cash) anteriores al inicio del rango.

Movimientos reales: apuntes ya contabilizados en esas mismas cuentas dentro
del rango de fechas (extractos bancarios, pagos, etc.).

Movimientos proyectados: facturas de cliente (CxC) y de proveedor (CxP) no
conciliadas, ubicadas en su fecha de vencimiento. Una CxC vencida antes del
inicio del rango se agrupa igualmente en el primer día, para no perderla del
total proyectado.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pandas as pd

from odoo_client import read_group, search_read

LIQUIDITY_DOMAIN = [("account_id.account_type", "=", "asset_cash"), ("parent_state", "=", "posted")]
RECEIVABLE_DOMAIN = [
    ("account_id.account_type", "=", "asset_receivable"),
    ("parent_state", "=", "posted"),
    ("reconciled", "=", False),
]
PAYABLE_DOMAIN = [
    ("account_id.account_type", "=", "liability_payable"),
    ("parent_state", "=", "posted"),
    ("reconciled", "=", False),
]


def _iso(d: dt.date) -> str:
    return d.strftime("%Y-%m-%d")


def _m2o_name(value) -> str:
    return value[1] if value else ""


@dataclass
class CashFlowResult:
    opening_balance: float
    closing_balance: float
    daily: pd.DataFrame
    movements: pd.DataFrame
    receivables: pd.DataFrame
    payables: pd.DataFrame
    overdue_receivable: float = 0.0
    overdue_payable: float = 0.0
    currency_symbol: str = field(default="")


def get_opening_balance(as_of: dt.date) -> float:
    """Suma de saldo en cuentas de bancos/efectivo antes de `as_of` (agregado en servidor)."""
    domain = LIQUIDITY_DOMAIN + [("date", "<", _iso(as_of))]
    rows = read_group("account.move.line", domain, ["balance:sum"])
    return rows[0]["balance"] if rows else 0.0


def get_liquidity_movements(date_from: dt.date, date_to: dt.date) -> pd.DataFrame:
    """Detalle de apuntes reales en cuentas de bancos/efectivo dentro del rango."""
    domain = LIQUIDITY_DOMAIN + [("date", ">=", _iso(date_from)), ("date", "<=", _iso(date_to))]
    lines = search_read(
        "account.move.line",
        domain,
        ["date", "balance", "partner_id", "move_id", "name", "journal_id"],
        order="date",
    )
    if not lines:
        return pd.DataFrame(columns=["date", "balance", "partner", "document", "journal", "label"])
    df = pd.DataFrame(lines)
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df["partner"] = df["partner_id"].apply(_m2o_name)
    df["document"] = df["move_id"].apply(_m2o_name)
    df["journal"] = df["journal_id"].apply(_m2o_name)
    df["label"] = df["name"].fillna("")
    return df[["date", "balance", "partner", "document", "journal", "label"]]


def _get_open_items(domain: list, date_from: dt.date, date_to: dt.date) -> pd.DataFrame:
    item_domain = domain + [
        ("date_maturity", ">=", _iso(date_from)),
        ("date_maturity", "<=", _iso(date_to)),
    ]
    lines = search_read(
        "account.move.line",
        item_domain,
        ["date_maturity", "amount_residual", "partner_id", "move_id"],
        order="date_maturity",
    )
    if not lines:
        return pd.DataFrame(columns=["date", "amount_residual", "partner", "document"])
    df = pd.DataFrame(lines)
    df["date"] = pd.to_datetime(df["date_maturity"]).dt.date
    df["partner"] = df["partner_id"].apply(_m2o_name)
    df["document"] = df["move_id"].apply(_m2o_name)
    return df[["date", "amount_residual", "partner", "document"]]


def get_overdue_before(domain: list, as_of: dt.date) -> float:
    """Cartera (CxC o CxP) cuyo vencimiento es anterior al rango seleccionado."""
    item_domain = domain + [("date_maturity", "<", _iso(as_of))]
    rows = read_group("account.move.line", item_domain, ["amount_residual:sum"])
    return rows[0]["amount_residual"] if rows else 0.0


def build_cash_flow(
    date_from: dt.date, date_to: dt.date, include_overdue: bool = True
) -> CashFlowResult:
    if date_from > date_to:
        raise ValueError("La fecha inicial debe ser anterior o igual a la fecha final.")

    opening = get_opening_balance(date_from)
    movements = get_liquidity_movements(date_from, date_to)
    receivables = _get_open_items(RECEIVABLE_DOMAIN, date_from, date_to)
    payables = _get_open_items(PAYABLE_DOMAIN, date_from, date_to)

    overdue_recv = get_overdue_before(RECEIVABLE_DOMAIN, date_from) if include_overdue else 0.0
    overdue_pay = get_overdue_before(PAYABLE_DOMAIN, date_from) if include_overdue else 0.0

    all_dates = pd.date_range(date_from, date_to, freq="D").date
    daily = pd.DataFrame({"date": all_dates})

    actual = movements.groupby("date", as_index=False)["balance"].sum().rename(columns={"balance": "actual"})
    proj_in = (
        receivables.groupby("date", as_index=False)["amount_residual"]
        .sum()
        .rename(columns={"amount_residual": "projected_in"})
    )
    proj_out = (
        payables.groupby("date", as_index=False)["amount_residual"]
        .sum()
        .rename(columns={"amount_residual": "projected_out"})
    )

    daily = daily.merge(actual, on="date", how="left")
    daily = daily.merge(proj_in, on="date", how="left")
    daily = daily.merge(proj_out, on="date", how="left")
    daily[["actual", "projected_in", "projected_out"]] = daily[
        ["actual", "projected_in", "projected_out"]
    ].fillna(0.0)

    if overdue_recv:
        daily.loc[daily["date"] == date_from, "projected_in"] += overdue_recv
    if overdue_pay:
        daily.loc[daily["date"] == date_from, "projected_out"] += overdue_pay

    daily["net"] = daily["actual"] + daily["projected_in"] + daily["projected_out"]
    daily["balance"] = opening + daily["net"].cumsum()
    today = dt.date.today()
    daily["is_projected"] = daily["date"] > today

    closing = float(daily["balance"].iloc[-1]) if not daily.empty else opening

    return CashFlowResult(
        opening_balance=opening,
        closing_balance=closing,
        daily=daily,
        movements=movements,
        receivables=receivables,
        payables=payables,
        overdue_receivable=overdue_recv,
        overdue_payable=overdue_pay,
    )
