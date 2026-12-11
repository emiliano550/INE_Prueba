#!/bin/sh
# Inicializa la base (usado por compose.yaml): restauración, SQL y ETL.
# Requiere las variables PG* y la carpeta de insumos montada en /insumos.
set -e
if [ "$(psql -tAc "SELECT to_regclass('public.dif_conf_mza')")" = "" ]; then
    tar -xjf /insumos/cartografia_e08.tar.bz2 -C /tmp
    psql -v ON_ERROR_STOP=1 -q -f /tmp/cartografia_e08.sql
fi
psql -v ON_ERROR_STOP=1 -q -f sql/consultas_postgis.sql > /dev/null
psql -v ON_ERROR_STOP=1 -q -f sql/esquema_dictamen.sql
python -m etl.cargar_lotes /insumos/lotes_dictamen.zip
