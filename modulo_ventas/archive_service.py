import hashlib
import json
import os
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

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


def _json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"No se puede serializar el tipo {type(value).__name__}.")


def _json_bytes(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    ).encode("utf-8")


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


def load_archived_sales(archive_names=None):
    if not ARCHIVE_DIR.exists():
        return {}

    selected_names = set(archive_names) if archive_names is not None else None
    archived = {}
    for path in sorted(ARCHIVE_DIR.glob("ventas_*.zip")):
        if selected_names is not None and path.name not in selected_names:
            continue
        manifest, records = _read_archive(path)
        for record in records:
            sale_id = record["venta"]["id"]
            existing = archived.get(sale_id)
            if existing:
                if _json_bytes(existing["registro"]) != _json_bytes(record):
                    raise ArchiveError(
                        f"La venta #{sale_id} aparece con datos distintos en varios ZIP.",
                        500,
                    )
                continue
            archived[sale_id] = {
                "registro": record,
                "archivo": path.name,
                "archivado_en": manifest.get("creado_en"),
            }
    return archived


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


def _write_archive(records):
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    sales_bytes = _json_bytes({"ventas": records})
    sales_dates = [
        _timestamp(record["venta"]["fecha"]).astimezone(COLOMBIA_TZ).date()
        for record in records
    ]
    created_at = datetime.now(timezone.utc)
    suffix = uuid.uuid4().hex[:8]
    name = f"ventas_{created_at:%Y%m%dT%H%M%S}_{suffix}.zip"
    final_path = ARCHIVE_DIR / name
    temporary_path = None

    manifest = {
        "formato": ARCHIVE_FORMAT_VERSION,
        "creado_en": created_at.isoformat(),
        "fecha_desde": min(sales_dates).isoformat(),
        "fecha_hasta": max(sales_dates).isoformat(),
        "cantidad_ventas": len(records),
        "ids_ventas": [record["venta"]["id"] for record in records],
        "sha256_ventas": hashlib.sha256(sales_bytes).hexdigest(),
    }

    try:
        with tempfile.NamedTemporaryFile(
            prefix="ventas_",
            suffix=".tmp",
            dir=ARCHIVE_DIR,
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)

        with ZipFile(temporary_path, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("manifiesto.json", _json_bytes(manifest))
            archive.writestr("ventas.json", sales_bytes)

        os.replace(temporary_path, final_path)
        _read_archive(final_path)
        return name
    except Exception:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()
        if final_path.exists():
            final_path.unlink()
        raise


def _canonical_record(record):
    return _json_bytes(record)


def archive_due_sales(now=None):
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=30)
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

    with get_connection() as connection:
        with connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT archivo FROM ventas_archivadas")
                registered_files = {row["archivo"] for row in cursor.fetchall()}
                disk_files = {
                    path.name for path in ARCHIVE_DIR.glob("ventas_*.zip")
                }
                missing_files = sorted(registered_files - disk_files)
                if missing_files:
                    raise ArchiveError(
                        "Faltan archivos ZIP registrados: "
                        f"{', '.join(missing_files[:10])}. "
                        "No se archivaron ni borraron más ventas.",
                        500,
                    )
                orphan_files = disk_files - registered_files
                archived_files = load_archived_sales(orphan_files)

                cursor.execute(
                    """
                    SELECT s.id
                    FROM ventas AS s
                    LEFT JOIN ventas_archivadas AS a ON a.venta_id = s.id
                    WHERE s.fecha <= %s AND a.venta_id IS NULL
                    ORDER BY s.fecha, s.id
                    FOR UPDATE OF s SKIP LOCKED
                    """,
                    (cutoff,),
                )
                sale_ids = [row["id"] for row in cursor.fetchall()]
                if not sale_ids:
                    return 0

                records_by_id = _fetch_sale_records(
                    cursor,
                    sale_ids,
                )
                batch_records = []
                archive_by_id = {}
                for sale_id in sale_ids:
                    record = records_by_id.get(sale_id)
                    if record is None:
                        raise ArchiveError(
                            f"No se pudieron reunir los datos de la venta #{sale_id}.",
                            500,
                        )
                    previous = archived_files.get(sale_id)
                    if previous:
                        if _canonical_record(previous["registro"]) != _canonical_record(record):
                            raise ArchiveError(
                                f"La venta #{sale_id} ya existe en un ZIP, pero sus datos cambiaron. "
                                "Se conservará en PostgreSQL para revisión.",
                                500,
                            )
                        archive_by_id[sale_id] = previous["archivo"]
                    else:
                        batch_records.append(record)

                new_archive = _write_archive(batch_records) if batch_records else None
                for record in batch_records:
                    archive_by_id[record["venta"]["id"]] = new_archive

                cursor.executemany(
                    """
                    INSERT INTO ventas_archivadas (venta_id, archivo, fecha_venta)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (venta_id) DO NOTHING
                    """,
                    [
                        (
                            sale_id,
                            archive_by_id[sale_id],
                            records_by_id[sale_id]["venta"]["fecha"],
                        )
                        for sale_id in sale_ids
                    ],
                )

                cursor.execute(
                    """
                    DELETE FROM detalle_devoluciones AS dd
                    USING devoluciones AS r
                    WHERE dd.devolucion_id = r.id AND r.venta_id = ANY(%s)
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
                cursor.execute("DELETE FROM ventas WHERE id = ANY(%s)", (sale_ids,))

    return len(sale_ids)


def _sync_sequence(cursor, table_name, sequence_name, restored_max):
    cursor.execute(f"SELECT last_value FROM {sequence_name}")
    sequence_value = cursor.fetchone()[0]
    cursor.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table_name}")
    table_max = cursor.fetchone()[0]
    cursor.execute(
        "SELECT setval(%s::regclass, %s, true)",
        (sequence_name, max(sequence_value, table_max, restored_max, 1)),
    )


def restore_archived_sale(sale_id):
    with get_connection() as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT archivo FROM ventas_archivadas WHERE venta_id = %s",
                    (sale_id,),
                )
                archive_row = cursor.fetchone()
                if not archive_row:
                    raise ArchiveError(
                        f"No se encontró la venta archivada #{sale_id}.", 404
                    )
                archived = load_archived_sales({archive_row[0]}).get(sale_id)
                if not archived:
                    raise ArchiveError(
                        f"El ZIP registrado para la venta #{sale_id} no contiene esa venta.",
                        500,
                    )

                record = archived["registro"]
                sale = record["venta"]
                details = record["detalles"]
                returns = record["devoluciones"]

                cursor.execute("SELECT 1 FROM ventas WHERE id = %s", (sale_id,))
                if cursor.fetchone():
                    raise ArchiveError(
                        f"La venta #{sale_id} ya está en PostgreSQL.", 409
                    )

                medication_ids = sorted({item["medicamento_id"] for item in details})
                lot_ids = sorted({item["lote_id"] for item in details})
                if medication_ids:
                    cursor.execute(
                        "SELECT id FROM medicamentos WHERE id = ANY(%s)",
                        (medication_ids,),
                    )
                    present = {row[0] for row in cursor.fetchall()}
                    missing = sorted(set(medication_ids) - present)
                    if missing:
                        raise ArchiveError(
                            "No se puede restaurar la venta porque faltan medicamentos "
                            f"del inventario (IDs: {', '.join(map(str, missing))})."
                        )
                if lot_ids:
                    cursor.execute(
                        "SELECT id FROM lotes_medicamento WHERE id = ANY(%s)",
                        (lot_ids,),
                    )
                    present = {row[0] for row in cursor.fetchall()}
                    missing = sorted(set(lot_ids) - present)
                    if missing:
                        raise ArchiveError(
                            "No se puede restaurar la venta porque faltan lotes "
                            f"del inventario (IDs: {', '.join(map(str, missing))})."
                        )

                cursor.execute(
                    """
                    INSERT INTO ventas (id, fecha, subtotal, total)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (sale["id"], sale["fecha"], sale["subtotal"], sale["total"]),
                )

                for item in details:
                    cursor.execute(
                        """
                        INSERT INTO detalle_ventas (
                            id, venta_id, medicamento_id, lote_id, nombre_producto,
                            codigo_barras, lote, cantidad, precio_unitario, total_linea
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            item["id"],
                            item["venta_id"],
                            item["medicamento_id"],
                            item["lote_id"],
                            item["nombre_producto"],
                            item["codigo_barras"],
                            item["lote"],
                            item["cantidad"],
                            item["precio_unitario"],
                            item["total_linea"],
                        ),
                    )

                for return_record in returns:
                    header = return_record["devolucion"]
                    cursor.execute(
                        """
                        INSERT INTO devoluciones (id, venta_id, fecha, subtotal, total)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (
                            header["id"],
                            header["venta_id"],
                            header["fecha"],
                            header["subtotal"],
                            header["total"],
                        ),
                    )
                    for item in return_record["detalles"]:
                        cursor.execute(
                            """
                            INSERT INTO detalle_devoluciones (
                                id, devolucion_id, detalle_venta_id, cantidad,
                                precio_unitario, total_linea
                            ) VALUES (%s, %s, %s, %s, %s, %s)
                            """,
                            (
                                item["id"],
                                item["devolucion_id"],
                                item["detalle_venta_id"],
                                item["cantidad"],
                                item["precio_unitario"],
                                item["total_linea"],
                            ),
                        )

                cursor.execute(
                    """
                    INSERT INTO ventas_archivadas (venta_id, archivo, fecha_venta)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (venta_id) DO NOTHING
                    """,
                    (sale_id, archived["archivo"], sale["fecha"]),
                )
                cursor.execute(
                    """
                    UPDATE ventas_archivadas
                    SET restaurada_en = CURRENT_TIMESTAMP
                    WHERE venta_id = %s
                    """,
                    (sale_id,),
                )

                _sync_sequence(cursor, "ventas", "ventas_id_seq", sale["id"])
                _sync_sequence(
                    cursor,
                    "detalle_ventas",
                    "detalle_ventas_id_seq",
                    max((item["id"] for item in details), default=0),
                )
                _sync_sequence(
                    cursor,
                    "devoluciones",
                    "devoluciones_id_seq",
                    max(
                        (item["devolucion"]["id"] for item in returns),
                        default=0,
                    ),
                )
                return_detail_ids = [
                    item["id"]
                    for entry in returns
                    for item in entry["detalles"]
                ]
                _sync_sequence(
                    cursor,
                    "detalle_devoluciones",
                    "detalle_devoluciones_id_seq",
                    max(return_detail_ids, default=0),
                )

    return record


def history_sale(record, archived=False, restored=False):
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
            not archived
            and today <= sale_day + timedelta(days=6)
            and any(item["cantidad_pendiente"] > 0 for item in items)
        ),
        "tiene_pendientes": any(
            item["cantidad_pendiente"] > 0 for item in items
        ),
        "es_archivada": archived,
        "es_restaurada": restored,
    }


def _return_status(items):
    sold = sum(item["cantidad"] for item in items)
    returned = sum(item["cantidad_devuelta"] for item in items)
    if returned == 0:
        return "Sin devoluciones"
    if returned == sold:
        return "Devuelta totalmente"
    return "Devolución parcial"
