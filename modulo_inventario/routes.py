import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

import psycopg2
from flask import abort, flash, redirect, render_template, request, url_for
from psycopg2.extras import RealDictCursor
from werkzeug.datastructures import MultiDict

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


def _general_values(form):
    codigo_barras = form.get("codigo_barras", "").strip()
    registro_invima = form.get("registro_invima", "").strip()
    if not codigo_barras:
        raise ValueError("El código de barras es obligatorio.")
    if not registro_invima:
        raise ValueError("El registro sanitario INVIMA es obligatorio.")

    required_fields = {
        "nombre": "el nombre del medicamento",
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
        "precio_unitario": precio_unitario,
        "unidad_empaque": unidad_empaque,
        "mililitros": mililitros,
        "componentes": componentes,
        **values,
    }


def _form_values(form):
    medicamento = _general_values(form)
    lote = form.get("lote", "").strip()
    if not lote:
        raise ValueError("El lote es obligatorio.")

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

    return {
        **medicamento,
        "lote": lote,
        "fecha_vencimiento": fecha_vencimiento,
        "stock": stock,
    }


def _normalizar_busqueda(texto):
    descompuesto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(
        caracter
        for caracter in descompuesto
        if unicodedata.category(caracter) != "Mn"
    )


@inventario_bp.get("/")
def lista():
    busqueda = request.args.get("q", "").strip()
    with get_connection() as connection:
        with connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT m.*, COALESCE(st.stock_total, 0) AS stock_total,
                           COALESCE(
                               ARRAY_AGG(c.nombre || ' (' || c.concentracion || ')')
                               FILTER (WHERE c.id IS NOT NULL),
                               ARRAY[]::text[]
                           ) AS componentes
                    FROM medicamentos AS m
                    LEFT JOIN (
                        SELECT medicamento_id, SUM(stock)::INTEGER AS stock_total
                        FROM lotes_medicamento
                        GROUP BY medicamento_id
                    ) AS st ON st.medicamento_id = m.id
                    LEFT JOIN componentes_activos AS c ON c.medicamento_id = m.id
                    GROUP BY m.id, st.stock_total
                    ORDER BY m.nombre, m.id
                    """
                )
                medicamentos = [dict(row) for row in cursor.fetchall()]
                for medicamento in medicamentos:
                    medicamento["lotes"] = []
                medicamento_ids = [medicamento["id"] for medicamento in medicamentos]

                if medicamento_ids:
                    cursor.execute(
                        """
                        SELECT id, medicamento_id, codigo_lote, fecha_vencimiento, stock
                        FROM lotes_medicamento
                        WHERE medicamento_id = ANY(%s)
                        ORDER BY fecha_vencimiento, codigo_lote, id
                        """,
                        (medicamento_ids,),
                    )
                    medicamentos_por_id = {
                        medicamento["id"]: medicamento
                        for medicamento in medicamentos
                    }
                    for lote in cursor.fetchall():
                        medicamentos_por_id[lote["medicamento_id"]]["lotes"].append(
                            dict(lote)
                        )

    if busqueda:
        consulta = _normalizar_busqueda(busqueda)
        medicamentos = [
            medicamento
            for medicamento in medicamentos
            if consulta in _normalizar_busqueda(medicamento["nombre"])
        ]

    return render_template(
        "inventario/lista.html",
        medicamentos=medicamentos,
        busqueda=busqueda,
    )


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
                        if not existente["activo"]:
                            raise ValueError(
                                "El medicamento está inactivo. Actívalo antes de agregar un lote."
                            )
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


@inventario_bp.route("/<int:medicamento_id>/editar", methods=["GET", "POST"])
def editar(medicamento_id):
    busqueda = request.values.get("q", "").strip()
    if request.method == "GET":
        with get_connection() as connection:
            with connection:
                with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute(
                        "SELECT * FROM medicamentos WHERE id = %s",
                        (medicamento_id,),
                    )
                    medicamento = cursor.fetchone()
                    if not medicamento:
                        flash("No se encontró el medicamento.", "error")
                        return redirect(url_for("inventario.lista"))
                    cursor.execute(
                        """
                        SELECT nombre, concentracion
                        FROM componentes_activos
                        WHERE medicamento_id = %s
                        ORDER BY id
                        """,
                        (medicamento_id,),
                    )
                    componentes = cursor.fetchall()

        campos = (
            "codigo_barras",
            "nombre",
            "registro_invima",
            "presentacion",
            "unidad_empaque",
            "mililitros",
            "precio_unitario",
            "laboratorio",
            "empresa_proveedora",
        )
        form = MultiDict(
            {
                campo: "" if medicamento[campo] is None else str(medicamento[campo])
                for campo in campos
            }
        )
        form.setlist(
            "componente_nombre",
            [componente["nombre"] for componente in componentes],
        )
        form.setlist(
            "componente_concentracion",
            [componente["concentracion"] for componente in componentes],
        )
        return render_template(
            "inventario/formulario.html",
            form=form,
            editando=True,
            medicamento_id=medicamento_id,
            busqueda=busqueda,
        )

    try:
        medicamento = _general_values(request.form)
    except ValueError as error:
        flash(str(error), "error")
        return render_template(
            "inventario/formulario.html",
            form=request.form,
            editando=True,
            medicamento_id=medicamento_id,
            busqueda=busqueda,
        ), 400

    try:
        with get_connection() as connection:
            with connection:
                with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                    cursor.execute(
                        "SELECT id FROM medicamentos WHERE id = %s FOR UPDATE",
                        (medicamento_id,),
                    )
                    if not cursor.fetchone():
                        raise ValueError("No se encontró el medicamento que deseas editar.")

                    cursor.execute(
                        """
                        SELECT id FROM medicamentos
                        WHERE codigo_barras = %s AND id <> %s
                        """,
                        (medicamento["codigo_barras"], medicamento_id),
                    )
                    if cursor.fetchone():
                        raise ValueError(
                            "Ese código de barras ya pertenece a otro medicamento."
                        )

                    cursor.execute(
                        """
                        UPDATE medicamentos
                        SET codigo_barras = %(codigo_barras)s,
                            nombre = %(nombre)s,
                            registro_invima = %(registro_invima)s,
                            presentacion = %(presentacion)s,
                            unidad_empaque = %(unidad_empaque)s,
                            mililitros = %(mililitros)s,
                            precio_unitario = %(precio_unitario)s,
                            laboratorio = %(laboratorio)s,
                            empresa_proveedora = %(empresa_proveedora)s
                        WHERE id = %(id)s
                        """,
                        {**medicamento, "id": medicamento_id},
                    )
                    cursor.execute(
                        "DELETE FROM componentes_activos WHERE medicamento_id = %s",
                        (medicamento_id,),
                    )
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
    except ValueError as error:
        flash(str(error), "error")
        return render_template(
            "inventario/formulario.html",
            form=request.form,
            editando=True,
            medicamento_id=medicamento_id,
            busqueda=busqueda,
        ), 400
    except psycopg2.errors.UniqueViolation:
        flash("Ese código de barras ya pertenece a otro medicamento.", "error")
        return render_template(
            "inventario/formulario.html",
            form=request.form,
            editando=True,
            medicamento_id=medicamento_id,
            busqueda=busqueda,
        ), 409

    flash("Datos generales del medicamento actualizados.", "success")
    return redirect(url_for("inventario.lista", q=busqueda or None))


def _cambiar_estado(medicamento_id, activo):
    with get_connection() as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE medicamentos SET activo = %s WHERE id = %s RETURNING id",
                    (activo, medicamento_id),
                )
                actualizado = cursor.fetchone()

    if not actualizado:
        flash("No se encontró el medicamento.", "error")
    elif activo:
        flash("Medicamento activado. Se conservaron sus lotes y existencias.", "success")
    else:
        flash("Medicamento inactivado. Se conservaron sus lotes y existencias.", "success")

    busqueda = request.form.get("q", "").strip()
    return redirect(url_for("inventario.lista", q=busqueda or None))


@inventario_bp.post("/<int:medicamento_id>/inactivar")
def inactivar(medicamento_id):
    return _cambiar_estado(medicamento_id, False)


@inventario_bp.post("/<int:medicamento_id>/activar")
def activar(medicamento_id):
    return _cambiar_estado(medicamento_id, True)


@inventario_bp.route("/lotes/<int:lote_id>/stock", methods=["GET", "POST"])
def actualizar_stock(lote_id):
    busqueda = request.values.get("q", "").strip()
    nuevo_stock = None
    error = None

    if request.method == "POST":
        stock_texto = request.form.get("stock", "").strip()
        try:
            nuevo_stock = int(stock_texto)
        except ValueError:
            error = "El stock debe ser un entero entre 0 y 2.147.483.647."
        else:
            if nuevo_stock < 0 or nuevo_stock > 2147483647:
                error = "El stock debe ser un entero entre 0 y 2.147.483.647."

    with get_connection() as connection:
        with connection:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(
                    """
                    SELECT l.id, l.medicamento_id, l.codigo_lote,
                           l.fecha_vencimiento, l.stock, m.nombre,
                           m.codigo_barras
                    FROM lotes_medicamento AS l
                    JOIN medicamentos AS m ON m.id = l.medicamento_id
                    WHERE l.id = %s
                    FOR UPDATE OF l
                    """,
                    (lote_id,),
                )
                lote = cursor.fetchone()
                if not lote:
                    abort(404)

                if request.method == "POST" and error is None:
                    cursor.execute(
                        "UPDATE lotes_medicamento SET stock = %s WHERE id = %s",
                        (nuevo_stock, lote_id),
                    )

    if request.method == "POST" and error is None:
        flash("Existencia actualizada para el lote.", "success")
        return redirect(url_for("inventario.lista", q=busqueda or None))

    return render_template(
        "inventario/ajustar_stock.html",
        lote=lote,
        stock=nuevo_stock if nuevo_stock is not None else lote["stock"],
        error=error,
        busqueda=busqueda,
    ), 400 if error else 200

