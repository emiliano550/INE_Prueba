-- Ejercicio 1. Índices, vista v_par_manzana y consultas Q1 a Q4.
-- Ejecutar: psql -v ON_ERROR_STOP=1 -h localhost -U examen -d examen -f sql/consultas_postgis.sql
-- Es re-ejecutable (IF NOT EXISTS / CREATE OR REPLACE).

-- =========================== ÍNDICES ===========================
CREATE INDEX IF NOT EXISTS ix_manzana_bged_geom ON public.manzana_bged USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_mz_ref_nov2024_geom ON public.mz_ref_nov2024 USING GIST (geom);
CREATE INDEX IF NOT EXISTS ix_manzana_bged_llave
    ON public.manzana_bged (entidad, distrito, seccion, localidad, manzana);
CREATE INDEX IF NOT EXISTS ix_mz_ref_nov2024_llave
    ON public.mz_ref_nov2024 (entidad, distrito_f, seccion, localidad, manzana);
CREATE INDEX IF NOT EXISTS ix_dif_conf_mza_llave
    ON public.dif_conf_mza (entidad, distrito, seccion, localidad, manzana);
ANALYZE public.manzana_bged;
ANALYZE public.mz_ref_nov2024;
ANALYZE public.dif_conf_mza;

-- =========================== VISTA ===========================
-- Una fila por cada fila de dif_conf_mza (universo).
-- Defensas ante insumos no confiables:
--   * Si una capa trae la llave duplicada, se toma la de menor gid (no se multiplican filas).
--   * Geometrías nulas o vacías se tratan como inexistentes.
--   * max_dist que no es un número decimal ('', 'NaN', '1,5', texto) -> NULL
--     (CAST('NaN' AS numeric) es válido en PostgreSQL y quedaría como el máximo).
--   * ST_MakeValid antes de ST_SymDifference evita errores de topología
--     (no altera geometrías que ya son válidas).
CREATE OR REPLACE VIEW public.v_par_manzana AS
SELECT u.entidad, u.distrito, u.seccion, u.localidad, u.manzana,
       CASE WHEN u.max_dist ~ '^\s*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?\s*$'
            THEN u.max_dist::numeric END AS max_dist_m,
       b.geom AS geom_bged,
       r.geom AS geom_ref,
       CASE WHEN b.geom IS NOT NULL AND r.geom IS NOT NULL THEN
            ST_Area(ST_SymDifference(ST_MakeValid(ST_Transform(b.geom, 6372)),
                                     ST_MakeValid(ST_Transform(r.geom, 6372))))
       END AS area_discrepancia_m2,
       CASE WHEN b.geom IS NOT NULL AND r.geom IS NOT NULL THEN
            ST_Distance(ST_Centroid(ST_Transform(b.geom, 6372)),
                        ST_Centroid(ST_Transform(r.geom, 6372)))
       END AS desplazamiento_centroide_m,
       u.id AS id_universo
FROM public.dif_conf_mza u
LEFT JOIN LATERAL (
    SELECT m.geom FROM public.manzana_bged m
    WHERE m.entidad = u.entidad AND m.distrito = u.distrito AND m.seccion = u.seccion
      AND m.localidad = u.localidad AND m.manzana = u.manzana
      AND m.geom IS NOT NULL AND NOT ST_IsEmpty(m.geom)
    ORDER BY m.gid LIMIT 1) b ON TRUE
LEFT JOIN LATERAL (
    SELECT x.geom FROM public.mz_ref_nov2024 x
    WHERE x.entidad = u.entidad AND x.distrito_f = u.distrito AND x.seccion = u.seccion
      AND x.localidad = u.localidad AND x.manzana = u.manzana
      AND x.geom IS NOT NULL AND NOT ST_IsEmpty(x.geom)
    ORDER BY x.gid LIMIT 1) r ON TRUE;

-- Q1
SELECT COUNT(*) AS universo,
       COUNT(*) FILTER (WHERE geom_bged IS NOT NULL AND geom_ref IS NOT NULL) AS pares_completos,
       COUNT(*) FILTER (WHERE geom_ref IS NULL) AS huerfanas
FROM public.v_par_manzana;

-- Q2
SELECT COUNT(*) AS manzanas_max_dist_mayor_5m
FROM public.v_par_manzana
WHERE max_dist_m > 5;

SELECT entidad, distrito, seccion, localidad, manzana, ROUND(max_dist_m, 2) AS max_dist_m
FROM public.v_par_manzana
WHERE max_dist_m IS NOT NULL
ORDER BY v_par_manzana.max_dist_m DESC, entidad, distrito, seccion, localidad, manzana
LIMIT 5;

-- Q3
SELECT entidad, distrito, seccion, localidad, manzana,
       ROUND(area_discrepancia_m2::numeric, 2) AS area_discrepancia_m2
FROM public.v_par_manzana
WHERE area_discrepancia_m2 IS NOT NULL
ORDER BY v_par_manzana.area_discrepancia_m2 DESC, entidad, distrito, seccion, localidad, manzana
LIMIT 10;

SELECT distrito, ROUND(SUM(area_discrepancia_m2)::numeric, 2) AS area_discrepancia_total_m2
FROM public.v_par_manzana
WHERE area_discrepancia_m2 IS NOT NULL
GROUP BY distrito
ORDER BY distrito;

-- Q4
SELECT distrito, ROUND(AVG(desplazamiento_centroide_m)::numeric, 2) AS desplazamiento_promedio_m
FROM public.v_par_manzana
WHERE desplazamiento_centroide_m IS NOT NULL
GROUP BY distrito
ORDER BY distrito;
