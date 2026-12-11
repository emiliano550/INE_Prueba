"""API REST del seguimiento de dictámenes cartográficos (FastAPI).

Ejecutar desde la raíz del repositorio:
    uvicorn api.main:app --port 8000

Todas las consultas son parametrizadas: ningún valor de la petición se
concatena en el texto SQL. La página web (carpeta ``web/``) se sirve en ``/``.
"""

from __future__ import annotations

import json
import math
import re
from contextlib import asynccontextmanager
from fractions import Fraction
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool
from starlette.exceptions import HTTPException

load_dotenv()

# Conninfo vacío: libpq toma PGHOST, PGPORT, PGDATABASE, PGUSER y PGPASSWORD.
pool = ConnectionPool("", min_size=1, max_size=5, open=False)


@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    pool.open()
    yield
    pool.close()


app = FastAPI(title="Seguimiento de dictámenes cartográficos", lifespan=ciclo_de_vida)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"])

RESOLUCIONES = {1: "NO CAMBIAR", 2: "CAMBIAR", 3: "VERIFICAR"}
PATRON_HORA = re.compile(r"[0-9]{4}")
PATRON_SECCION = re.compile(r"[0-9]{1,9}")

# Dictamen vigente por manzana hasta la hora indicada ("último dictamen gana").
CTE_VIGENTE = """
WITH vig AS (
    SELECT DISTINCT ON (d.entidad, d.distrito, d.seccion, d.localidad, d.manzana)
           d.entidad, d.distrito, d.seccion, d.localidad, d.manzana,
           d.resolucion, d.tipo_cambio, d.observaciones
    FROM dictamen.dictamen d
    JOIN dictamen.lote l ON l.id = d.lote_id
    WHERE l.hora <= %(hasta)s
    ORDER BY d.entidad, d.distrito, d.seccion, d.localidad, d.manzana, l.hora DESC
)
"""

SQL_AVANCE = (
    CTE_VIGENTE
    + """
SELECT COUNT(*) AS universo,
       COUNT(v.resolucion) AS dictaminadas,
       COUNT(*) FILTER (WHERE v.resolucion = 1),
       COUNT(*) FILTER (WHERE v.resolucion = 2),
       COUNT(*) FILTER (WHERE v.resolucion = 3)
FROM public.dif_conf_mza u
LEFT JOIN vig v USING (entidad, distrito, seccion, localidad, manzana)
"""
)

SQL_SECCIONES = (
    CTE_VIGENTE
    + """
SELECT p.distrito, p.seccion, COUNT(*) AS universo,
       COUNT(v.resolucion) AS dictaminadas,
       ST_AsGeoJSON(ST_Centroid(ST_Collect(p.geom_bged)), 7) AS punto
FROM public.v_par_manzana p
LEFT JOIN vig v USING (entidad, distrito, seccion, localidad, manzana)
GROUP BY p.distrito, p.seccion
ORDER BY p.distrito, p.seccion
"""
)

# Una consulta fija por capa (lista blanca): el valor de "capa" nunca va al SQL.
SQL_MANZANAS = {
    capa: CTE_VIGENTE
    + f"""
SELECT p.entidad, p.distrito, p.seccion, p.localidad, p.manzana,
       p.max_dist_m, ROUND(p.area_discrepancia_m2::numeric, 2),
       v.resolucion, v.tipo_cambio, v.observaciones,
       ST_AsGeoJSON({columna}, 7)
FROM public.v_par_manzana p
LEFT JOIN vig v USING (entidad, distrito, seccion, localidad, manzana)
WHERE {columna} IS NOT NULL
  AND (%(seccion)s::integer IS NULL OR p.seccion = %(seccion)s::integer)
ORDER BY p.entidad, p.distrito, p.seccion, p.localidad, p.manzana
"""
    for capa, columna in {"bged": "p.geom_bged", "ref": "p.geom_ref"}.items()
}

SQL_SERIE = """
SELECT l.hora,
       (SELECT COUNT(DISTINCT (d.entidad, d.distrito, d.seccion, d.localidad,
                               d.manzana))
        FROM dictamen.dictamen d
        JOIN dictamen.lote l2 ON l2.id = d.lote_id
        WHERE l2.hora <= l.hora) AS dictaminadas,
       (SELECT COUNT(*) FROM public.dif_conf_mza) AS universo
FROM dictamen.lote l
WHERE l.hora <= %(hasta)s
ORDER BY l.hora
"""


class ErrorPeticion(HTTPException):
    def __init__(self, mensaje: str) -> None:
        super().__init__(status_code=400, detail=mensaje)


@app.exception_handler(HTTPException)
async def manejar_http(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def manejar_validacion(_: Request, exc: RequestValidationError) -> JSONResponse:
    campos = ", ".join(str(e["loc"][-1]) for e in exc.errors())
    return JSONResponse({"error": f"parámetros inválidos: {campos}"}, status_code=422)


# ---------------------------------------------------------------- utilidades
def consultar(sql: str, params: dict | None = None) -> list[tuple]:
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def pct_1(parte: int, total: int) -> float:
    """100*parte/total redondeado a 1 decimal, mitad hacia arriba (exacto)."""
    if total == 0:
        return 0.0
    valor = Fraction(100 * parte, total)
    return math.floor(valor * 10 + Fraction(1, 2)) / 10


def clase(parte: int, total: int) -> str:
    """Clase de sección con el porcentaje sin redondear (aritmética entera)."""
    if parte == 0 or total == 0:
        return "gris"
    if 100 * parte < 30 * total:
        return "rojo"
    if 100 * parte < 70 * total:
        return "amarillo"
    return "verde"


def validar_hasta(hasta: str) -> str:
    if not PATRON_HORA.fullmatch(hasta):
        raise ErrorPeticion("'hasta' debe tener el formato HHMM")
    if not consultar("SELECT 1 FROM dictamen.lote WHERE hora = %s", (hasta,)):
        raise ErrorPeticion(f"no existe un lote cargado con hora {hasta}")
    return hasta


def numero(valor) -> float | None:
    return None if valor is None else float(valor)


def coleccion(features: list[dict]) -> dict:
    return {"type": "FeatureCollection", "features": features}


# ---------------------------------------------------------------- endpoints
@app.get("/api/lotes")
def lotes() -> list[dict]:
    filas = consultar(
        "SELECT archivo, hora, cartografo, total_declarado, total_leido, validos,"
        " rechazados, estado FROM dictamen.lote ORDER BY hora"
    )
    campos = (
        "archivo",
        "hora",
        "cartografo",
        "total_declarado",
        "total_leido",
        "validos",
        "rechazados",
        "estado",
    )
    return [dict(zip(campos, fila, strict=True)) for fila in filas]


@app.get("/api/avance")
def avance(hasta: str = Query(...)) -> dict:
    hasta = validar_hasta(hasta)
    universo, dictaminadas, no_cambiar, cambiar, verificar = consultar(
        SQL_AVANCE, {"hasta": hasta}
    )[0]
    return {
        "hasta": hasta,
        "universo": universo,
        "dictaminadas": dictaminadas,
        "pct_avance": pct_1(dictaminadas, universo),
        "por_resolucion": {
            "NO CAMBIAR": no_cambiar,
            "CAMBIAR": cambiar,
            "VERIFICAR": verificar,
        },
    }


@app.get("/api/secciones")
def secciones(hasta: str = Query(...)) -> dict:
    hasta = validar_hasta(hasta)
    features = []
    for distrito, seccion, universo, dictaminadas, punto in consultar(
        SQL_SECCIONES, {"hasta": hasta}
    ):
        if punto is None:  # sección sin geometrías BGED
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(punto),
                "properties": {
                    "distrito": distrito,
                    "seccion": seccion,
                    "universo": universo,
                    "dictaminadas": dictaminadas,
                    "pct_avance": pct_1(dictaminadas, universo),
                    "clase": clase(dictaminadas, universo),
                },
            }
        )
    return coleccion(features)


@app.get("/api/manzanas")
def manzanas(
    capa: str = Query(...), hasta: str = Query(...), seccion: str | None = None
) -> dict:
    if capa not in SQL_MANZANAS:
        raise ErrorPeticion("'capa' debe ser 'bged' o 'ref'")
    if seccion is not None and not PATRON_SECCION.fullmatch(seccion):
        raise ErrorPeticion("'seccion' debe ser un entero")
    hasta = validar_hasta(hasta)
    params = {"hasta": hasta, "seccion": int(seccion) if seccion else None}
    features = []
    for fila in consultar(SQL_MANZANAS[capa], params):
        (ent, dto, sec, loc, mza, max_dist, area, res, tipo, obs, geom) = fila
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(geom),
                "properties": {
                    "entidad": ent,
                    "distrito": dto,
                    "seccion": sec,
                    "localidad": loc,
                    "manzana": mza,
                    "max_dist": numero(max_dist),
                    "area_discrepancia_m2": numero(area),
                    "resolucion": RESOLUCIONES.get(res),
                    "tipo_cambio": tipo,
                    "observaciones": obs,
                },
            }
        )
    return coleccion(features)


@app.get("/api/serie")
def serie(hasta: str = Query(...)) -> list[dict]:
    """Extra para la gráfica: % de avance acumulado por lote hasta ``hasta``."""
    hasta = validar_hasta(hasta)
    return [
        {"hora": hora, "dictaminadas": dic, "pct_avance": pct_1(dic, universo)}
        for hora, dic, universo in consultar(SQL_SERIE, {"hasta": hasta})
    ]


# La página web se sirve desde el mismo origen (después de las rutas /api).
app.mount(
    "/",
    StaticFiles(directory=Path(__file__).resolve().parent.parent / "web", html=True),
    name="web",
)
