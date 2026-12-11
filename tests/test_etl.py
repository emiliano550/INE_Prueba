"""Pruebas de regresión del ETL de lotes de dictamen."""

from __future__ import annotations

import zipfile

from conftest import escribir_lote

from etl.cargar_lotes import listar_lotes, procesar

F = "2026-12-10 09:00:00"


def fila(llave: str, res: str, tipo: str = "", obs: str = "ok") -> str:
    return f"{llave}|{res}|{tipo}|C01|{F}|{obs}"


def consultar(conn, sentencia, params=None):
    return conn.execute(sentencia, params).fetchall()


def vigente(conn, hasta: str) -> dict:
    filas = consultar(
        conn,
        """SELECT DISTINCT ON (d.entidad, d.distrito, d.seccion, d.localidad,
                              d.manzana)
                  d.manzana, d.resolucion
           FROM dictamen.dictamen d JOIN dictamen.lote l ON l.id = d.lote_id
           WHERE l.hora <= %s
           ORDER BY d.entidad, d.distrito, d.seccion, d.localidad, d.manzana,
                    l.hora DESC""",
        (hasta,),
    )
    return dict(filas)


def estado_bd(conn) -> tuple:
    return (
        consultar(
            conn,
            "SELECT archivo, hora, total_declarado, total_leido, validos,"
            " rechazados, estado FROM dictamen.lote ORDER BY hora",
        ),
        consultar(
            conn,
            "SELECT l.archivo, d.manzana, d.resolucion, d.tipo_cambio"
            " FROM dictamen.dictamen d JOIN dictamen.lote l ON l.id = d.lote_id"
            " ORDER BY 1, 2",
        ),
        consultar(
            conn,
            "SELECT l.archivo, r.numero_linea, r.motivo, r.linea_cruda"
            " FROM dictamen.rechazo r JOIN dictamen.lote l ON l.id = r.lote_id"
            " ORDER BY 1, 2",
        ),
    )


# ------------------------------------------------------------ orden y vigencia
def test_orden_por_hora_y_ultimo_dictamen_gana(bd_limpia, tmp_path):
    # Nombres en orden alfabético distinto al de la hora (C01_1500 < C09_0800).
    escribir_lote(tmp_path, "LOTE_C01_1500.txt", [fila("8|1|100|1|1", "3")])
    escribir_lote(
        tmp_path,
        "LOTE_C09_0800.txt",
        [fila("8|1|100|1|1", "1"), fila("8|1|100|1|2", "2", "T")],
    )
    escribir_lote(tmp_path, "LOTE_C05_1000.txt", [fila("8|1|100|1|1", "2", "P")])

    resultados = procesar(tmp_path, bd_limpia)

    assert [r.hora for r in resultados] == ["0800", "1000", "1500"]
    assert vigente(bd_limpia, "0800") == {1: 1, 2: 2}
    assert vigente(bd_limpia, "1000") == {1: 2, 2: 2}
    assert vigente(bd_limpia, "1500") == {1: 3, 2: 2}
    # El historial se conserva: la manzana 1 tiene tres dictámenes.
    sentencia = "SELECT count(*) FROM dictamen.dictamen WHERE manzana = 1"
    assert consultar(bd_limpia, sentencia) == [(3,)]


def test_solo_archivos_de_la_raiz_con_nombre_exacto(tmp_path):
    zip_path = tmp_path / "lotes.zip"
    contenido = "1\r\nX\r\n".encode("latin-1")
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("LOTE_C01_0900.txt", contenido)
        zf.writestr("sub/LOTE_C02_1000.txt", contenido)
        zf.writestr("LOTE_C03_1100.txt.bak", contenido)
        zf.writestr("lote_c04_1200.txt", contenido)
        zf.writestr("LEEME.txt", contenido)
    lotes, _ = listar_lotes(zip_path)
    assert [lote.archivo for lote in lotes] == ["LOTE_C01_0900.txt"]


def test_hora_repetida_se_omite(tmp_path):
    escribir_lote(tmp_path, "LOTE_C01_0900.txt", [fila("8|1|100|1|1", "1")])
    escribir_lote(tmp_path, "LOTE_C02_0900.txt", [fila("8|1|100|1|2", "1")])
    lotes, omitidos = listar_lotes(tmp_path)
    assert [lote.archivo for lote in lotes] == ["LOTE_C01_0900.txt"]
    assert len(omitidos) == 1


# ------------------------------------------------------------ idempotencia
def test_idempotencia(bd_limpia, tmp_path):
    escribir_lote(
        tmp_path,
        "LOTE_C01_0900.txt",
        [fila("8|1|100|1|1", "1"), fila("8|9|999|1|1", "1"), fila("8|1|100|1|2", "5")],
    )
    escribir_lote(tmp_path, "LOTE_C02_1000.txt", [fila("8|1|100|1|1", "2", "T")])

    procesar(tmp_path, bd_limpia)
    primero = estado_bd(bd_limpia)
    procesar(tmp_path, bd_limpia)
    segundo = estado_bd(bd_limpia)

    assert primero == segundo
    assert len(primero[0]) == 2  # dos lotes
    assert len(primero[1]) == 2  # dos dictámenes, sin duplicar
    assert len(primero[2]) == 2  # dos rechazos, sin duplicar


# ------------------------------------------------------------ rechazos
def test_rechazos_v1_v2_v3_con_precedencia_y_linea(bd_limpia, tmp_path):
    filas = [
        fila("8|1|100|1|1", "1"),  # línea 3: válida
        fila("8|1|100|1|99", "7", "X"),  # 4: V1 gana sobre V2 y V3
        fila("8|1|100|1|2", "7", "X"),  # 5: V2 gana sobre V3
        "",  # 6: línea vacía (no cuenta)
        fila("8|1|100|1|3", "2", ""),  # 7: V3 (CAMBIAR sin tipo)
        fila("8|2|200|1|1", "1", "T"),  # 8: V3 (tipo con resolución != 2)
        fila("8|1|1OO|1|1", "1"),  # 9: V1 (llave no entera)
        fila(" 8|1|100|1|1", "1"),  # 10: V1 (espacio: no es entero válido)
        fila("8|1|100|1|2", "2", "t"),  # 11: V3 (minúscula)
    ]
    escribir_lote(tmp_path, "LOTE_C01_0900.txt", filas, total=8)
    (res,) = procesar(tmp_path, bd_limpia)

    rechazos = consultar(
        bd_limpia,
        "SELECT numero_linea, motivo FROM dictamen.rechazo ORDER BY numero_linea",
    )
    assert rechazos == [
        (4, "LLAVE_INEXISTENTE"),
        (5, "RESOLUCION_INVALIDA"),
        (7, "TIPO_CAMBIO_INCONSISTENTE"),
        (8, "TIPO_CAMBIO_INCONSISTENTE"),
        (9, "LLAVE_INEXISTENTE"),
        (10, "LLAVE_INEXISTENTE"),
        (11, "TIPO_CAMBIO_INCONSISTENTE"),
    ]
    cruda = consultar(
        bd_limpia, "SELECT linea_cruda FROM dictamen.rechazo WHERE numero_linea = 4"
    )
    assert cruda == [(filas[1],)]
    assert (res.total_leido, len(res.validos), len(res.rechazos)) == (8, 1, 7)
    assert res.estado == "COMPLETO"


def test_acentos_latin1_y_observacion_con_html(bd_limpia, tmp_path):
    obs = 'Rotación <img src=x onerror="alert(1)"> ñ'
    escribir_lote(tmp_path, "LOTE_C01_0900.txt", [fila("8|1|100|1|1", "1", obs=obs)])
    procesar(tmp_path, bd_limpia)
    assert consultar(bd_limpia, "SELECT observaciones FROM dictamen.dictamen") == [
        (obs,)
    ]


def test_casos_fuera_de_formato(bd_limpia, tmp_path):
    escribir_lote(
        tmp_path,
        "LOTE_C01_0900.txt",
        [
            fila("8|1|100|1|1", "1"),  # 3: válida
            "8|1|100|1|2|1",  # 4: no tiene 10 campos
            fila("8|1|100|1|1", "3"),  # 5: manzana repetida en el lote
            "8|1|100|1|3|1||C01|no-es-fecha|x",  # 6: fecha inválida, se carga
        ],
    )
    (res,) = procesar(tmp_path, bd_limpia)
    assert [(n, m) for n, m, _ in res.rechazos] == [
        (4, "NUM_CAMPOS_INVALIDO"),
        (5, "MANZANA_DUPLICADA"),
    ]
    assert consultar(
        bd_limpia, "SELECT manzana, resolucion FROM dictamen.dictamen ORDER BY 1"
    ) == [(1, 1), (3, 1)]


def test_encabezado_o_total_invalidos_no_se_cargan(bd_limpia, tmp_path):
    escribir_lote(tmp_path, "LOTE_C01_0900.txt", [fila("8|1|100|1|1", "1")], total=-1)
    escribir_lote(
        tmp_path, "LOTE_C02_1000.txt", [fila("8|1|100|1|1", "1")], encabezado="X|Y"
    )
    assert procesar(tmp_path, bd_limpia) == []
    assert consultar(bd_limpia, "SELECT count(*) FROM dictamen.lote") == [(0,)]


# ------------------------------------------------------------ INCOMPLETO
def test_lote_incompleto_carga_sus_filas_validas(bd_limpia, tmp_path):
    escribir_lote(
        tmp_path,
        "LOTE_C01_0900.txt",
        [fila("8|1|100|1|1", "1"), fila("8|1|100|1|2", "9")],
        total=5,
    )
    escribir_lote(
        tmp_path,
        "LOTE_C02_1000.txt",
        [fila("8|1|100|1|3", "1")],
        total=1,
    )
    procesar(tmp_path, bd_limpia)
    assert consultar(
        bd_limpia,
        "SELECT archivo, total_declarado, total_leido, validos, rechazados, estado"
        " FROM dictamen.lote ORDER BY hora",
    ) == [
        ("LOTE_C01_0900.txt", 5, 2, 1, 1, "INCOMPLETO"),
        ("LOTE_C02_1000.txt", 1, 1, 1, 0, "COMPLETO"),
    ]
