---
ticker: TICKER
tipo: reporte_trimestral
periodo: nTaa           # ej. 3T26
fecha: AAAA-MM-DD
analista: analyst-<sector>
recomendacion: COMPRA | MANTENER | VENTA
precio: 0.00
precio_objetivo: 0.00
cambio_po: sin cambio | de X a Y
estado: borrador
revisado_por: null
---

# TICKER [nTaa]: [Titular: lectura del trimestre en una frase]

**[POSITIVO | NEUTRAL | NEGATIVO] | [RECOMENDACIÓN] | PO 12m: MXN [x.xx] | Precio: MXN [x.xx]**

## Lo importante
- 3-4 viñetas: qué sorprendió, por qué importa para la tesis, qué cambia en estimados.

## Resultados vs estimados
| MXN mn | nTaa | nTaa-1 | Var. a/a | Nuestro est. | Var. vs est. | Consenso* | Var. vs cons. |
|---|---|---|---|---|---|---|---|
| Ingresos | | | | | | | |
| EBITDA | | | | | | | |
| Margen EBITDA | | | | | | | |
| Utilidad neta | | | | | | | |
| UPA | | | | | | | |
*Consenso solo con fuente citada; si no hay, "n.d."

## Revisión de desempeño y decisión (regla 5.1)
Salida de `python -m tools.dashboard revision <TICKER> --periodo nTaa --fecha-reporte AAAA-MM-DD --precio P`
(varianza contra nuestro estimado congelado en la foto previa al reporte; precio desde el último cambio de
recomendación; recomendación mecánica al precio actual).

**Decisión: MANTENER | CAMBIAR a [COMPRA | MANTENER | VENTA].** Razón: qué explica cada varianza relevante (una vez o
estructural), qué cambia en estimados y PO, y por qué el precio confirma o no la tesis.

## Detalle operativo
KPIs del sector (mismas tiendas, volúmenes, tráfico de pasajeros, cartera y MIN, ocupación, etc.).

## Conferencia / guía
Mensajes de la administración y cambios de guía.

## Cambios a estimados
| | Año actual ant. | Año actual nuevo | Año sig. ant. | Año sig. nuevo |
|---|---|---|---|---|
| Ingresos | | | | |
| EBITDA | | | | |
| UPA | | | | |

## Valuación y recomendación
Impacto en el PO (puente de PO si cambia). Si el PO cambia ≥ 10% o cambia la recomendación, publicar además
una nota de cambio de valuación.

{{AVISO_LEGAL}}
