# Datos complementarios de la base de la casa

La base de datos de la casa (SQLite, generada con `python -m tools.dashboard construir`; esta plantilla no incluye
la página web del dashboard) guarda por emisora
cubierta las cifras históricas y estimadas, anuales y trimestrales. Las anuales salen del motor
(`output/resumen.json`); lo que el motor no tiene lo captura el analista en
`research/cobertura/<sector>/<TICKER>/financieros.yaml` (plantilla: `templates/emisora_financieros.yaml`).

## Métricas por tipo de modelo

| Tipo | Métricas (en este orden) | Del motor | De `financieros.yaml` |
|---|---|---|---|
| corporativo | Ingresos, Utilidad bruta, EBIT, EBITDA, Utilidad neta | Ingresos, EBIT (= EBITDA − D&A), EBITDA, UN controladora | Utilidad bruta anual (A y E) y todo lo trimestral |
| banco | Ingresos por intereses, Margen financiero, Estimaciones preventivas, Margen financiero ajustado por riesgos (= MF − estimaciones, lo calcula el dashboard), Utilidad neta | MF, estimaciones, UN | Ingresos por intereses anual (A y E) y todo lo trimestral |
| fibra | Ingresos totales, NOI, EBITDA, FFO atribuible, AFFO | todas | todo lo trimestral |

## Reglas de captura

1. **Mismas definiciones, moneda y unidades que `modelo.yaml`.** La UN es la que usa el modelo (controladora;
   en GFNORTE, atribuible al accionista común). El EBIT trimestral es EBITDA − D&A, como en el motor.
2. **Periodos trimestrales:** 1T24 a 3T26 reportados (con fuente por trimestre en `trimestral.fuentes`) y
   4T26E a 4T27E estimados.
3. **Cuadre** (lo verifica `python -m tools.dashboard validar <ruta>`, tolerancia 0.5%):
   - trimestres reportados de 2024 y 2025 = anual histórico del modelo (si una reexpresión lo impide, explicar
     en `notas.cuadre_<año>`);
   - 1T26 + 2T26 + 3T26 + 4T26E = 2026E del modelo; 1T27E..4T27E = 2027E del modelo (obligatorio).
4. **Estimados** con su racional en `supuestos` (estacionalidad, margen bruto, rendimiento de activos, etc.),
   consistentes con el modelo anual. La utilidad bruta / ingresos por intereses estimados cubren todos los años
   proyectados del modelo.
5. **Sin dato o sin sentido económico:** `null` y explicación en `notas.<métrica>` ("no aplica: ..." o
   "[DATO PENDIENTE] ..."). Nunca inventar.

El Head revisa y aprueba los `financieros.yaml` (cuadre y fuentes) y solo entonces agrega `revisado_por: head-of-research`; `construir` ignora los archivos sin esa marca.

## Base de datos SQLite

`python -m tools.dashboard construir` primero genera `research/base/arquimedes.db` y después arma la página **leyendo solo de la base** (flujo YAML → SQLite → página) (ver `research/base/README.md`):
mismas cifras que la página (anual del motor + complementos y trimestres aprobados), valuación y notas. Es un
consolidado de solo lectura; la fuente oficial siguen siendo los YAML.

**Historial unificado (desde 2026-12-08).** Hay una sola historia por tipo de dato:

- **Anual, PO y recomendación:** los envíos de consenso (`research/envios/*.json`, `python -m tools.modelo exportar`;
  ver `docs/arquitectura_consenso.md`). `construir` los importa a las tablas `envios`, `envios_recomendaciones` y
  `envios_estimados` (y a la vista `v_historial_po`); la página muestra el historial de recomendación y PO de cada
  emisora desde ahí. Ninguna otra tabla guarda historia anual ni de valuación.
- **Trimestral:** los envíos v1 no llevan trimestres, así que cuando cambian cifras trimestrales aprobadas el Head
  guarda una foto (`python -m tools.dashboard foto --motivo "..."`), que solo copia la frecuencia trimestral a
  `fotos_cifras` y a `research/base/historial/*.csv`. Sirve para medir revisiones trimestrales y estimado vs reportado.

## Perfiles de presentación

Algunas emisoras se modelan con un tipo cuyas etiquetas no describen bien su negocio. `tools/dashboard` (`PERFILES`)
cambia solo la presentación: mismas claves y filas del motor, otras etiquetas y otra línea derivada.

| Perfil | Se aplica a | Líneas |
|---|---|---|
| `aseguradora` | modelo `banco` con subsector `seguros` en `universo.yaml` | Primas devengadas (`ingresos_por_intereses`), Costo técnico = adquisición + siniestralidad (`estimaciones_preventivas`), **Utilidad técnica** = primas − costo técnico (derivada), Producto de inversiones (`margen_financiero`), Utilidad neta. Márgenes sobre primas devengadas |
