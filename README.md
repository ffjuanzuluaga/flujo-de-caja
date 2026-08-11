# 💰 Flujo de caja proyectado (Odoo)

App de Streamlit que se conecta a Odoo (XML-RPC) y muestra un flujo de caja
proyectado para un rango de fechas: saldo inicial, movimientos reales de
bancos/efectivo, cartera por cobrar y por pagar proyectada por fecha de
vencimiento, y saldo final estimado.

## Cómo funciona

- **Saldo inicial**: suma de los apuntes contables en cuentas tipo "Bancos y
  efectivo" anteriores a la fecha de inicio del rango.
- **Movimientos reales**: apuntes ya contabilizados en esas cuentas dentro
  del rango (extractos bancarios, pagos, etc.).
- **Proyectado**: facturas de cliente (CxC) y de proveedor (CxP) no
  conciliadas, ubicadas en su fecha de vencimiento (`date_maturity`). La
  cartera ya vencida antes del inicio del rango se puede incluir agrupada en
  el primer día (casilla en la barra lateral).
- **Saldo final** = saldo inicial + movimientos reales + proyectado, día a día.

Ver [`cashflow.py`](cashflow.py) para el detalle de los dominios de búsqueda
usados y [`odoo_client.py`](odoo_client.py) para la conexión.

## Configurar la conexión a Odoo

La app lee las credenciales desde `st.secrets["odoo"]` (formato TOML de
Streamlit), nunca desde variables de entorno ni desde el código.

1. Copia la plantilla:

   ```
   cp .streamlit/secrets.toml.example .streamlit/secrets.toml
   ```

2. Edita `.streamlit/secrets.toml` (ya está en `.gitignore`, no se sube a
   git) con tu `url`, `db`, `username` y `api_key`.

   La `api_key` se genera en Odoo: tu usuario (ícono arriba a la derecha) →
   *Preferencias* → pestaña *Cuenta y Seguridad* → *Claves API* → *Nueva
   clave API*. No uses tu contraseña de Odoo.

3. Al desplegar en **Streamlit Community Cloud**: *App settings → Secrets* y
   pega el mismo contenido con tus valores reales. Los cambios tardan cerca
   de un minuto en propagarse.

## Cómo correrlo localmente

Prerrequisito: instalar `uv` si no lo tienes.

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

1. Sincronizar dependencias

   ```
   uv sync
   ```

2. Correr la app

   ```
   uv run streamlit run streamlit_app.py
   ```

## Notas / próximos pasos posibles

- La app usa el usuario/API key configurados para todas las consultas, por
  lo que respeta las reglas de multi-compañía y de registro de Odoo del
  usuario conectado.
- Si el volumen de asientos históricos es muy grande, el saldo inicial se
  calcula con `read_group` (agregado en el servidor) para no traer cada
  línea contable.
- Posibles extensiones: filtro por compañía/diario, proyección a partir de
  cotizaciones/órdenes de compra no facturadas, exportar a Excel.
