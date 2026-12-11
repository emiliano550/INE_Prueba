"""ETL de lotes de dictamen (LOTE_Cnn_HHMM.txt) al esquema ``dictamen``.

Uso:
    python -m etl.cargar_lotes <ruta_zip_o_carpeta>
    python -m etl.cargar_lotes                 # usa la variable LOTES_PATH
    python -m etl.cargar_lotes <ruta> --vigilar 30   # modo vigilante (extra)

La conexión se toma de las variables estándar de PostgreSQL
(PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD), opcionalmente desde ``.env``.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psycopg

PATRON_LOTE = re.compile(r"^LOTE_C(\d{2})_(\d{4})\.txt$", re.ASCII)
ENTERO = re.compile(r"[0-9]+")
ENCABEZADO = (
    "ENTIDAD|DISTRITO|SECCION|LOCALIDAD|MANZANA|RESOLUCION|TIPO_CAMBIO|"
    "CARTOGRAFO|FECHA_HORA|OBSERVACIONES"
)
NUM_CAMPOS = 10
RESOLUCIONES = {"1", "2", "3"}
TIPOS_CAMBIO = {"T", "P"}
FORMATO_FECHA = "%Y-%m-%d %H:%M:%S"
FECHA_JORNADA = "2026-12-10"

log = logging.getLogger("etl")


class FormatoInvalidoError(Exception):
    """El archivo no tiene total entero en la línea 1 o encabezado exacto."""


@dataclass
class Lote:
    archivo: str
    cartografo: str
    hora: str
    contenido: bytes


@dataclass
class Resultado:
    """Resultado de validar un lote (sin tocar la base de datos)."""

    archivo: str
    cartografo: str
    hora: str
    total_declarado: int
    validos: list[dict] = field(default_factory=list)
    rechazos: list[tuple[int, str, str]] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    @property
    def total_leido(self) -> int:
        return len(self.validos) + len(self.rechazos)

    @property
    def estado(self) -> str:
        if self.total_declarado > self.total_leido:
            return "INCOMPLETO"
        return "COMPLETO"


# --------------------------------------------------------------------------
# Lectura de insumos
# --------------------------------------------------------------------------
def listar_lotes(ruta: str | Path) -> tuple[list[Lote], list[str]]:
    """Devuelve los lotes válidos ordenados por hora y una lista de omitidos.

    Sólo se consideran archivos de la raíz (del ZIP o de la carpeta) cuyo
    nombre cumple exactamente PATRON_LOTE. El ZIP se lee en memoria, sin
    extraerlo, lo que evita escribir rutas maliciosas en disco.
    """
    ruta = Path(ruta)
    candidatos: list[Lote] = []
    if ruta.is_file() and zipfile.is_zipfile(ruta):
        with zipfile.ZipFile(ruta) as zf:
            for info in zf.infolist():
                nombre = info.filename
                if info.is_dir() or "/" in nombre or "\\" in nombre:
                    continue
                m = PATRON_LOTE.fullmatch(nombre)
                if m:
                    candidatos.append(
                        Lote(nombre, "C" + m.group(1), m.group(2), zf.read(info))
                    )
    elif ruta.is_dir():
        for entrada in ruta.iterdir():
            m = PATRON_LOTE.fullmatch(entrada.name)
            if m and entrada.is_file():
                candidatos.append(
                    Lote(
                        entrada.name,
                        "C" + m.group(1),
                        m.group(2),
                        entrada.read_bytes(),
                    )
                )
    else:
        raise FileNotFoundError(f"No existe el ZIP o carpeta de lotes: {ruta}")

    candidatos.sort(key=lambda lote: (lote.hora, lote.archivo))
    lotes: list[Lote] = []
    omitidos: list[str] = []
    horas: dict[str, str] = {}
    for lote in candidatos:
        if lote.hora in horas:
            omitidos.append(
                f"{lote.archivo}: hora de corte {lote.hora} repetida "
                f"(ya se usa en {horas[lote.hora]}); no se carga"
            )
            continue
        horas[lote.hora] = lote.archivo
        lotes.append(lote)
    return lotes, omitidos


def separar_lineas(contenido: bytes) -> list[str]:
    """Divide por LF (quitando el CR del CRLF) y decodifica en Latin-1.

    No se usa ``str.splitlines()`` porque en Latin-1 el byte 0x85 (NEL)
    y otros caracteres de control se interpretarían como saltos de línea.
    """
    partes = contenido.split(b"\n")
    if partes and partes[-1] == b"":
        partes.pop()  # salto de línea final del archivo
    lineas = []
    for parte in partes:
        if parte.endswith(b"\r"):
            parte = parte[:-1]
        lineas.append(parte.decode("latin-1"))
    return lineas


def es_entero(texto: str) -> bool:
    return ENTERO.fullmatch(texto) is not None


# --------------------------------------------------------------------------
# Validación (función pura: no usa la base de datos)
# --------------------------------------------------------------------------
def validar_lote(lote: Lote, universo: set[tuple[int, ...]]) -> Resultado:
    lineas = separar_lineas(lote.contenido)
    if not lineas or not es_entero(lineas[0]):
        raise FormatoInvalidoError("la línea 1 no es un entero")
    if len(lineas) < 2 or lineas[1] != ENCABEZADO:
        raise FormatoInvalidoError("la línea 2 no coincide con el encabezado")

    res = Resultado(lote.archivo, lote.cartografo, lote.hora, int(lineas[0]))
    vistas: set[tuple[int, ...]] = set()

    for num, linea in enumerate(lineas[2:], start=3):
        if linea.strip(" \t") == "":
            continue  # línea vacía: no es fila de datos
        campos = linea.split("|")
        motivo = motivo_rechazo(campos, universo)
        if motivo is None:
            llave = tuple(int(c) for c in campos[:5])
            if llave in vistas:
                motivo = "MANZANA_DUPLICADA"
            else:
                vistas.add(llave)
        if motivo:
            res.rechazos.append((num, motivo, linea))
            continue
        res.validos.append(armar_dictamen(campos, num, lote, res.avisos))
    return res


def motivo_rechazo(campos: list[str], universo: set) -> str | None:
    """Aplica V1, V2 y V3 en orden de precedencia; None si la fila es válida."""
    if len(campos) != NUM_CAMPOS:
        return "NUM_CAMPOS_INVALIDO"
    llave_txt = campos[:5]
    if not all(es_entero(c) for c in llave_txt):
        return "LLAVE_INEXISTENTE"
    if tuple(int(c) for c in llave_txt) not in universo:
        return "LLAVE_INEXISTENTE"
    resolucion, tipo_cambio = campos[5], campos[6]
    if resolucion not in RESOLUCIONES:
        return "RESOLUCION_INVALIDA"
    if resolucion == "2" and tipo_cambio not in TIPOS_CAMBIO:
        return "TIPO_CAMBIO_INCONSISTENTE"
    if resolucion != "2" and tipo_cambio != "":
        return "TIPO_CAMBIO_INCONSISTENTE"
    return None


def armar_dictamen(campos: list[str], num: int, lote: Lote, avisos: list[str]) -> dict:
    entidad, distrito, seccion, localidad, manzana = (int(c) for c in campos[:5])
    cartografo, fecha_txt, observaciones = campos[7], campos[8], campos[9]
    try:
        fecha = datetime.strptime(fecha_txt, FORMATO_FECHA)
    except ValueError:
        fecha = None
        avisos.append(f"línea {num}: FECHA_HORA no interpretable (se carga con NULL)")
    corte = f"{FECHA_JORNADA} {lote.hora[:2]}:{lote.hora[2:]}:00"
    if fecha is not None and fecha_txt > corte:  # comparación de texto ISO
        avisos.append(f"línea {num}: FECHA_HORA posterior al corte (se carga)")
    if cartografo != lote.cartografo:
        avisos.append(f"línea {num}: CARTOGRAFO {cartografo!r} distinto al del archivo")
    return {
        "entidad": entidad,
        "distrito": distrito,
        "seccion": seccion,
        "localidad": localidad,
        "manzana": manzana,
        "resolucion": int(campos[5]),
        "tipo_cambio": campos[6] or None,
        "cartografo": cartografo,
        "fecha_hora": fecha,
        "fecha_hora_txt": fecha_txt,
        "observaciones": observaciones or None,
        "numero_linea": num,
    }


# --------------------------------------------------------------------------
# Persistencia
# --------------------------------------------------------------------------
SQL_UNIVERSO = (
    "SELECT entidad, distrito, seccion, localidad, manzana FROM public.dif_conf_mza"
)
SQL_INSERTAR_LOTE = """
    INSERT INTO dictamen.lote (archivo, hora, cartografo, total_declarado,
                               total_leido, validos, rechazados, estado)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
"""
SQL_INSERTAR_DICTAMEN = """
    INSERT INTO dictamen.dictamen (lote_id, entidad, distrito, seccion, localidad,
        manzana, resolucion, tipo_cambio, cartografo, fecha_hora, fecha_hora_txt,
        observaciones, numero_linea)
    VALUES (%(lote_id)s, %(entidad)s, %(distrito)s, %(seccion)s, %(localidad)s,
        %(manzana)s, %(resolucion)s, %(tipo_cambio)s, %(cartografo)s, %(fecha_hora)s,
        %(fecha_hora_txt)s, %(observaciones)s, %(numero_linea)s)
"""
SQL_INSERTAR_RECHAZO = """
    INSERT INTO dictamen.rechazo (lote_id, numero_linea, motivo, linea_cruda)
    VALUES (%s, %s, %s, %s)
"""


def leer_universo(conn: psycopg.Connection) -> set[tuple[int, ...]]:
    with conn.cursor() as cur:
        cur.execute(SQL_UNIVERSO)
        return {tuple(fila) for fila in cur.fetchall()}


def guardar(conn: psycopg.Connection, res: Resultado) -> None:
    """Reemplaza el lote (mismo archivo u hora) en una sola transacción.

    Borrar y volver a insertar hace al ETL idempotente: dictámenes y
    rechazos se eliminan en cascada y se recargan con los mismos datos.
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "DELETE FROM dictamen.lote WHERE archivo = %s OR hora = %s",
            (res.archivo, res.hora),
        )
        cur.execute(
            SQL_INSERTAR_LOTE,
            (
                res.archivo,
                res.hora,
                res.cartografo,
                res.total_declarado,
                res.total_leido,
                len(res.validos),
                len(res.rechazos),
                res.estado,
            ),
        )
        lote_id = cur.fetchone()[0]
        if res.validos:
            cur.executemany(
                SQL_INSERTAR_DICTAMEN, [{**d, "lote_id": lote_id} for d in res.validos]
            )
        if res.rechazos:
            cur.executemany(
                SQL_INSERTAR_RECHAZO,
                [(lote_id, num, motivo, linea) for num, motivo, linea in res.rechazos],
            )


def archivos_cargados(conn: psycopg.Connection) -> set[str]:
    with conn.cursor() as cur:
        cur.execute("SELECT archivo FROM dictamen.lote")
        return {fila[0] for fila in cur.fetchall()}


def procesar(
    ruta: str | Path, conn: psycopg.Connection, solo_nuevos: bool = False
) -> list[Resultado]:
    """Procesa todos los lotes de ``ruta`` en orden de hora y escribe la bitácora."""
    lotes, omitidos = listar_lotes(ruta)
    for aviso in omitidos:
        log.warning(aviso)
    if solo_nuevos:
        ya = archivos_cargados(conn)
        lotes = [lote for lote in lotes if lote.archivo not in ya]
    universo = leer_universo(conn)

    resultados: list[Resultado] = []
    for lote in lotes:
        try:
            res = validar_lote(lote, universo)
        except FormatoInvalidoError as exc:
            log.error("%s: archivo no cargado, %s", lote.archivo, exc)
            continue
        guardar(conn, res)
        for aviso in res.avisos:
            log.info("%s: %s", res.archivo, aviso)
        resultados.append(res)
    escribir_bitacora(resultados)
    return resultados


def escribir_bitacora(resultados: list[Resultado]) -> None:
    if not resultados:
        log.info("No hay lotes nuevos que cargar.")
        return
    log.info(
        "%-20s%6s%7s%7s%6s%6s  %s",
        *("ARCHIVO", "HORA", "DECL", "LEIDO", "VAL", "RECH", "ESTADO"),
    )
    motivos: Counter[str] = Counter()
    for r in resultados:
        log.info(
            "%-20s%6s%7d%7d%6d%6d  %s",
            r.archivo,
            r.hora,
            r.total_declarado,
            r.total_leido,
            len(r.validos),
            len(r.rechazos),
            r.estado,
        )
        motivos.update(m for _, m, _ in r.rechazos)
    log.info(
        "RESUMEN: %d lotes, %d leídas, %d válidas, %d rechazadas, %d incompletos",
        len(resultados),
        sum(r.total_leido for r in resultados),
        sum(len(r.validos) for r in resultados),
        sum(len(r.rechazos) for r in resultados),
        sum(r.estado == "INCOMPLETO" for r in resultados),
    )
    for motivo, n in sorted(motivos.items()):
        log.info("  rechazos %s: %d", motivo, n)


# --------------------------------------------------------------------------
# Punto de entrada
# --------------------------------------------------------------------------
def configurar_bitacora() -> None:
    archivo = os.environ.get("ETL_BITACORA", "bitacora_etl.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(archivo, encoding="utf-8"),
        ],
    )


def main(argv: list[str] | None = None) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:  # python-dotenv es opcional
        pass
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ruta", nargs="?", default=os.environ.get("LOTES_PATH"))
    parser.add_argument(
        "--vigilar",
        type=int,
        metavar="SEG",
        help="revisa la ruta cada SEG segundos y carga sólo los lotes nuevos",
    )
    args = parser.parse_args(argv)
    if not args.ruta:
        parser.error("indica la ruta del ZIP/carpeta o define LOTES_PATH")
    configurar_bitacora()

    with psycopg.connect() as conn:  # libpq lee PGHOST, PGPORT, PGUSER, ...
        procesar(args.ruta, conn)
        while args.vigilar:
            time.sleep(args.vigilar)
            procesar(args.ruta, conn, solo_nuevos=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
