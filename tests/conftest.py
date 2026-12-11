"""Fixtures: base de datos aparte (examen_test) para no alterar la base examen.

Usa las mismas variables PG* que el resto de la solución. La base de pruebas
se crea desde cero en cada sesión con un universo mínimo y el esquema dictamen.
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

RAIZ = Path(__file__).resolve().parent.parent
BD_PRUEBA = os.environ.get("PGDATABASE_TEST", "examen_test")

# Universo mínimo: (entidad, distrito, seccion, localidad, manzana)
UNIVERSO = [
    (8, 1, 100, 1, 1),
    (8, 1, 100, 1, 2),
    (8, 1, 100, 1, 3),
    (8, 2, 200, 1, 1),
]

ENCABEZADO = (
    "ENTIDAD|DISTRITO|SECCION|LOCALIDAD|MANZANA|RESOLUCION|TIPO_CAMBIO|"
    "CARTOGRAFO|FECHA_HORA|OBSERVACIONES"
)


@pytest.fixture(scope="session")
def conn():
    try:
        from dotenv import load_dotenv

        load_dotenv(RAIZ / ".env")
    except ImportError:
        pass
    with psycopg.connect(autocommit=True) as admin:
        admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                sql.Identifier(BD_PRUEBA)
            )
        )
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(BD_PRUEBA)))

    with psycopg.connect(dbname=BD_PRUEBA, autocommit=True) as c:
        c.execute(
            """CREATE TABLE public.dif_conf_mza (
                   id serial PRIMARY KEY, entidad smallint, distrito smallint,
                   seccion integer, localidad integer, manzana integer,
                   max_dist text)"""
        )
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO public.dif_conf_mza (entidad, distrito, seccion,"
                " localidad, manzana, max_dist) VALUES (%s, %s, %s, %s, %s, '1.0')",
                UNIVERSO,
            )
        c.execute((RAIZ / "sql" / "esquema_dictamen.sql").read_text(encoding="utf-8"))
        yield c


@pytest.fixture()
def bd_limpia(conn):
    conn.execute("TRUNCATE dictamen.lote RESTART IDENTITY CASCADE")
    return conn


def escribir_lote(
    carpeta: Path,
    nombre: str,
    filas: list[str],
    total: int | None = None,
    encabezado: str = ENCABEZADO,
) -> Path:
    """Escribe un lote en Latin-1 con CRLF, como los insumos reales."""
    total = len([f for f in filas if f.strip()]) if total is None else total
    texto = "\r\n".join([str(total), encabezado, *filas]) + "\r\n"
    ruta = carpeta / nombre
    ruta.write_bytes(texto.encode("latin-1"))
    return ruta
