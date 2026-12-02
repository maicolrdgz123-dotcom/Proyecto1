# Proyecto Padre

Aplicación local mínima para inventario y ventas de una droguería. Su organización separa cada función en un módulo independiente de Flask: `modulo_inventario`, `modulo_ventas` y `modulo_temperatura_humedad`. La estructura modular toma como referencia el patrón de aplicaciones independientes del [repositorio oficial de Odoo](https://github.com/odoo/odoo).

## Requisitos

- Python 3.10 o superior.
- PostgreSQL instalado y en ejecución.
- PowerShell o una terminal compatible.

## Instalación en Windows

Desde la carpeta `Proyecto Padre`:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Crea la base de datos (si aún no existe):

```powershell
psql -U postgres -c "CREATE DATABASE drogueria_db;"
```

Copia `.env.example` a `.env` y actualiza `DATABASE_URL` con el usuario y la contraseña de PostgreSQL de tu equipo. Luego crea las tablas e inicia la aplicación:

```powershell
Copy-Item .env.example .env
notepad .env
python init_db.py
python app.py
```

Abre [http://127.0.0.1:5000](http://127.0.0.1:5000). El primer acceso muestra el inventario. Para detener el servidor, presiona `Ctrl+C` en la terminal.

Cuando una actualización agregue tablas nuevas, vuelve a ejecutar `python init_db.py` antes de iniciar la aplicación. El esquema crea las tablas que falten y conserva los registros existentes.

## Módulos

- **Inventario:** registro y consulta de medicamentos, varios lotes por código de barras, componentes activos, vencimientos, existencias, precios y datos del proveedor.
- **Ventas:** búsqueda por código de barras (incluye lectores que escriben el código y envían Enter), carrito con cantidad editable, cálculo de subtotal y total, confirmación transaccional, descuento de existencias, historial de ventas y registro de devoluciones parciales o completas. Una devolución conserva la venta, registra el movimiento y reintegra las unidades al lote vendido. La dispensación usa primero el lote válido que vence antes. Los productos vencidos y las cantidades mayores al stock disponible se rechazan.
- **Temperatura y humedad:** pantalla independiente con el marcador “En desarrollo”. No realiza lectura de sensores.

La venta registra subtotal y total con el mismo valor; esta versión no calcula impuestos ni otros cargos. Cada código de barras identifica un medicamento, que puede tener varios lotes; las existencias del inventario se muestran por lote y como total del medicamento.

