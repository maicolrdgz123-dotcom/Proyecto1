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

## Historial, archivado y devoluciones

El historial de ventas permite filtrar desde/hasta y consulta tanto PostgreSQL como los ZIP de `archivos_ventas`. A partir de los 30 días desde la venta, sus datos y devoluciones asociadas se guardan en un ZIP comprimido antes de retirarse de las tablas de ventas. Los ZIP no se eliminan automáticamente. La restauración reinserta la venta con sus IDs originales y no modifica las existencias del inventario.

Los ZIP permanecen en el equipo, comprimidos y sin cifrado. PostgreSQL podrá reutilizar espacio después de borrar filas, aunque el tamaño físico de sus archivos no necesariamente disminuirá por sí solo. El archivado no sustituye una copia de seguridad en otro disco.

Las devoluciones se aceptan durante los primeros siete días calendario, contando el día de compra como el primer día. El servidor aplica esta regla aunque se intente enviar una devolución por fuera de la interfaz.

La tarea programada requiere que exista la tabla de control `ventas_archivadas`. Después de actualizar el proyecto, ejecuta una vez:

```powershell
python init_db.py
```

Para registrar el archivado diario a las 3:00 a. m. en el Programador de tareas de Windows, ejecuta desde PowerShell dentro de la carpeta del proyecto:

```powershell
powershell -ExecutionPolicy Bypass -File .\programar_archivado_diario.ps1
```

La tarea se ejecuta con la sesión de Windows del usuario y empieza al volver a estar disponible si se perdió el horario. También puedes iniciar el archivado manualmente con `archivar_ventas.bat`. El resultado se registra en `logs/archivado_ventas.log`. Para modificar o quitar la tarea, busca `Proyecto Padre - Archivado diario de ventas` en el Programador de tareas de Windows.

La versión actual solo registra ventas. **No genera facturas electrónicas ni transmite documentos a la DIAN**; esa función se añadirá cuando se solicite. El archivado guarda los datos de venta existentes y no reemplaza los XML, validaciones u otros documentos de una futura integración de facturación.

## Buscar y administrar medicamentos

El inventario agrupa cada medicamento una sola vez y presenta sus lotes debajo. El buscador encuentra coincidencias parciales por nombre y no distingue mayúsculas ni tildes. La edición cambia los datos generales del medicamento para todos sus lotes; no altera sus códigos de lote, fechas de vencimiento ni existencias.

La acción de inactivar conserva el medicamento, sus lotes y el stock, pero impide venderlo. Los registros inactivos siguen visibles y pueden activarse de nuevo desde el inventario. Después de incorporar este cambio, ejecuta `python init_db.py` para agregar el indicador de estado a la base de datos existente.

## Módulos

- **Inventario:** registro, búsqueda parcial por nombre sin distinguir mayúsculas ni tildes, edición de datos generales, inactivación/reactivación y consulta agrupada de medicamentos y sus lotes, con componentes activos, vencimientos, existencias, precios y proveedor.
- **Ventas:** búsqueda por código de barras (incluye lectores que escriben el código y envían Enter), carrito con cantidad editable, cálculo de subtotal y total, confirmación transaccional, descuento de existencias, historial con filtros por fecha, consulta/restauración de ventas archivadas y registro de devoluciones parciales o completas. Una devolución conserva la venta, registra el movimiento y reintegra las unidades al lote vendido. La dispensación usa primero el lote válido que vence antes. Los productos vencidos y las cantidades mayores al stock disponible se rechazan.
- **Temperatura y humedad:** pantalla independiente con el marcador “En desarrollo”. No realiza lectura de sensores.

La venta registra subtotal y total con el mismo valor; esta versión no calcula impuestos ni otros cargos. Cada código de barras identifica un medicamento, que puede tener varios lotes; las existencias del inventario se muestran por lote y como total del medicamento.

