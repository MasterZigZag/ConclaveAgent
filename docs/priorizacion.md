# Marco de priorización de cobertura

No es posible cubrir todo un mercado a la vez. Este marco usa el mercado actual, la BMV; en otro mercado se usa su índice. Las empresas
que pide una ronda de Conclave no pasan por esta priorización. El Head of Research prioriza con este marco y lo revisa cada mes
(o cuando el usuario cambie objetivos). El resultado se refleja en `research/universo.yaml` (`prioridad`) y en
`research/pipeline.md` (olas).

## Score por emisora (0-5 en cada criterio)

| Criterio | Peso | Cómo medirlo |
|---|---|---|
| Relevancia en el índice | 30% | peso en el S&P/BMV IPC / valor de mercado flotante |
| Liquidez | 25% | importe promedio diario operado (ADTV) 3-6 meses |
| Interés del inversionista / catalizadores | 20% | eventos próximos (resultados, M&A, regulación, T-MEC), dispersión de opiniones |
| Disponibilidad de información | 15% | calidad del reporte, guía de la empresa, datos sectoriales públicos |
| Relevancia temática para la estrategia | 10% | exposición a temas macro de la casa (nearshoring, tasas, consumo, remesas, FX) |

`score = Σ peso × calificación`. Prioridad 1 si score ≥ 3.5, 2 si 2.5-3.5, 3 el resto.

## Reglas de secuencia

1. **Macro primero:** sin `supuestos_macro.yaml` vigente no se inicia ningún modelo.
2. **Amplitud antes que profundidad:** la primera ola cubre al menos una emisora por sector (el líder por peso
   en IPC), para que el Strategist tenga lectura bottom-up de todos los sectores lo antes posible.
3. **Capacidad:** un analista no lleva más de 2 inicios de cobertura simultáneos; los reportes trimestrales de
   emisoras ya cubiertas tienen prioridad sobre nuevos inicios en temporada de resultados.
4. **Cobertura del índice:** meta orientativa de cubrir ~50% del peso del IPC tras la ola 2 y ~75% tras la ola 3.
5. **Pares juntos:** cuando un subsector se compara entre sí (aeropuertos, autoservicios, bancos), conviene
   iniciarlos en la misma ola o en olas consecutivas para tener la tabla de pares completa.
6. Re-priorizar cuando haya catalizadores (OPAs, escisiones, cambios regulatorios, sorpresas de resultados).
7. **Masa crítica para el Strategist** (decisión del usuario, 2026-11-26): la primera nota de estrategia se
   publica solo cuando haya cobertura aprobada de al menos ~50% del peso del IPC **y** al menos 2 emisoras en
   la mayoría de los sectores (para que la vista sectorial sea bottom-up y no anecdótica). El Head propone el
   momento al usuario; antes de eso no se lanza al Strategist.

## Propuesta inicial (borrador del Head, sujeta a validación de datos de mercado)

| Ola | Contenido |
|---|---|
| 0 | Macro inicial (supuestos de la casa + reporte), validación del universo |
| 1 | Un líder por sector: WALMEX, GFNORTE, AMX, GMEXICO, ASUR, FUNO |
| 2 | Resto de prioridad 1 (FEMSA, CEMEX, el otro aeropuerto, VESTA) + pares clave de prioridad 2 |
| 3 | Prioridad 2 por score; expansión de la tabla de pares por subsector; primera nota del Strategist al alcanzar masa crítica |
