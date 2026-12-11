# Seguimiento de dictámenes cartográficos (entidad 08)

Solución del examen práctico DERFE, Dirección de Cartografía Electoral. Incluye:

- Restauración de la cartografía en PostGIS, índices, vista `v_par_manzana` y consultas Q1 a Q4.
- Esquema `dictamen` y ETL en Python para cargar los lotes de dictamen.
- API REST en FastAPI.
- Página web con MapLibre GL JS y Chart.js.

| Componente | Ubicación |
|---|---|
| Consultas PostGIS (Ej. 1) | `sql/consultas_postgis.sql` |
| Esquema `dictamen` (Ej. 2) | `sql/esquema_dictamen.sql` |
| ETL (Ej. 3) | `etl/cargar_lotes.py` |
| API REST (Ej. 4) | `api/main.py` (también sirve la página web) |
| Página web (Ej. 5) | `web/` (`index.html`, `app.js`, `estilos.css`) |
| Revisión de código (Ej. 6) | `REVISION_CODIGO.md` |
| Pruebas y reporte (Ej. 7) | `tests/`, `REPORTE.md`, `scripts/generar_reporte.py` |

## Requisitos

- PostgreSQL 16/17 con PostGIS 3 y la base `examen` (usuario `examen`, que puede crear bases).
- Python 3.12 con `pip`, y `psql` en el PATH.
- Node.js LTS con `npm` (sólo para ESLint).
- Navegador moderno con internet (mapa base de OpenStreetMap y bibliotecas por CDN).

Los comandos están escritos para **PowerShell** en Windows. En Git Bash o Linux, reemplaza `$env:VAR="valor"` por `export VAR=valor` y `.\.venv\Scripts\Activate.ps1` por `source .venv/bin/activate`.

## 1. Preparación del entorno

Desde la raíz del repositorio:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # si se bloquea: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
npm install                           # ESLint (opcional para ejecutar)
Copy-Item .env.example .env           # y escribe PGPASSWORD=examen dentro de .env
```

### Variables de entorno

Python (ETL, API, pruebas y reporte) carga `.env` automáticamente. `psql` **no** lee `.env`, así que en la terminal donde uses `psql` define las variables:

```powershell
$env:PGHOST="localhost"; $env:PGPORT="5432"; $env:PGDATABASE="examen"; $env:PGUSER="examen"; $env:PGPASSWORD="examen"
```

| Variable | Uso |
|---|---|
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` | Conexión estándar de libpq: la usan `psql`, el ETL, la API y las pruebas. |
| `LOTES_PATH` | Ruta del ZIP o carpeta de lotes, si no se pasa como argumento al ETL. |
| `ETL_BITACORA` | Archivo de bitácora del ETL (por omisión, `bitacora_etl.log`). |
| `PGDATABASE_TEST` | Base que crean las pruebas (por omisión, `examen_test`). Se borra y recrea en cada ejecución. |
| `API_PORT` | Puerto documentado de la API (8000). |
| `INSUMOS_DIR` | Sólo para `compose.yaml` (extra). |

## 2. Orden de ejecución (desde la base `examen` vacía)

En los ejemplos, `<INSUMOS>` es la carpeta `insumos/` que se entrega con el examen.

```powershell
# 2.1 Restaurar la cartografía
cd <INSUMOS>
tar -xjf cartografia_e08.tar.bz2
psql -v ON_ERROR_STOP=1 -h localhost -U examen -d examen -f cartografia_e08.sql
cd <repositorio>

# 2.2 Índices, vista y consultas Q1-Q4 (Ej. 1); se puede volver a ejecutar
psql -v ON_ERROR_STOP=1 -h localhost -U examen -d examen -f sql/consultas_postgis.sql

# 2.3 Esquema dictamen (Ej. 2); se puede volver a ejecutar
psql -v ON_ERROR_STOP=1 -h localhost -U examen -d examen -f sql/esquema_dictamen.sql

# 2.4 ETL (Ej. 3): acepta el ZIP o la carpeta extraída; es idempotente
python -m etl.cargar_lotes <INSUMOS>\lotes_dictamen.zip

# 2.5 API + página web (Ej. 4 y 5)
uvicorn api.main:app --port 8000
```

**URL de la página:** <http://localhost:8000/>. La API está en `http://localhost:8000/api/...` y la documentación interactiva en <http://localhost:8000/docs>.

Ejemplos:

```bash
curl -s http://localhost:8000/api/lotes
curl -s "http://localhost:8000/api/avance?hasta=1730"
curl -s "http://localhost:8000/api/secciones?hasta=1730"
curl -s "http://localhost:8000/api/manzanas?capa=bged&hasta=1730&seccion=1706"
curl -s "http://localhost:8000/api/serie?hasta=1730"     # extra: serie para la gráfica
```

## 3. Pruebas, reporte y linters

```powershell
pytest -q                               # pruebas de regresión (crean la base examen_test)
python -m scripts.generar_reporte       # regenera REPORTE.md desde la base examen
ruff check . ; ruff format --check .    # PEP 8 (Python)
npm run lint                            # ESLint (JavaScript)
```

Las pruebas cubren:

- El orden por `HHMM` (aunque el orden alfabético sea otro) y la regla "último dictamen gana", con historial.
- La idempotencia.
- Los rechazos V1, V2 y V3 con su precedencia, el número de línea física (con líneas vacías intermedias) y la línea cruda.
- El lote `INCOMPLETO`.
- Los casos fuera del formato, el encabezado inválido, el filtro de nombres en el ZIP, Latin-1 y HTML en observaciones.
- El redondeo a la mitad hacia arriba y las clases de sección.

## 4. Decisiones de diseño

### Base de datos

- `v_par_manzana` tiene una fila por fila de `dif_conf_mza`. Usa `LEFT JOIN LATERAL ... ORDER BY gid LIMIT 1`, así que si una capa trajera llaves duplicadas no se multiplican filas.
- Un `max_dist` que no sea número decimal se convierte en `NULL`. `CAST('NaN' AS numeric)` sí funciona en PostgreSQL y quedaría como el valor máximo.
- `ST_MakeValid` protege `ST_SymDifference` de geometrías inválidas; en los insumos actuales no hay ninguna.
- `dictamen.dictamen` no tiene una llave foránea hacia `dif_conf_mza`, porque esa tabla no tiene `UNIQUE` sobre la llave. La regla V1 la valida el ETL.

### ETL (casos fuera del formato, sección 4.2)

| Caso | Tratamiento |
|---|---|
| Fila sin exactamente 10 campos | Rechazo con código propio `NUM_CAMPOS_INVALIDO`. |
| Manzana repetida en el mismo lote | Se carga la primera aparición válida; las siguientes se rechazan con `MANZANA_DUPLICADA`. |
| `FECHA_HORA` no interpretable | La fila **se carga** (los campos informativos no generan rechazos) con `fecha_hora` NULL; el texto original queda en `fecha_hora_txt` y se reporta en la bitácora. |
| Dos archivos con la misma hora de corte | Se carga el primero por nombre; el otro se reporta en la bitácora y no se carga (`UNIQUE` en `lote.hora`). |
| `CARTOGRAFO` distinto al del nombre, o `FECHA_HORA` posterior al corte | Se carga y se avisa en la bitácora. |

Además:

- El ZIP se lee en memoria sin extraerlo. Sólo se consideran entradas de la raíz cuyo nombre cumple exactamente `^LOTE_C(\d{2})_(\d{4})\.txt$` (`re.fullmatch`), así que `LEEME.txt` y `LOTE_C01_1628.txt.bak` se ignoran.
- Las líneas se separan por bytes (`\n`, quitando el `\r`) y luego se decodifican en Latin-1. No se usa `splitlines()`, que también cortaría en caracteres como 0x85.
- Los enteros se validan con `[0-9]+`. `int()` de Python aceptaría `" 8"`, `"+8"` y `"8_0"`.
- **Idempotencia:** cada lote se reemplaza (borrado en cascada y reinserción) dentro de una transacción.
- **Modo vigilante (extra):** `python -m etl.cargar_lotes <carpeta> --vigilar 30` revisa la carpeta cada 30 s y carga sólo los lotes nuevos.

### API y web

- Sólo se usan consultas parametrizadas. Para `capa` hay una consulta fija por cada valor permitido (lista blanca).
- `hasta` se valida con `^[0-9]{4}$` y debe ser la hora de un lote cargado. Los errores responden 400, o 422 si falta un parámetro, con `{"error": "..."}`.
- `pct_avance` se redondea a la mitad hacia arriba con aritmética exacta (`Fraction`). La clase de sección se calcula con enteros, sobre el porcentaje sin redondear.
- La página se sirve desde la misma API, así que no hay problemas de CORS. CORS está habilitado de todos modos.
- Los popups se construyen con `textContent` y `setDOMContent`, y ESLint prohíbe `innerHTML`. Una observación con `<img onerror=...>` (presente en `LOTE_C02_1131.txt`) se muestra como texto.

### Extras

- **Modo en vivo:** la página consulta `/api/lotes` cada 15 s. Si llega un lote nuevo, actualiza el selector y, si estabas viendo el último lote, avanza al nuevo.
- **Tablero responsivo:** a menos de 900 px el panel pasa debajo del mapa.
- **Orquestación:** el ETL tiene el modo `--vigilar`.
- **Contenedores:** `compose.yaml` + `Dockerfile`. Define `PGPASSWORD` e `INSUMOS_DIR` en `.env` y ejecuta `docker compose up --build`; la base queda en el puerto 5433.
- **Integración continua:** `.github/workflows/ci.yml` ejecuta ruff, ESLint y pytest con un servicio PostGIS.

## 5. Limitaciones conocidas

- La página carga todas las manzanas de cada capa por lote (unas 1,400): es suficiente para la entidad 08, pero para volúmenes mayores convendría filtrar por sección o usar teselas vectoriales.
- `v_par_manzana` calcula las métricas al consultarla (unos 0.2 s para todo el universo). Con más datos convendría una vista materializada.
- Las pruebas recrean la base `examen_test` en cada ejecución.
- `compose.yaml` se validó ejecutando `scripts/inicializar.sh` contra PostGIS local; requiere Docker, que no es necesario para el resto.

## 6. Uso de asistentes de IA

Se usó Claude (Anthropic) como asistente para generar y revisar el código, las consultas y la documentación. Todo se ejecutó y verificó contra los insumos del examen.
