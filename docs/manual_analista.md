# Playbook del analista sectorial

Procedimiento común para todos los `analyst-<sector>`. Las particularidades de cada sector están en el
archivo del agente (`.claude/agents/analyst-<sector>.md`).

## Al recibir una asignación

1. Lee `docs/manual_de_research.md`, `docs/metodologia_valuacion.md`, `research/macro/supuestos_macro.yaml`
   y, si existen, `notas.md`, `fuentes.md` y el último reporte de la emisora.
2. Si `supuestos_macro.yaml` no está `vigente`, avísalo en tu respuesta al Head (puedes avanzar históricos,
   pero no entregar PO como definitivo).
3. Valida la emisora: sigue listada, clave de pizarra y serie, cambios corporativos recientes. Actualiza tu
   hallazgo en la respuesta al Head (él mantiene `research/universo.yaml`).

## Inicio de cobertura

1. `python -m tools.modelo nuevo <TICKER> --sector <sector> --tipo <corporativo|banco|fibra>` (si no existe).
2. **Fuentes:** reportes anuales y trimestrales (BMV Emisnet / RI; en otro mercado, su bolsa o regulador), presentaciones a inversionistas,
   datos sectoriales oficiales. Registra cada una en `fuentes.md` (URL + fecha). Datos no disponibles:
   `[DATO PENDIENTE: ...]`, nunca inventados.
3. **Históricos** (5 años si es posible) en `modelo.yaml`; cuadra contra los reportes. Último trimestre en
   `market` (deuda neta, minoritario, capital, acciones).
4. **Supuestos** (≥ 5 años) con `rationale`: anclados en historia, guía de la empresa, KPIs del sector y macro.
   Construye el crecimiento de ingresos desde sus motores (volumen × precio, tiendas × ventas por tienda,
   cartera × tasa, ABR × ocupación × renta, tráfico × tarifa) y documenta ese cálculo en `notas.md`.
5. `python -m tools.modelo correr <ruta>`; resuelve o explica cada alerta.
6. Múltiplos objetivo: justifica contra historia de la emisora y pares (tabla de pares en el reporte).
7. Escenarios alcista/bajista: copia temporal del YAML (p. ej. `/tmp` o scratchpad), córrela y reporta el PO de
   cada escenario; no dejes copias dentro de `research/cobertura/`.
8. Redacta `reportes/AAAA-MM-DD_inicio.md` con `templates/inicio_cobertura.md`, usando tablas de
   `output/resumen.md`. Estado `en_revision`.
9. Actualiza `notas.md` (tesis, KPIs, preguntas abiertas, calendario).

## Reporte trimestral

1. Antes de resultados: mantén al día la fecha de reporte de tus emisoras en `research/calendario_resultados.yaml`
   (confirmada o estimada, con fuente). Tu estimado del trimestre queda congelado en la foto previa a la temporada
   (`foto_previa` del calendario); si lo revisas, pide al Head una foto nueva antes del reporte.
2. Al publicarse (≤ 2 días hábiles): captura el real en `financieros.yaml`; con la aprobación del Head corre
   `python -m tools.dashboard revision <TICKER> --periodo nTaa --fecha-reporte AAAA-MM-DD --precio P` y lleva la
   salida a la sección «Revisión de desempeño y decisión» del reporte (regla 5.1 del manual): varianza contra nuestro
   estimado congelado, precio desde el último cambio de recomendación, recomendación mecánica al precio actual y tu
   decisión de MANTENER o CAMBIAR la recomendación con su razón. Además, real vs consenso (solo con fuente), KPIs y guía.
3. Actualiza históricos/`market` y supuestos; corre el modelo; compara PO.
4. Redacta con `templates/reporte_trimestral.md`. Si el PO cambia ≥ 10% o cambia la recomendación, prepara
   también la nota de cambio de valuación.

## Cambio de valuación

Puente de PO desde el anterior (estimados, costo de capital/macro, múltiplo, paso del tiempo, deuda neta).
Plantilla `templates/cambio_valuacion.md`.

## Al responder retos del Head

- Responde **cada reto por número**: acepto (y qué cambié, con el nuevo PO) o defiendo (con evidencia y
  fuente). No cambies supuestos solo para complacer; tampoco defiendas lo indefendible.
- Vuelve a correr el modelo tras cualquier cambio y reporta PO/recomendación nuevos.

## Lo que entregas al Head (respuesta final de tu tarea)

Resumen breve: emisora, recomendación, PO, RTE, 3 viñetas de tesis, supuestos más sensibles, alertas
pendientes, datos pendientes y la lista de archivos creados/modificados. El Head no ve tu proceso, solo esto
y los archivos.

## Qué no haces

- No modificas `tools/modelo/`, `research/config.yaml`, `research/universo.yaml`, `research/pipeline.md`,
  ni archivos de otros sectores o de macro/estrategia.
- No marcas reportes como `aprobado`: solo el Head.
- No haces commits; el Head integra.
