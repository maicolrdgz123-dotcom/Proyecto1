import hashlib
import json
import os
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from psycopg2.extras import RealDictCursor

from db import get_connection

ARCHIVE_FORMAT_VERSION = 1
COLOMBIA_TZ = timezone(timedelta(hours=-5))
PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_DIR = Path(
    os.getenv("VENTAS_ARCHIVE_DIR", str(PROJECT_ROOT / "archivos_ventas"))
).expanduser()
if not ARCHIVE_DIR.is_absolute():
    ARCHIVE_DIR = PROJECT_ROOT / ARCHIVE_DIR


class ArchiveError(Exception):
    def __init__(self, message, status_code=409):
        super().__init__(message)
        self.status_code = status_code


def _timestamp(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result


def _decimal(value):
    return Decimal(str(value))


def _decode_sale_record(record):
    decoded = {
        "venta": dict(record["venta"]),
        "detalles": [dict(item) for item in record.get("detalles", [])],
        "devoluciones": [],
    }
    venta = decoded["venta"]
    venta["fecha"] = _timestamp(venta["fecha"])
    venta["subtotal"] = _decimal(venta["subtotal"])
    venta["total"] = _decimal(venta["total"])

    for item in decoded["detalles"]:
        item["cantidad"] = int(item["cantidad"])
        item["precio_unitario"] = _decimal(item["precio_unitario"])
        item["total_linea"] = _decimal(item["total_linea"])

    for raw_return in record.get("devoluciones", []):
        decoded_return = {
            "devolucion": dict(raw_return["devolucion"]),
            "detalles": [dict(item) for item in raw_return.get("detalles", [])],
        }
        header = decoded_return["devolucion"]
        header["fecha"] = _timestamp(header["fecha"])
        header["subtotal"] = _decimal(header["subtotal"])
        header["total"] = _decimal(header["total"])
        for item in decoded_return["detalles"]:
            item["cantidad"] = int(item["cantidad"])
            item["precio_unitario"] = _decimal(item["precio_unitario"])
            item["total_linea"] = _decimal(item["total_linea"])
        decoded["devoluciones"].append(decoded_return)

    return decoded


def _read_archive(path):
    try:
        with ZipFile(path, "r") as archive:
            bad_member = archive.testzip()
            if bad_member:
                raise ArchiveError(
                    f"El archivo {path.name} tiene un elemento dañado: {bad_member}.",
                    500,
                )
            member_names = archive.namelist()
            if sorted(member_names) != ["manifiesto.json", "ventas.json"]:
                raise ArchiveError(
                    f"El contenido interno de {path.name} no es válido.", 500
                )
            manifest_bytes = archive.read("manifiesto.json")
            sales_bytes = archive.read("ventas.json")
    except (BadZipFile, KeyError, OSError, RuntimeError) as error:
        raise ArchiveError(
            f"No se pudo leer el archivo de ventas {path.name}.", 500
        ) from error

    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        payload = json.loads(sales_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ArchiveError(
            f"El archivo de ventas {path.name} contiene datos inválidos.", 500
        ) from error

    if not isinstance(manifest, dict) or not isinstance(payload, dict):
        raise ArchiveError(f"El formato interno de {path.name} no es válido.", 500)
    if manifest.get("formato") != ARCHIVE_FORMAT_VERSION:
        raise ArchiveError(
            f"El formato de {path.name} no es compatible con esta versión.", 500
        )
    if hashlib.sha256(sales_bytes).hexdigest() != manifest.get("sha256_ventas"):
        raise ArchiveError(
            f"La verificación de integridad falló para {path.name}.", 500
        )

    sales = payload.get("ventas")
    if not isinstance(sales, list) or len(sales) != manifest.get("cantidad_ventas"):
        raise ArchiveError(
            f"El contenido de {path.name} no coincide con su manifiesto.", 500
        )
    if any(
        not isinstance(item, dict) or not isinstance(item.get("venta"), dict)
        for item in sales
    ):
        raise ArchiveError(f"La estructura de {path.name} no es válida.", 500)

    ids = [item.get("venta", {}).get("id") for item in sales]
    if (
        any(isinstance(sale_id, bool) or not isinstance(sale_id, int) for sale_id in ids)
        or ids != manifest.get("ids_ventas")
        or len(ids) != len(set(ids))
    ):
        raise ArchiveError(
            f"Los identificadores de {path.name} no coinciden con su manifiesto.",
            500,
        )

    try:
        decoded_sales = [_decode_sale_record(item) for item in sales]
    except (KeyError, TypeError, ValueError) as error:
        raise ArchiveError(
            f"El archivo de ventas {path.name} tiene una estructura incompleta.", 500
        ) from error
    return manifest, decoded_sales


def _fetch_sale_records(cursor, sale_ids):
    if not sale_ids:
        return {}

    cursor.execute(
        "SELECT id, fecha, subtotal, total FROM ventas WHERE id = ANY(%s)",
        (sale_ids,),
    )
    records = {
        row["id"]: {"venta": dict(row), "detalles": [], "devoluciones": []}
        for row in cursor.fetchall()
    }

    cursor.execute(
        """
        SELECT id, venta_id, medicamento_id, lote_id, nombre_producto,
               codigo_barras, lote, cantidad, precio_unitario, total_linea
        FROM detalle_ventas
        WHERE venta_id = ANY(%s)
        ORDER BY venta_id, id
        """,
        (sale_ids,),
    )
    for row in cursor.fetchall():
        detail = dict(row)
        records[detail["venta_id"]]["detalles"].append(detail)

    cursor.execute(
        """
        SELECT id, venta_id, fecha, subtotal, total
        FROM devoluciones
        WHERE venta_id = ANY(%s)
        ORDER BY venta_id, id
        """,
        (sale_ids,),
    )
    return_by_id = {}
    for row in cursor.fetchall():
        header = dict(row)
        sale = records[header["venta_id"]]
        entry = {"devolucion": header, "detalles": []}
        sale["devoluciones"].append(entry)
        return_by_id[header["id"]] = entry

    if return_by_id:
        cursor.execute(
            """
            SELECT dd.id, dd.devolucion_id, dd.detalle_venta_id, dd.cantidad,
                   dd.precio_unitario, dd.total_linea
            FROM detalle_devoluciones AS dd
            JOIN devoluciones AS r ON r.id = dd.devolucion_id
            WHERE r.venta_id = ANY(%s)
            ORDER BY r.venta_id, r.id, dd.id
            """,
            (sale_ids,),
        )
        for row in cursor.fetchall():
            item = dict(row)
            return_by_id[item["devolucion_id"]]["detalles"].append(item)

    return records


def purge_expired_sales(now=None):
    reference = now or datetime.now(COLOMBIA_TZ)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=COLOMBIA_TZ)
    cutoff_date = reference.astimezone(COLOMBIA_TZ).date() - timedelta(days=6)
    cutoff = datetime.combine(cutoff_date, time.min, COLOMBIA_TZ)

    archive_paths = (
        sorted(path for path in ARCHIVE_DIR.glob("ventas_*.zip") if path.is_file())
        if ARCHIVE_DIR.exists()
        else []
    )
    archived_sale_ids = set()
    for path in archive_paths:
        _, records = _read_archive(path)
        for record in records:
            sale_id = record["venta"]["id"]
            if record["venta"]["fecha"] >= cutoff:
                raise ArchiveError(
                    f"El ZIP {path.name} contiene la venta #{sale_id} dentro "
                    "del plazo de siete días. No se eliminó ningún dato.",
                    409,
                )
            archived_sale_ids.add(sale_id)

    zip_deleted = 0
    for path in archive_paths:
        path.unlink()
        zip_deleted += 1

    with get_connection() as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM ventas WHERE fecha < %s ORDER BY id FOR UPDATE",
                    (cutoff,),
                )
                sale_ids = {row[0] for row in cursor.fetchall()}
                sale_ids.update(archived_sale_ids)

                cursor.execute(
                    """
                    SELECT venta_id
                    FROM ventas_archivadas
                    WHERE fecha_venta < %s
                    """,
                    (cutoff,),
                )
                sale_ids.update(row[0] for row in cursor.fetchall())
                sale_ids = sorted(sale_ids)

                if sale_ids:
                    cursor.execute(
                        """
                        DELETE FROM detalle_devoluciones AS dd
                        USING devoluciones AS d
                        WHERE dd.devolucion_id = d.id
                          AND d.venta_id = ANY(%s)
                        """,
                        (sale_ids,),
                    )
                    cursor.execute(
                        "DELETE FROM devoluciones WHERE venta_id = ANY(%s)",
                        (sale_ids,),
                    )
                    cursor.execute(
                        "DELETE FROM detalle_ventas WHERE venta_id = ANY(%s)",
                        (sale_ids,),
                    )
                    cursor.execute(
                        "DELETE FROM ventas WHERE id = ANY(%s)",
                        (sale_ids,),
                    )
                    cursor.execute(
                        """
                        DELETE FROM ventas_archivadas
                        WHERE venta_id = ANY(%s)
                        """,
                        (sale_ids,),
                    )

    return {"ventas": len(sale_ids), "zips": zip_deleted}


def history_sale(record):
    sale = record["venta"]
    items = []
    returned_by_detail = {}
    return_total_by_detail = {}
    details_by_id = {item["id"]: item for item in record["detalles"]}

    for entry in record["devoluciones"]:
        for returned in entry["detalles"]:
            detail_id = returned["detalle_venta_id"]
            returned_by_detail[detail_id] = (
                returned_by_detail.get(detail_id, 0) + returned["cantidad"]
            )
            return_total_by_detail[detail_id] = (
                return_total_by_detail.get(detail_id, Decimal("0.00"))
                + returned["total_linea"]
            )

    total_returned = Decimal("0.00")
    for detail in record["detalles"]:
        returned_quantity = returned_by_detail.get(detail["id"], 0)
        returned_total = return_total_by_detail.get(detail["id"], Decimal("0.00"))
        total_returned += returned_total
        item = dict(detail)
        item["cantidad_devuelta"] = returned_quantity
        item["total_devuelto"] = returned_total
        item["cantidad_pendiente"] = item["cantidad"] - returned_quantity
        items.append(item)

    returns = []
    for entry in record["devoluciones"]:
        header = dict(entry["devolucion"])
        header["items"] = []
        for returned in entry["detalles"]:
            original = details_by_id.get(returned["detalle_venta_id"], {})
            header["items"].append(
                {
                    "nombre": original.get("nombre_producto", "Producto"),
                    "lote": original.get("lote", ""),
                    "cantidad": returned["cantidad"],
                    "total_linea": returned["total_linea"],
                }
            )
        returns.append(header)

    sale_day = _timestamp(sale["fecha"]).astimezone(COLOMBIA_TZ).date()
    today = datetime.now(COLOMBIA_TZ).date()
    return {
        "id": sale["id"],
        "fecha": _timestamp(sale["fecha"]).astimezone(COLOMBIA_TZ),
        "subtotal": sale["subtotal"],
        "total": sale["total"],
        "items": items,
        "devoluciones": returns,
        "devuelto": total_returned,
        "saldo": sale["total"] - total_returned,
        "estado_devolucion": _return_status(items),
        "puede_devolver": (
            today <= sale_day + timedelta(days=6)
            and any(item["cantidad_pendiente"] > 0 for item in items)
        ),
        "tiene_pendientes": any(
            item["cantidad_pendiente"] > 0 for item in items
        ),
    }


def _return_status(items):
    sold = sum(item["cantidad"] for item in items)
    returned = sum(item["cantidad_devuelta"] for item in items)
    if returned == 0:
        return "Sin devoluciones"
    if returned == sold:
        return "Devuelta totalmente"
    return "Devolución parcial"
