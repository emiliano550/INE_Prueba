# Reporte de resultados

Generado con `python -m scripts.generar_reporte` el 2026-12-11 16:18, sobre la base `examen` después de ejecutar `sql/consultas_postgis.sql`, `sql/esquema_dictamen.sql` y el ETL (`python -m etl.cargar_lotes <lotes_dictamen.zip>`).

## 1. Consultas del ejercicio 1

### Q1

```sql
SELECT COUNT(*) AS universo,
       COUNT(*) FILTER (WHERE geom_bged IS NOT NULL AND geom_ref IS NOT NULL) AS pares_completos,
       COUNT(*) FILTER (WHERE geom_ref IS NULL) AS huerfanas
FROM public.v_par_manzana;
```

| universo | pares_completos | huerfanas |
|---|---|---|
| 1380 | 1362 | 18 |

### Q2

```sql
SELECT COUNT(*) AS manzanas_max_dist_mayor_5m
FROM public.v_par_manzana
WHERE max_dist_m > 5;
```

| manzanas_max_dist_mayor_5m |
|---|
| 569 |

```sql
SELECT entidad, distrito, seccion, localidad, manzana, ROUND(max_dist_m, 2) AS max_dist_m
FROM public.v_par_manzana
WHERE max_dist_m IS NOT NULL
ORDER BY v_par_manzana.max_dist_m DESC, entidad, distrito, seccion, localidad, manzana
LIMIT 5;
```

| entidad | distrito | seccion | localidad | manzana | max_dist_m |
|---|---|---|---|---|---|
| 8 | 7 | 386 | 1 | 121 | 910.26 |
| 8 | 7 | 385 | 327 | 60 | 577.07 |
| 8 | 7 | 386 | 1 | 119 | 562.13 |
| 8 | 7 | 2521 | 72 | 16 | 473.28 |
| 8 | 7 | 385 | 327 | 58 | 446.34 |

### Q3

```sql
SELECT entidad, distrito, seccion, localidad, manzana,
       ROUND(area_discrepancia_m2::numeric, 2) AS area_discrepancia_m2
FROM public.v_par_manzana
WHERE area_discrepancia_m2 IS NOT NULL
ORDER BY v_par_manzana.area_discrepancia_m2 DESC, entidad, distrito, seccion, localidad, manzana
LIMIT 10;
```

| entidad | distrito | seccion | localidad | manzana | area_discrepancia_m2 |
|---|---|---|---|---|---|
| 8 | 7 | 386 | 1 | 119 | 58947.92 |
| 8 | 5 | 1026 | 1 | 121 | 49659.31 |
| 8 | 7 | 2524 | 99 | 14 | 49336.01 |
| 8 | 4 | 1694 | 1 | 4 | 49257.02 |
| 8 | 7 | 385 | 327 | 60 | 46025.92 |
| 8 | 7 | 384 | 104 | 29 | 44466.70 |
| 8 | 7 | 384 | 104 | 30 | 41833.65 |
| 8 | 7 | 386 | 1 | 121 | 40876.08 |
| 8 | 5 | 1026 | 212 | 58 | 34128.23 |
| 8 | 7 | 385 | 327 | 59 | 33609.19 |

```sql
SELECT distrito, ROUND(SUM(area_discrepancia_m2)::numeric, 2) AS area_discrepancia_total_m2
FROM public.v_par_manzana
WHERE area_discrepancia_m2 IS NOT NULL
GROUP BY distrito
ORDER BY distrito;
```

| distrito | area_discrepancia_total_m2 |
|---|---|
| 1 | 108629.56 |
| 2 | 17815.92 |
| 3 | 113232.58 |
| 4 | 99947.20 |
| 5 | 676881.01 |
| 6 | 97988.57 |
| 7 | 949705.95 |
| 8 | 141848.68 |
| 9 | 42166.19 |

### Q4

```sql
SELECT distrito, ROUND(AVG(desplazamiento_centroide_m)::numeric, 2) AS desplazamiento_promedio_m
FROM public.v_par_manzana
WHERE desplazamiento_centroide_m IS NOT NULL
GROUP BY distrito
ORDER BY distrito;
```

| distrito | desplazamiento_promedio_m |
|---|---|
| 1 | 8.68 |
| 2 | 1.53 |
| 3 | 3.94 |
| 4 | 2.33 |
| 5 | 11.28 |
| 6 | 2.17 |
| 7 | 35.86 |
| 8 | 5.11 |
| 9 | 1.47 |

## 2. Filas rechazadas por motivo

```sql
SELECT motivo, COUNT(*) AS filas
FROM dictamen.rechazo
GROUP BY motivo
ORDER BY motivo;
```

| motivo | filas |
|---|---|
| LLAVE_INEXISTENTE | 6 |
| RESOLUCION_INVALIDA | 4 |
| TIPO_CAMBIO_INCONSISTENTE | 5 |

Total de filas rechazadas: **15**.

## 3. Avance final (último lote, hora 1730)

Misma consulta que `GET /api/avance` (comprobable con `curl -s "http://localhost:8000/api/avance?hasta=1730"`):

```sql
WITH vig AS (
    SELECT DISTINCT ON (d.entidad, d.distrito, d.seccion, d.localidad, d.manzana)
           d.entidad, d.distrito, d.seccion, d.localidad, d.manzana,
           d.resolucion, d.tipo_cambio, d.observaciones
    FROM dictamen.dictamen d
    JOIN dictamen.lote l ON l.id = d.lote_id
    WHERE l.hora <= '1730'
    ORDER BY d.entidad, d.distrito, d.seccion, d.localidad, d.manzana, l.hora DESC
)

SELECT COUNT(*) AS universo,
       COUNT(v.resolucion) AS dictaminadas,
       COUNT(*) FILTER (WHERE v.resolucion = 1),
       COUNT(*) FILTER (WHERE v.resolucion = 2),
       COUNT(*) FILTER (WHERE v.resolucion = 3)
FROM public.dif_conf_mza u
LEFT JOIN vig v USING (entidad, distrito, seccion, localidad, manzana)
```

| universo | dictaminadas | pct_avance | NO CAMBIAR | CAMBIAR | VERIFICAR |
|---|---|---|---|---|---|
| 1380 | 1173 | 85.0 | 535 | 508 | 130 |
