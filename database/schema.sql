CREATE TABLE IF NOT EXISTS medicamentos (
    id BIGSERIAL PRIMARY KEY,
    codigo_barras VARCHAR(64) NOT NULL UNIQUE CHECK (BTRIM(codigo_barras) <> ''),
    nombre VARCHAR(180) NOT NULL CHECK (BTRIM(nombre) <> ''),
    registro_invima VARCHAR(120) NOT NULL CHECK (BTRIM(registro_invima) <> ''),
    presentacion VARCHAR(180) NOT NULL CHECK (BTRIM(presentacion) <> ''),
    unidad_empaque VARCHAR(20) NOT NULL CHECK (unidad_empaque IN ('caja', 'paquete', 'jarabe')),
    mililitros NUMERIC(10, 2),
    precio_unitario NUMERIC(14, 2) NOT NULL CHECK (precio_unitario >= 0),
    laboratorio VARCHAR(180) NOT NULL CHECK (BTRIM(laboratorio) <> ''),
    empresa_proveedora VARCHAR(180) NOT NULL CHECK (BTRIM(empresa_proveedora) <> ''),
    activo BOOLEAN NOT NULL DEFAULT TRUE,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (mililitros IS NULL OR mililitros > 0),
    CHECK (
        (unidad_empaque = 'jarabe' AND mililitros IS NOT NULL)
        OR (unidad_empaque <> 'jarabe' AND mililitros IS NULL)
    )
);

ALTER TABLE medicamentos
    ADD COLUMN IF NOT EXISTS activo BOOLEAN NOT NULL DEFAULT TRUE;

CREATE TABLE IF NOT EXISTS lotes_medicamento (
    id BIGSERIAL PRIMARY KEY,
    medicamento_id BIGINT NOT NULL REFERENCES medicamentos(id) ON DELETE CASCADE,
    codigo_lote VARCHAR(80) NOT NULL CHECK (BTRIM(codigo_lote) <> ''),
    fecha_vencimiento DATE NOT NULL,
    stock INTEGER NOT NULL CHECK (stock >= 0),
    UNIQUE (medicamento_id, codigo_lote)
);

CREATE TABLE IF NOT EXISTS componentes_activos (
    id BIGSERIAL PRIMARY KEY,
    medicamento_id BIGINT NOT NULL REFERENCES medicamentos(id) ON DELETE CASCADE,
    nombre VARCHAR(180) NOT NULL CHECK (BTRIM(nombre) <> ''),
    concentracion VARCHAR(100) NOT NULL CHECK (BTRIM(concentracion) <> '')
);

CREATE TABLE IF NOT EXISTS ventas (
    id BIGSERIAL PRIMARY KEY,
    fecha TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    subtotal NUMERIC(14, 2) NOT NULL CHECK (subtotal >= 0),
    total NUMERIC(14, 2) NOT NULL CHECK (total >= 0)
);

CREATE TABLE IF NOT EXISTS ventas_archivadas (
    venta_id BIGINT PRIMARY KEY,
    archivo VARCHAR(255) NOT NULL CHECK (BTRIM(archivo) <> ''),
    fecha_venta TIMESTAMPTZ NOT NULL,
    archivada_en TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    restaurada_en TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_ventas_archivadas_fecha
    ON ventas_archivadas (fecha_venta);

CREATE TABLE IF NOT EXISTS detalle_ventas (
    id BIGSERIAL PRIMARY KEY,
    venta_id BIGINT NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    medicamento_id BIGINT NOT NULL REFERENCES medicamentos(id),
    lote_id BIGINT NOT NULL REFERENCES lotes_medicamento(id),
    nombre_producto VARCHAR(180) NOT NULL,
    codigo_barras VARCHAR(64) NOT NULL,
    lote VARCHAR(80) NOT NULL,
    cantidad INTEGER NOT NULL CHECK (cantidad > 0),
    precio_unitario NUMERIC(14, 2) NOT NULL CHECK (precio_unitario >= 0),
    total_linea NUMERIC(14, 2) NOT NULL CHECK (total_linea >= 0)
);

CREATE TABLE IF NOT EXISTS devoluciones (
    id BIGSERIAL PRIMARY KEY,
    venta_id BIGINT NOT NULL REFERENCES ventas(id),
    fecha TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    subtotal NUMERIC(14, 2) NOT NULL CHECK (subtotal >= 0),
    total NUMERIC(14, 2) NOT NULL CHECK (total >= 0)
);

CREATE TABLE IF NOT EXISTS detalle_devoluciones (
    id BIGSERIAL PRIMARY KEY,
    devolucion_id BIGINT NOT NULL REFERENCES devoluciones(id) ON DELETE CASCADE,
    detalle_venta_id BIGINT NOT NULL REFERENCES detalle_ventas(id),
    cantidad INTEGER NOT NULL CHECK (cantidad > 0),
    precio_unitario NUMERIC(14, 2) NOT NULL CHECK (precio_unitario >= 0),
    total_linea NUMERIC(14, 2) NOT NULL CHECK (total_linea >= 0),
    UNIQUE (devolucion_id, detalle_venta_id)
);

CREATE INDEX IF NOT EXISTS idx_medicamentos_vencimiento
    ON lotes_medicamento (fecha_vencimiento);
CREATE INDEX IF NOT EXISTS idx_ventas_fecha
    ON ventas (fecha, id);
CREATE INDEX IF NOT EXISTS idx_detalle_ventas_venta
    ON detalle_ventas (venta_id);
CREATE INDEX IF NOT EXISTS idx_detalle_devoluciones_venta
    ON detalle_devoluciones (detalle_venta_id);

