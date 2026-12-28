---
ticker: TICKER
tipo: inicio_cobertura
fecha: AAAA-MM-DD
analista: analyst-<sector>
recomendacion: COMPRA | MANTENER | VENTA
precio: 0.00            # MXN, con fecha
precio_objetivo: 0.00   # 12 meses, del motor
rendimiento_total_esperado: 0.0%
estado: borrador        # borrador | en_revision | aprobado
revisado_por: null
---

# [Emisora] (TICKER): [Título con la tesis en una frase]

**Inicio de cobertura | [RECOMENDACIÓN] | PO 12m: MXN [x.xx] | Precio: MXN [x.xx] ([fecha]) | RTE: [x.x]%**

## Tesis en tres puntos
1. ...
2. ...
3. ...

## Datos clave
(Tabla de `output/resumen.md`: valor de mercado, ADTV, peso en IPC, flotante, estimados 2 años históricos + 5
proyectados de ingresos, EBITDA, UN, UPA, DPA, márgenes, deuda neta/EBITDA, P/U, VE/EBITDA, rend. dividendo.)

## 1. La empresa
Modelo de negocio, segmentos y mezcla de ingresos/EBITDA, geografías, accionistas de control, gobierno corporativo.

## 2. Industria y posición competitiva
Tamaño y crecimiento del mercado, participación, competidores (locales e internacionales), barreras de entrada,
regulación. Datos con fuente.

## 3. Motores de la tesis
Desarrollar cada punto con evidencia cuantitativa y KPIs a vigilar.

## 4. Desempeño histórico
5 años: crecimiento, márgenes, ROIC/ROE vs costo de capital, conversión de flujo, asignación de capital.

## 5. Proyecciones (5+ años)
{{grafica:estimados}}

Supuestos clave año por año y su justificación vs historia, guía de la empresa y macro de la casa
(`research/macro/supuestos_macro.yaml`). Tabla de supuestos.

## 6. Valuación
- Métodos, pesos y PO por método (del motor).
- Costo de capital: Ke de la casa y cómo se fijó, costo de la deuda, estructura objetivo, WACC y g.
- Múltiplos objetivo vs historia (promedio ±1σ) y vs pares (tabla de pares).
{{grafica:valuacion}}

{{tabla:sensibilidad}}

- Sensibilidad WACC/Ke × g (de `output/resumen.md`).
- **Escenarios:** alcista / base / bajista con supuestos y PO de cada uno.

## 7. Riesgos
A la baja y al alza, con impacto estimado en el PO cuando sea posible.

## 8. ESG y gobierno corporativo
Puntos relevantes para la tesis (no lista genérica).

## Anexo: estados financieros proyectados
Resultados, balance y flujo de `output/modelo_TICKER.xlsx`.

## Fuentes
Ver `fuentes.md` de la emisora (enumerar las principales).

{{AVISO_LEGAL: copiar templates/_aviso_legal.md}}
