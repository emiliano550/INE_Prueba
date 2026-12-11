-- Ejercicio 2. Esquema dictamen (lotes, dictámenes con historial y rechazos).
-- Ejecutar: psql -v ON_ERROR_STOP=1 -h localhost -U examen -d examen -f sql/esquema_dictamen.sql
-- Es re-ejecutable y no duplica el catálogo.

CREATE SCHEMA IF NOT EXISTS dictamen;

CREATE TABLE IF NOT EXISTS dictamen.cat_resolucion (
    id          smallint PRIMARY KEY CHECK (id IN (1, 2, 3)),
    descripcion text NOT NULL UNIQUE
);
INSERT INTO dictamen.cat_resolucion (id, descripcion)
VALUES (1, 'NO CAMBIAR'), (2, 'CAMBIAR'), (3, 'VERIFICAR')
ON CONFLICT DO NOTHING;

-- Un lote por archivo y una hora de corte por lote.
CREATE TABLE IF NOT EXISTS dictamen.lote (
    id              serial PRIMARY KEY,
    archivo         text    NOT NULL UNIQUE,
    hora            char(4) NOT NULL UNIQUE CHECK (hora ~ '^[0-9]{4}$'),
    cartografo      char(3) NOT NULL CHECK (cartografo ~ '^C[0-9]{2}$'),
    total_declarado bigint  NOT NULL CHECK (total_declarado >= 0),
    total_leido     integer NOT NULL CHECK (total_leido >= 0),
    validos         integer NOT NULL CHECK (validos >= 0),
    rechazados      integer NOT NULL CHECK (rechazados >= 0),
    estado          text    NOT NULL CHECK (estado IN ('COMPLETO', 'INCOMPLETO')),
    fecha_carga     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT ck_lote_conteos CHECK (total_leido = validos + rechazados)
);

-- Historial: una fila por fila válida de cada lote; nunca se sobrescribe.
-- La llave de la manzana se valida contra public.dif_conf_mza en el ETL (V1);
-- no se declara FK porque dif_conf_mza no tiene restricción UNIQUE sobre la llave.
CREATE TABLE IF NOT EXISTS dictamen.dictamen (
    id             bigserial PRIMARY KEY,
    lote_id        integer  NOT NULL REFERENCES dictamen.lote (id) ON DELETE CASCADE,
    entidad        smallint NOT NULL,
    distrito       smallint NOT NULL,
    seccion        integer  NOT NULL,
    localidad      integer  NOT NULL,
    manzana        integer  NOT NULL,
    resolucion     smallint NOT NULL REFERENCES dictamen.cat_resolucion (id),
    tipo_cambio    char(1)  CHECK (tipo_cambio IN ('T', 'P')),
    cartografo     text,
    fecha_hora     timestamp,
    fecha_hora_txt text,
    observaciones  text,
    numero_linea   integer  NOT NULL CHECK (numero_linea >= 3),
    CONSTRAINT ck_dictamen_tipo_cambio CHECK ((resolucion = 2) = (tipo_cambio IS NOT NULL)),
    CONSTRAINT uq_dictamen_lote_manzana
        UNIQUE (lote_id, entidad, distrito, seccion, localidad, manzana)
);
CREATE INDEX IF NOT EXISTS ix_dictamen_llave
    ON dictamen.dictamen (entidad, distrito, seccion, localidad, manzana);

-- Códigos V1-V3 del examen más dos códigos propios para casos fuera del formato.
CREATE TABLE IF NOT EXISTS dictamen.rechazo (
    id           bigserial PRIMARY KEY,
    lote_id      integer NOT NULL REFERENCES dictamen.lote (id) ON DELETE CASCADE,
    numero_linea integer NOT NULL CHECK (numero_linea >= 3),
    motivo       text    NOT NULL CHECK (motivo IN (
                     'LLAVE_INEXISTENTE', 'RESOLUCION_INVALIDA',
                     'TIPO_CAMBIO_INCONSISTENTE', 'NUM_CAMPOS_INVALIDO',
                     'MANZANA_DUPLICADA')),
    linea_cruda  text    NOT NULL,
    CONSTRAINT uq_rechazo_lote_linea UNIQUE (lote_id, numero_linea)
);
