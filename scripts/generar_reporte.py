"""Genera REPORTE.md ejecutando las consultas de la solución sobre la base.

Uso (desde la raíz, después de cargar el ETL):
    python -m scripts.generar_reporte

Ejecuta Q1-Q4 tal como están en sql/consultas_postgis.sql, cuenta los
rechazos por motivo y calcula el avance final con la misma consulta y el
mismo redondeo que usa la API (/api/avance del último lote).
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from api.main import SQL_AVANCE, pct_1

RAIZ = Path(__file__).resolve().parent.parent
SQL_RECHAZOS = """SELECT motivo, COUNT(*) AS filas
FROM dictamen.rechazo
GROUP BY motivo
ORDER BY motivo;"""
SQL_ULTIMO = "SELECT max(hora) FROM dictamen.lote;"


def bloques_consultas() -> list[tuple[str, list[str]]]:
    """Separa Q1..Q4 de consultas_postgis.sql (cada una puede tener 2 SELECT)."""
    texto = (RAIZ / "sql" / "consultas_postgis.sql").read_text(encoding="utf-8")
    partes = re.split(r"^-- (Q\d)\s*$", texto, flags=re.MULTILINE)
    bloques = []
    for i in range(1, len(partes), 2):
        sentencias = [s.strip() + ";" for s in partes[i + 1].split(";") if s.strip()]
        bloques.append((partes[i], sentencias))
    return bloques


def tabla_md(columnas: list[str], filas: list[tuple]) -> str:
    lineas = [
        "| " + " | ".join(columnas) + " |",
        "|" + "|".join("---" for _ in columnas) + "|",
    ]
    lineas += ["| " + " | ".join(str(v) for v in fila) + " |" for fila in filas]
    return "\n".join(lineas)


def ejecutar(cur, sentencia: str, params=None) -> str:
    cur.execute(sentencia, params)
    columnas = [d.name for d in cur.description]
    return tabla_md(columnas, cur.fetchall())


def main() -> None:
    load_dotenv(RAIZ / ".env")
    salida = [
        "# Reporte de resultados",
        "",
        f"Generado con `python -m scripts.generar_reporte` el "
        f"{datetime.now():%Y-%m-%d %H:%M}, sobre la base `examen` después de "
        "ejecutar `sql/consultas_postgis.sql`, `sql/esquema_dictamen.sql` y el ETL "
        "(`python -m etl.cargar_lotes <lotes_dictamen.zip>`).",
        "",
        "## 1. Consultas del ejercicio 1",
        "",
    ]
    with psycopg.connect() as conn, conn.cursor() as cur:
        for nombre, sentencias in bloques_consultas():
            salida += [f"### {nombre}", ""]
            for sentencia in sentencias:
                salida += ["```sql", sentencia, "```", "", ejecutar(cur, sentencia), ""]

        salida += ["## 2. Filas rechazadas por motivo", "", "```sql", SQL_RECHAZOS]
        salida += ["```", "", ejecutar(cur, SQL_RECHAZOS)]
        cur.execute("SELECT count(*) FROM dictamen.rechazo")
        salida += ["", f"Total de filas rechazadas: **{cur.fetchone()[0]}**.", ""]

        cur.execute(SQL_ULTIMO)
        hasta = cur.fetchone()[0]
        cur.execute(SQL_AVANCE, {"hasta": hasta})
        universo, dictaminadas, no_cambiar, cambiar, verificar = cur.fetchone()
        salida += [
            f"## 3. Avance final (último lote, hora {hasta})",
            "",
            "Misma consulta que `GET /api/avance` (comprobable con "
            f'`curl -s "http://localhost:8000/api/avance?hasta={hasta}"`):',
            "",
            "```sql",
            SQL_AVANCE.strip().replace("%(hasta)s", f"'{hasta}'"),
            "```",
            "",
            tabla_md(
                [
                    "universo",
                    "dictaminadas",
                    "pct_avance",
                    "NO CAMBIAR",
                    "CAMBIAR",
                    "VERIFICAR",
                ],
                [
                    (
                        universo,
                        dictaminadas,
                        pct_1(dictaminadas, universo),
                        no_cambiar,
                        cambiar,
                        verificar,
                    )
                ],
            ),
            "",
        ]
    (RAIZ / "REPORTE.md").write_text("\n".join(salida), encoding="utf-8")
    print("REPORTE.md generado")


if __name__ == "__main__":
    main()
