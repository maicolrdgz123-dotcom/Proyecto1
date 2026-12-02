from datetime import date
from decimal import Decimal, InvalidOperation

import psycopg2
from flask import flash, redirect, render_template, request, url_for
from psycopg2.extras import RealDictCursor

from db import get_connection
from modulo_inventario import inventario_bp


def _parse_decimal(value, label, required=True):
    cleaned = (value or "").strip()
    if not cleaned and not required:
        return None
    if not cleaned:
        raise ValueError(f"El campo {label} es obligatorio.")
    try:
        number = Decimal(cleaned)
    except InvalidOperation as error:
        raise ValueError(f"El campo {label} debe ser numérico.") from error
    if not number.is_finite() or number < 0:
        raise ValueError(f"El campo {label} debe ser un número no negativo.")
    return number


def _form_values(form):
    codigo_barras = form.get("codigo_barras", "").strip()
    registro_invima = form.get("registro_invima", "").strip()
    if not codigo_barras:
        raise ValueError("El código de barras es obligatorio.")
    if not registro_invima:
        raise ValueError("El registro sanitario INVIMA es obligatorio.")

    required_fields = {
        "nombre": "el nombre del medicamento",
        "lote": "el lote",
        "presentacion": "la presentación",
        "laboratorio": "el laboratorio fabricante",
        "empresa_proveedora": "la empresa proveedora",
    }
    values = {key: form.get(key, "").strip() for key in required_fields}
    for key, label in required_fields.items():
        if not values[key]:
            raise ValueError(f"El campo {label} es obligatorio.")

    unidad_empaque = form.get("unidad_empaque", "").strip().lower()
    if unidad_empaque not in {"caja", "paquete", "jarabe"}:
        raise ValueError("Selecciona una unidad de empaque válida.")

    fecha_texto = form.get("fecha_vencimiento", "").strip()
    try:
        fecha_vencimiento = date.fromisoformat(fecha_texto)
    except ValueError as error:
        raise ValueError("Ingresa una fecha de vencimiento válida.") from error

    stock_texto = form.get("stock", "").strip()
    try:
        stock = int(stock_texto)
    except ValueError as error:
        raise ValueError("El stock debe ser un número entero no negativo.") from error
    if stock < 0:
        raise ValueError("El stock debe ser un número entero no negativo.")

    precio_unitario = _parse_decimal(form.get("precio_unitario"), "precio por unidad")
    mililitros_texto = form.get("mililitros", "").strip()
    if unidad_empaque == "jarabe":
        mililitros = _parse_decimal(mililitros_texto, "mililitros")
        if mililitros == 0:
            raise ValueError("Los mililitros del jarabe deben ser mayores que cero.")
    else:
        mililitros = None
        if mililitros_texto:
            raise ValueError("Los mililitros solo aplican para la unidad de empaque jarabe.")

    nombres_componentes = form.getlist("componente_nombre")
    concentraciones = form.getlist("componente_concentracion")
    componentes = []
    for nombre, concentracion in zip(nombres_componentes, concentraciones):
        nombre = nombre.strip()
        concentracion = concentracion.strip()
        if nombre or concentracion:
            if not nombre or not concentracion:
                raise ValueError("Completa el nombre y la concentración de cada componente activo.")
            componentes.append((nombre, concentracion))

    return {
        "codigo_barras": codigo_barras,
        "registro_invima": registro_invima,
        "fecha_vencimiento": fecha_vencimiento,
        "stock": stock,
        "precio_unitario": precio_unitario,
        "unidad_empaque": unidad_empaque,
        "mililitros": mililitros,
        "componentes": componentes,
        **values,
    }


@inventario_bp.get("/")
def lista():
    with get_connection() as connection:
        with connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT m.*, l.codigo_lote, l.fecha_vencimiento,
                           l.stock AS stock_lote, st.stock_total,
                           COALESCE(
                               ARRAY_AGG(c.nombre || ' (' || c.concentracion || ')')
                               FILTER (WHERE c.id IS NOT NULL),
                               ARRAY[]::text[]
                           ) AS componentes
                    FROM medicamentos AS m
                    JOIN lotes_medicamento AS l ON l.medicamento_id = m.id
                    JOIN (
                        SELECT medicamento_id, SUM(stock)::INTEGER AS stock_total
                        FROM lotes_medicamento
                        GROUP BY medicamento_id
                    ) AS st ON st.medicamento_id = m.id
                    LEFT JOIN componentes_activos AS c ON c.medicamento_id = m.id
                    GROUP BY m.id, l.id, st.stock_total
                    ORDER BY m.nombre, l.fecha_vencimiento, l.codigo_lote
                    """
                )
                medicamentos = cursor.fetchall()
    return render_template("inventario/lista.html", medicamentos=medicamentos)


@inventario_bp.route("/nuevo", methods=["GET", "POST"])
def nuevo():
    if request.method == "GET":
        return render_template("inventario/formulario.html", form=request.form)

    try:
        medicamento = _form_values(request.form)
    except ValueError as error:
        flash(str(error), "error")
        return render_template("inventario/formulario.html", form=request.form), 400

    try:
        with get_connection() as connection:
            with connection:
                with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute(
                        "SELECT * FROM medicamentos WHERE codigo_barras = %s FOR UPDATE",
                        (medicamento["codigo_barras"],),
                    )
                    existente = cursor.fetchone()
                    if existente:
                        campos_producto = (
                            "nombre",
                            "registro_invima",
                            "presentacion",
                            "unidad_empaque",
                            "mililitros",
                            "precio_unitario",
                            "laboratorio",
                            "empresa_proveedora",
                        )
                        if any(
                            existente[campo] != medicamento[campo]
                            for campo in campos_producto
                        ):
                            raise ValueError(
                                "Ese código de barras ya identifica un medicamento con datos "
                                "distintos. Revisa la información antes de agregar el lote."
                            )
                        cursor.execute(
                            """
                            SELECT nombre, concentracion
                            FROM componentes_activos
                            WHERE medicamento_id = %s
                            """,
                            (existente["id"],),
                        )
                        componentes_existentes = sorted(
                            (row["nombre"], row["concentracion"])
                            for row in cursor.fetchall()
                        )
                        if componentes_existentes != sorted(medicamento["componentes"]):
                            raise ValueError(
                                "Ese código de barras ya tiene otros componentes activos registrados."
                            )
                        medicamento_id = existente["id"]
                    else:
                        cursor.execute(
                            """
                            INSERT INTO medicamentos (
                                codigo_barras, nombre, registro_invima, presentacion,
                                unidad_empaque, mililitros, precio_unitario, laboratorio,
                                empresa_proveedora
                            ) VALUES (
                                %(codigo_barras)s, %(nombre)s, %(registro_invima)s,
                                %(presentacion)s, %(unidad_empaque)s, %(mililitros)s,
                                %(precio_unitario)s, %(laboratorio)s, %(empresa_proveedora)s
                            ) RETURNING id
                            """,
                            medicamento,
                        )
                        medicamento_id = cursor.fetchone()["id"]
                        if medicamento["componentes"]:
                            cursor.executemany(
                                """
                                INSERT INTO componentes_activos
                                    (medicamento_id, nombre, concentracion)
                                VALUES (%s, %s, %s)
                                """,
                                [
                                    (medicamento_id, nombre, concentracion)
                                    for nombre, concentracion in medicamento["componentes"]
                                ],
                            )

                    cursor.execute(
                        """
                        INSERT INTO lotes_medicamento
                            (medicamento_id, codigo_lote, fecha_vencimiento, stock)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (
                            medicamento_id,
                            medicamento["lote"],
                            medicamento["fecha_vencimiento"],
                            medicamento["stock"],
                        ),
                    )
    except ValueError as error:
        flash(str(error), "error")
        return render_template("inventario/formulario.html", form=request.form), 400
    except psycopg2.errors.UniqueViolation:
        flash("Ya existe ese lote para el medicamento registrado.", "error")
        return render_template("inventario/formulario.html", form=request.form), 409

    flash("Medicamento registrado en el inventario.", "success")
    return redirect(url_for("inventario.lista"))

