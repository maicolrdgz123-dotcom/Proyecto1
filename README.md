# Proyecto Padre

Aplicación local para administrar el inventario de una droguería. La aplicación Flask mantiene dos módulos: `modulo_inventario` y `modulo_temperatura_humedad`. El registro de ventas se lleva manualmente fuera del sistema.

## Requisitos

- Python 3.10 o superior para ejecutar desde el código fuente.
- PostgreSQL instalado y en ejecución.
- PowerShell o una terminal compatible.

## Instalación desde el código fuente

Desde la carpeta `Proyecto Padre`:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Crea la base de datos si aún no existe:

```powershell
psql -U postgres -c "CREATE DATABASE drogueria_db;"
```

Copia `.env.example` a `.env` y actualiza `DATABASE_URL` con el usuario y la contraseña de PostgreSQL de tu equipo. Luego inicializa las tablas e inicia la aplicación:

```powershell
Copy-Item .env.example .env
notepad .env
python init_db.py
python app.py
```

Abre [http://127.0.0.1:5000](http://127.0.0.1:5000). Para detener el servidor, presiona `Ctrl+C` en la terminal.

## Inventario

El inventario agrupa cada medicamento una sola vez y muestra sus lotes. Permite buscar por coincidencias parciales de nombre sin distinguir mayúsculas ni tildes; editar datos generales; activar o inactivar medicamentos; y registrar nuevos medicamentos y lotes.

Cada lote tiene una acción **Actualizar stock**. Allí se escribe la cantidad física total contada para ese lote. El valor debe ser un entero no negativo; al guardarlo reemplaza únicamente el stock de ese lote. El stock total del medicamento se recalcula sumando sus lotes. Este ajuste no registra una venta ni modifica los demás lotes.

Las ventas y sus soportes se gestionan manualmente fuera de esta aplicación. Después de una venta, actualiza el conteo del lote correspondiente para mantener el inventario al día.

## Temperatura y humedad

El módulo tiene una página independiente con el marcador “En desarrollo”. Todavía no lee sensores.

## Instalador de escritorio para Windows

El instalador NSIS de Electron abre Flask en una ventana de escritorio. El backend Python se distribuye como ejecutable generado con PyInstaller y se sirve localmente con Waitress. En Windows x64, la compilación se ejecuta con:

```powershell
npm install
npm run dist:win
```

El instalador se genera en `dist/`. No incluye PostgreSQL ni la base de datos de desarrollo: cada equipo instala PostgreSQL por separado y usa su propia base. La configuración y los registros quedan bajo `%APPDATA%\Proyecto Padre`, fuera de la carpeta del programa, para conservarlos al actualizar. Las instrucciones para usuarios finales están en `INSTRUCCIONES_INSTALACION.txt`.

La configuración del actualizador apunta a GitHub Releases del repositorio `maicolrdgz123-dotcom/Proyecto1`. La publicación de una versión y la firma digital del instalador se realizan aparte.
