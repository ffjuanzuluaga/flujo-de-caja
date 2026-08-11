"""Conexión a Odoo (XML-RPC) usando las credenciales de st.secrets["odoo"]."""

from __future__ import annotations

import xmlrpc.client

import streamlit as st


class OdooError(Exception):
    """Error de conexión, autenticación o de una llamada RPC a Odoo."""


@st.cache_resource(show_spinner=False)
def _get_connection():
    try:
        cfg = st.secrets["odoo"]
        url = cfg["url"].rstrip("/")
        db, username, api_key = cfg["db"], cfg["username"], cfg["api_key"]
    except (KeyError, AttributeError) as exc:
        raise OdooError(
            "Faltan credenciales de Odoo en st.secrets['odoo']. "
            "Configura url, db, username y api_key (ver .streamlit/secrets.toml.example)."
        ) from exc

    try:
        common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common")
        uid = common.authenticate(db, username, api_key, {})
    except (xmlrpc.client.Error, OSError) as exc:
        raise OdooError(f"No se pudo contactar a Odoo en {url}: {exc}") from exc

    if not uid:
        raise OdooError(
            "Odoo rechazó la autenticación. Revisa url, db, username y api_key."
        )

    models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object")
    return db, uid, api_key, models


def execute_kw(model: str, method: str, args: list, kwargs: dict | None = None):
    """Envoltorio de execute_kw que traduce errores de Odoo a OdooError."""
    db, uid, api_key, models = _get_connection()
    try:
        return models.execute_kw(db, uid, api_key, model, method, args, kwargs or {})
    except xmlrpc.client.Fault as exc:
        raise OdooError(f"Error de Odoo en {model}.{method}: {exc.faultString}") from exc
    except (xmlrpc.client.Error, OSError) as exc:
        raise OdooError(f"Error de conexión con Odoo en {model}.{method}: {exc}") from exc


def search_read(model: str, domain: list, fields: list, order: str = "") -> list[dict]:
    kwargs = {"fields": fields}
    if order:
        kwargs["order"] = order
    return execute_kw(model, "search_read", [domain], kwargs)


def read_group(model: str, domain: list, fields: list, groupby: list | None = None) -> list[dict]:
    return execute_kw(model, "read_group", [domain, fields, groupby or []], {"lazy": False})


@st.cache_data(show_spinner=False, ttl=600)
def get_company_info() -> dict:
    """Nombre y moneda de la compañía del usuario conectado (para formatear montos)."""
    db, uid, api_key, models = _get_connection()
    users = execute_kw("res.users", "read", [[uid]], {"fields": ["name", "company_id"]})
    if not users:
        return {"user_name": "", "company_name": "", "currency_symbol": ""}
    company_id = users[0]["company_id"][0]
    companies = execute_kw(
        "res.company", "read", [[company_id]], {"fields": ["name", "currency_id"]}
    )
    currency_symbol = ""
    if companies and companies[0].get("currency_id"):
        currency_id = companies[0]["currency_id"][0]
        currencies = execute_kw(
            "res.currency", "read", [[currency_id]], {"fields": ["symbol", "name"]}
        )
        if currencies:
            currency_symbol = currencies[0]["symbol"]
    return {
        "user_name": users[0]["name"],
        "company_name": companies[0]["name"] if companies else "",
        "currency_symbol": currency_symbol,
    }
