# Base de datos de Tu Casa Research (SQLite)

`arquimedes.db` es un **consolidado de solo lectura**. Se genera desde los modelos (`output/resumen.json`) y los
`financieros.yaml` aprobados por el Head; **no se edita a mano** (cualquier cambio se hace en los YAML y se
regenera). Se abre con cualquier cliente SQLite (DB Browser for SQLite, DBeaver, Python `sqlite3`, Excel/Power BI
vía ODBC).

```bash
python -m tools.dashboard construir                    # YAML -> base SQLite de la casa
python -m tools.dashboard construir-db                 # solo la base
python -m tools.dashboard foto --motivo "Aprobación X"  # foto fechada de las cifras TRIMESTRALES
python -m tools.modelo exportar                         # envío de consenso = historial oficial anual y de PO
```

## Tablas

| Tabla | Contenido |
|---|---|
| `emisoras` | Emisoras cubiertas: sector, tipo de modelo, analista, moneda, unidades, si tiene trimestres aprobados |
| `cifras` | Una fila por emisora × frecuencia (anual/trimestral) × periodo × métrica. `es_estimado` (0 reportado, 1 estimado), `origen` (motor / financieros / derivada), `fuente`. `valor` NULL = sin dato (ver `notas`) |
| `metricas` | Catálogo de métricas por tipo de modelo con su etiqueta |
| `valuacion` | Recomendación (y convicción del reporte aprobado más reciente), precio, PO, potencial, rendimiento total, Ke/WACC, múltiplos |
| `valuacion_metodos` | PO por método, su peso y la etiqueta a mostrar (`etiquetas_metodos` del reporte aprobado, si renombra un método) |
| `notas` | Supuestos, fuentes por periodo y notas de cada emisora |
| `sin_cobertura` | Resto del universo sin cobertura |
| `envios`, `envios_recomendaciones`, `envios_estimados` | **Historial oficial anual y de valuación**: copia de los envíos de consenso `research/envios/*.json` (fuente de verdad, en git). Se reimportan en cada `construir`. Métricas con los nombres del esquema v1 (`revenue`, `ebitda`, `net_income`, `eps`, `dps`, `net_debt`, ...) |
| `fotos`, `fotos_cifras` | **Historial trimestral**: una foto por fecha de corte, solo frecuencia trimestral (los envíos v1 no llevan trimestres); solo se agrega. Respaldo en texto en `historial/*.csv` (si la base se borra, se recarga de ahí) |
| `v_cifras`, `v_tablero`, `v_historial_po` | Vistas de conveniencia (`v_historial_po`: recomendación y PO por envío con el valor previo) |

Montos en millones de la moneda de reporte de cada emisora (`emisoras.moneda`: MXN o USD).

## Consultas de ejemplo

```sql
-- Margen EBITDA del 3T26 de las no financieras
SELECT e.ticker, e.moneda,
       ROUND(100.0 * eb.valor / i.valor, 1) AS margen_ebitda
FROM emisoras e
JOIN cifras eb ON eb.ticker = e.ticker AND eb.frecuencia = 'trimestral' AND eb.periodo = '3T26' AND eb.metrica = 'ebitda'
JOIN cifras i  ON i.ticker  = e.ticker AND i.frecuencia  = 'trimestral' AND i.periodo  = '3T26' AND i.metrica  = 'ingresos'
WHERE e.tipo_modelo = 'corporativo' AND eb.valor IS NOT NULL
ORDER BY margen_ebitda DESC;

-- Crecimiento de la utilidad neta 2027E vs 2026E
SELECT a.ticker, ROUND(100.0 * (b.valor / a.valor - 1), 1) AS crec_un_2027e
FROM cifras a JOIN cifras b ON b.ticker = a.ticker AND b.metrica = a.metrica AND b.frecuencia = 'anual' AND b.periodo = '2027E'
WHERE a.frecuencia = 'anual' AND a.periodo = '2026E' AND a.metrica = 'utilidad_neta' AND a.valor > 0
ORDER BY crec_un_2027e DESC;

-- Cambios de recomendación o PO entre envíos de consenso
SELECT ticker, fecha_corte, recomendacion_previa, recomendacion, po_previo, precio_objetivo,
       ROUND(100.0 * (precio_objetivo / po_previo - 1), 1) AS cambio_po_pct
FROM v_historial_po
WHERE po_previo IS NOT NULL AND (recomendacion <> recomendacion_previa OR ROUND(precio_objetivo, 2) <> ROUND(po_previo, 2));

-- Revisión de EBITDA 2027E entre el primer y el último envío de cada emisora
SELECT ticker, MIN(fecha_corte) AS desde, MAX(fecha_corte) AS hasta,
       ROUND(100.0 * (MAX(CASE WHEN rn_desc = 1 THEN valor END) / MAX(CASE WHEN rn_asc = 1 THEN valor END) - 1), 1) AS rev_pct
FROM (SELECT s.*, ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY e.generado) AS rn_asc,
             ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY e.generado DESC) AS rn_desc
      FROM envios_estimados s JOIN envios e USING (envio_id) WHERE metrica = 'ebitda' AND anio = 2027)
GROUP BY ticker;

-- Revisión de estimados trimestrales entre dos fotos (cuando haya más de una)
SELECT n.ticker, n.periodo, n.metrica, v.valor AS antes, n.valor AS despues,
       ROUND(100.0 * (n.valor / v.valor - 1), 1) AS cambio_pct
FROM fotos_cifras n JOIN fotos_cifras v USING (ticker, frecuencia, periodo, metrica)
WHERE v.fecha_corte = '2026-12-08' AND n.fecha_corte = :fecha_nueva AND n.es_estimado = 1
  AND ABS(n.valor / v.valor - 1) > 0.01;
```
