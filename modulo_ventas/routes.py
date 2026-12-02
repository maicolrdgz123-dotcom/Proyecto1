from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from flask import jsonify, render_template, request
from psycopg2.extras import RealDictCursor

from db import get_connection
from modulo_ventas import ventas_bp

COLOMBIA_TZ = timezone(timedelta(hours=-5))


class SaleError(Exception):
    def __init__(self, message, status_code=409):
        super().__init__(message)
        self.status_code = status_code


@ventas_bp.get("/")
def punto_de_venta():
    return render_template("ventas/punto_de_venta.html")


@ventas_bp.get("/api/productos/<path:codigo_barras>")
def buscar_producto(codigo_barras):
    codigo_barras = codigo_barras.strip()
    if not codigo_barras:
        return jsonify(error="Lee o escribe un código de barras."), 400

    with get_connection() as connection:
        with connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT m.id, m.codigo_barras, m.nombre, m.precio_unitario,
                           l.codigo_lote, l.fecha_vencimiento, l.stock
                    FROM medicamentos AS m
                    LEFT JOIN lotes_medicamento AS l ON l.medicamento_id = m.id
                    WHERE m.codigo_barras = %s
                    ORDER BY l.fecha_vencimiento, l.id
                    """,
                    (codigo_barras,),
                )
                lotes = cursor.fetchall()

    if not lotes:
        return jsonify(error="No se encontró un medicamento con ese código de barras."), 404

    hoy = datetime.now(COLOMBIA_TZ).date()
    existencias = [lote for lote in lotes if lote["stock"] and lote["stock"] > 0]
    disponibles = [
        lote
        for lote in existencias
        if lote["fecha_vencimiento"] and lote["fecha_vencimiento"] >= hoy
    ]
    if not disponibles and existencias:
        return jsonify(error="El producto está vencido y no se puede vender."), 409
    if not disponibles:
        return jsonify(error="El producto no tiene existencias disponibles."), 409

    producto = lotes[0]
    return jsonify(
        id=producto["id"],
        codigo_barras=producto["codigo_barras"],
        nombre=producto["nombre"],
        lote=disponibles[0]["codigo_lote"],
        fecha_vencimiento=disponibles[0]["fecha_vencimiento"].isoformat(),
        stock=sum(lote["stock"] for lote in disponibles),
        precio_unitario=str(producto["precio_unitario"]),
    )


def _items_solicitados(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise SaleError("La venta no contiene una lista de productos válida.")

    items = defaultdict(int)
    for item in payload["items"]:
        if not isinstance(item, dict):
            raise SaleError("Hay un producto inválido en la venta.")
        codigo_barras = str(item.get("codigo_barras", "")).strip()
        cantidad = item.get("cantidad")
        if not codigo_barras:
            raise SaleError("Cada producto debe tener un código de barras.")
        if isinstance(cantidad, bool) or not isinstance(cantidad, int) or cantidad < 1:
            raise SaleError("La cantidad debe ser un entero mayor que cero.")
        items[codigo_barras] += cantidad

    if not items:
        raise SaleError("Agrega al menos un producto antes de confirmar la venta.")
    return items


@ventas_bp.post("/confirmar")
def confirmar_venta():
    try:
        items = _items_solicitados(request.get_json(silent=True))
    except SaleError as error:
        return jsonify(error=str(error)), 400

    hoy = datetime.now(COLOMBIA_TZ).date()
    lineas = []
    subtotal = Decimal("0.00")

    try:
        with get_connection() as connection:
            with connection:
                with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                    for codigo_barras in sorted(items):
                        cantidad = items[codigo_barras]
                        cursor.execute(
                            """
                            SELECT id, codigo_barras, nombre, precio_unitario
                            FROM medicamentos
                            WHERE codigo_barras = %s
                            FOR UPDATE
                            """,
                            (codigo_barras,),
                        )
                        producto = cursor.fetchone()
                        if not producto:
                            raise SaleError(
                                f"No se encontró el producto con código {codigo_barras}."
                            )

                        cursor.execute(
                            """
                            SELECT id, codigo_lote, fecha_vencimiento, stock
                            FROM lotes_medicamento
                            WHERE medicamento_id = %s
                            ORDER BY fecha_vencimiento, id
                            FOR UPDATE
                            """,
                            (producto["id"],),
                        )
                        lotes = cursor.fetchall()
                        disponibles = [
                            lote
                            for lote in lotes
                            if lote["stock"] > 0 and lote["fecha_vencimiento"] >= hoy
                        ]
                        stock_disponible = sum(lote["stock"] for lote in disponibles)
                        if stock_disponible < cantidad:
                            lotes_con_stock = [lote for lote in lotes if lote["stock"] > 0]
                            if not disponibles and lotes_con_stock:
                                raise SaleError(
                                    f"{producto['nombre']} está vencido y no se puede vender."
                                )
                            raise SaleError(
                                f"Stock insuficiente para {producto['nombre']}. "
                                f"Disponible: {stock_disponible}."
                            )

                        pendiente = cantidad
                        for lote in disponibles:
                            cantidad_lote = min(pendiente, lote["stock"])
                            if cantidad_lote == 0:
                                continue
                            total_linea = producto["precio_unitario"] * cantidad_lote
                            subtotal += total_linea
                            lineas.append((producto, lote, cantidad_lote, total_linea))
                            pendiente -= cantidad_lote
                            if pendiente == 0:
                                break

                    cursor.execute(
                        "INSERT INTO ventas (subtotal, total) VALUES (%s, %s) RETURNING id",
                        (subtotal, subtotal),
                    )
                    venta_id = cursor.fetchone()["id"]

                    for producto, lote, cantidad, total_linea in lineas:
                        cursor.execute(
                            "UPDATE lotes_medicamento SET stock = stock - %s WHERE id = %s",
                            (cantidad, lote["id"]),
                        )
                        cursor.execute(
                            """
                            INSERT INTO detalle_ventas (
                                venta_id, medicamento_id, lote_id, nombre_producto,
                                codigo_barras, lote, cantidad, precio_unitario, total_linea
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                venta_id,
                                producto["id"],
                                lote["id"],
                                producto["nombre"],
                                producto["codigo_barras"],
                                lote["codigo_lote"],
                                cantidad,
                                producto["precio_unitario"],
                                total_linea,
                            ),
                        )
    except SaleError as error:
        return jsonify(error=str(error)), 409

    return jsonify(
        mensaje="Venta registrada correctamente.",
        venta_id=venta_id,
        subtotal=str(subtotal),
        total=str(subtotal),
    ), 201


@ventas_bp.get("/historial")
def historial():
    with get_connection() as connection:
        with connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT id, fecha, subtotal, total
                    FROM ventas
                    ORDER BY fecha DESC, id DESC
                    """
                )
                ventas = [dict(row) for row in cursor.fetchall()]

                ventas_por_id = {venta["id"]: venta for venta in ventas}
                venta_ids = list(ventas_por_id)
                for venta in ventas:
                    venta["items"] = []
                    venta["devoluciones"] = []
                    venta["devuelto"] = Decimal("0.00")

                if venta_ids:
                    cursor.execute(
                        """
                        SELECT d.id, d.venta_id, d.nombre_producto, d.codigo_barras,
                               d.lote, d.cantidad, d.precio_unitario, d.total_linea,
                               COALESCE(SUM(dd.cantidad), 0)::INTEGER AS cantidad_devuelta,
                               COALESCE(SUM(dd.total_linea), 0) AS total_devuelto
                        FROM detalle_ventas AS d
                        LEFT JOIN detalle_devoluciones AS dd
                            ON dd.detalle_venta_id = d.id
                        WHERE d.venta_id = ANY(%s)
                        GROUP BY d.id
                        ORDER BY d.venta_id, d.id
                        """,
                        (venta_ids,),
                    )
                    for row in cursor.fetchall():
                        item = dict(row)
                        item["cantidad_pendiente"] = (
                            item["cantidad"] - item["cantidad_devuelta"]
                        )
                        venta = ventas_por_id[item["venta_id"]]
                        venta["devuelto"] += item["total_devuelto"]
                        venta["items"].append(item)

                    cursor.execute(
                        """
                        SELECT r.id, r.venta_id, r.fecha, r.total,
                               JSON_AGG(
                                   JSON_BUILD_OBJECT(
                                       'nombre', d.nombre_producto,
                                       'lote', d.lote,
                                       'cantidad', dd.cantidad,
                                       'total_linea', dd.total_linea
                                   ) ORDER BY dd.id
                               ) AS items
                        FROM devoluciones AS r
                        JOIN detalle_devoluciones AS dd ON dd.devolucion_id = r.id
                        JOIN detalle_ventas AS d ON d.id = dd.detalle_venta_id
                        WHERE r.venta_id = ANY(%s)
                        GROUP BY r.id
                        ORDER BY r.fecha, r.id
                        """,
                        (venta_ids,),
                    )
                    for row in cursor.fetchall():
                        devolucion = dict(row)
                        ventas_por_id[devolucion["venta_id"]]["devoluciones"].append(
                            devolucion
                        )

    for venta in ventas:
        unidades_vendidas = sum(item["cantidad"] for item in venta["items"])
        unidades_devuelta = sum(
            item["cantidad_devuelta"] for item in venta["items"]
        )
        if unidades_devuelta == 0:
            venta["estado_devolucion"] = "Sin devoluciones"
        elif unidades_devuelta == unidades_vendidas:
            venta["estado_devolucion"] = "Devuelta totalmente"
        else:
            venta["estado_devolucion"] = "Devolución parcial"
        venta["saldo"] = venta["total"] - venta["devuelto"]
        venta["puede_devolver"] = any(
            item["cantidad_pendiente"] > 0 for item in venta["items"]
        )

    return render_template("ventas/historial.html", ventas=ventas)


def _devolucion_solicitada(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise SaleError("La devolución no contiene una lista de productos válida.", 400)

    venta_id = payload.get("venta_id")
    if isinstance(venta_id, bool) or not isinstance(venta_id, int) or venta_id < 1:
        raise SaleError("La venta indicada no es válida.", 400)

    cantidades = defaultdict(int)
    for item in payload["items"]:
        if not isinstance(item, dict):
            raise SaleError("Hay un producto inválido en la devolución.", 400)
        detalle_id = item.get("detalle_venta_id")
        cantidad = item.get("cantidad")
        if (
            isinstance(detalle_id, bool)
            or not isinstance(detalle_id, int)
            or detalle_id < 1
        ):
            raise SaleError("El producto indicado no es válido.", 400)
        if isinstance(cantidad, bool) or not isinstance(cantidad, int) or cantidad < 1:
            raise SaleError("La cantidad devuelta debe ser un entero mayor que cero.", 400)
        cantidades[detalle_id] += cantidad

    if not cantidades:
        raise SaleError("Indica al menos una cantidad para devolver.", 400)
    return venta_id, cantidades


@ventas_bp.post("/devoluciones")
def registrar_devolucion():
    try:
        venta_id, cantidades = _devolucion_solicitada(request.get_json(silent=True))
    except SaleError as error:
        return jsonify(error=str(error)), error.status_code

    try:
        with get_connection() as connection:
            with connection:
                with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute(
                        "SELECT id FROM ventas WHERE id = %s FOR UPDATE",
                        (venta_id,),
                    )
                    if not cursor.fetchone():
                        raise SaleError("No se encontró la venta indicada.", 404)

                    cursor.execute(
                        """
                        SELECT d.id, d.lote_id, d.cantidad, d.precio_unitario,
                               COALESCE(SUM(dd.cantidad), 0)::INTEGER AS cantidad_devuelta
                        FROM detalle_ventas AS d
                        LEFT JOIN detalle_devoluciones AS dd
                            ON dd.detalle_venta_id = d.id
                        WHERE d.venta_id = %s
                        GROUP BY d.id
                        ORDER BY d.id
                        """,
                        (venta_id,),
                    )
                    lineas_venta = {row["id"]: row for row in cursor.fetchall()}
                    lineas_devolucion = []
                    total_devolucion = Decimal("0.00")

                    for detalle_id, cantidad in cantidades.items():
                        linea = lineas_venta.get(detalle_id)
                        if not linea:
                            raise SaleError(
                                "Un producto indicado no pertenece a esta venta.", 400
                            )
                        pendiente = linea["cantidad"] - linea["cantidad_devuelta"]
                        if cantidad > pendiente:
                            raise SaleError(
                                "La cantidad supera las unidades pendientes de devolución.",
                                409,
                            )
                        total_linea = linea["precio_unitario"] * cantidad
                        total_devolucion += total_linea
                        lineas_devolucion.append((linea, cantidad, total_linea))

                    cursor.execute(
                        """
                        INSERT INTO devoluciones (venta_id, subtotal, total)
                        VALUES (%s, %s, %s)
                        RETURNING id
                        """,
                        (venta_id, total_devolucion, total_devolucion),
                    )
                    devolucion_id = cursor.fetchone()["id"]

                    for linea, cantidad, total_linea in sorted(
                        lineas_devolucion, key=lambda entry: entry[0]["lote_id"]
                    ):
                        cursor.execute(
                            "UPDATE lotes_medicamento SET stock = stock + %s WHERE id = %s",
                            (cantidad, linea["lote_id"]),
                        )
                        cursor.execute(
                            """
                            INSERT INTO detalle_devoluciones (
                                devolucion_id, detalle_venta_id, cantidad,
                                precio_unitario, total_linea
                            ) VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                devolucion_id,
                                linea["id"],
                                cantidad,
                                linea["precio_unitario"],
                                total_linea,
                            ),
                        )
    except SaleError as error:
        return jsonify(error=str(error)), error.status_code

    return jsonify(
        mensaje="Devolución registrada correctamente.",
        devolucion_id=devolucion_id,
        total=str(total_devolucion),
    ), 201
