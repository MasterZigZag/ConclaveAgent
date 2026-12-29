# Metodología de modelos y valuación

Todos los modelos usan el motor `tools/modelo`. Esto garantiza que todas las emisoras se proyecten y valúen
de la misma forma, que el Head pueda auditar y comparar supuestos, y que el Strategist pueda agregar resultados.

## Uso

```bash
python -m tools.modelo nuevo WALMEX --sector consumo --tipo corporativo   # crea carpeta y plantilla
python -m tools.modelo validar research/cobertura/consumo/WALMEX/modelo.yaml
python -m tools.modelo correr  research/cobertura/consumo/WALMEX/modelo.yaml   # incluye el Montecarlo del PO
python -m tools.modelo montecarlo research/cobertura/consumo/WALMEX/modelo.yaml [--simulaciones N]
python -m tools.modelo montecarlo-portafolio  # riesgo conjunto del portafolio modelo y del IPC
python -m tools.modelo sigma-margenes         # calibra el σ de margen EBITDA por sector
python -m tools.modelo correr-todo     # tras un cambio de supuestos macro ([--sin-montecarlo] para una corrida rápida)
python -m tools.modelo tablero         # consolida research/tablero.md y tablero.json
python -m pytest tools/tests -q        # pruebas del motor
```

Salidas en `output/`: `modelo_<TICKER>.xlsx` (Resumen, Supuestos, estados, Ratios, Valuación, Sensibilidad,
Alertas), `resumen.json` (para tablero/Strategist), `resumen.md` (tablas listas para pegar en reportes) y
`montecarlo.json` (distribución del PO; ver la sección Montecarlo).
**No editar las salidas a mano**: se cambian los insumos en `modelo.yaml` y se vuelve a correr.

## Reglas comunes

- **Horizonte:** mínimo 5 años de proyección (`meta.projection_years`, el motor rechaza menos). Históricos:
  idealmente 5 años (mínimo 2). Año fiscal = calendario, salvo que se declare `meta.fiscal_year_end_month`.
- **Supuestos:** escalar o lista de un valor por año. Todo supuesto clave lleva justificación en `rationale`.
- **Costo de capital: cada casa determina su Ke** (es juicio de la casa, no un dato):
  - Camino (a), Ke directo: un Ke nominal en MXN de la casa en `research/config.yaml`
    (`costo_capital.ke_mxn_fijo`); el motor lo aplica a todos sus modelos. En modelos en USD el motor usa el
    equivalente por diferencial de inflación de largo plazo.
  - Camino (b), CAPM de Damodaran (`ke_mxn_fijo: null`): `Ke_USD = rf USD ajustada + β × ERP madura + λ × CRP México`,
    convertido a MXN con el diferencial de inflación de largo plazo. Insumos en `valuation` (`risk_free_usd`,
    `mature_erp`, `country_risk_premium`, `beta`, `country_risk_lambda`, `specific_risk_premium`); por defecto salen
    de `research/macro/supuestos_macro.yaml` (bloque `damodaran`).
  - En ambos caminos el Ke se justifica por escrito (qué riesgo remunera y contra qué referencias de mercado se
    comparó) y los insumos del CAPM siguen siendo obligatorios en el modelo (con (a) el motor los muestra como
    referencia). El parámetro de `research/config.yaml` lo fija el Head de la casa.
  - **WACC (corporativos):** Ke de la casa con el costo de la deuda de mercado de la emisora en su moneda
    (`cost_of_debt_pre_tax`) y su estructura objetivo.
  - **El M Bono no es la tasa libre de riesgo** del marco de referencia (incluye primas por plazo e inflación); se
    usa como referencia de mercado (yield gap del Strategist).
- **Moneda:** el modelo se construye en la moneda de reporte. Emisoras que reportan en USD (p. ej. GMEXICO,
  CEMEX, ORBIA, ALPEK, VESTA, FIBRAPL) usan Ke en USD y el PO se convierte a MXN con el FX a 12 meses de la casa.
- **Otros países, monedas y años fiscales:** sección «Otros mercados», al final.
- **Valuación a fecha:** los flujos se descuentan desde la fecha del precio; el primer año proyectado solo
  cuenta la fracción restante del año. Las partidas de balance (deuda neta, minoritario, capital) se toman del
  **último trimestre reportado** (`market.*`), no del último cierre anual.
- **Precio objetivo a 12 meses:**
  - métodos intrínsecos (DCF, ingreso residual, DDM): `PO = valor hoy × (1 + Ke) − dividendos NTM`;
  - métodos de múltiplos: múltiplo objetivo × métrica NTM **a la fecha objetivo** (a 12 meses), con deuda neta
    interpolada a esa fecha;
  - PO final = promedio ponderado (`valuation.weights`, debe sumar 1).
- **Controles del motor** (errores): menos de 5 años, listas de longitud incorrecta, falta de fuente, balance que
  no cuadra, WACC/Ke − g < 2 pp, pesos que no suman 1.
  **Alertas** (el Head las revisa): precio viejo, valor terminal > 75% del VE, g > crecimiento nominal de LP,
  caja negativa (financiamiento faltante), capital regulatorio aproximado < 11%, supuestos tomados por defecto,
  macro no vigente.

## Campos especiales (todos los modelos)

- `market.dividends_ntm_per_share` (en la moneda del modelo, no en la del precio): dividendos por acción a pagar en los 12 meses siguientes a la fecha del precio
  (decretados + esperados). Úsalo cuando hay extraordinarios decretados con pago próximo: el prorrateo anual los
  subestima. El precio es con derecho: **no** restes además esos dividendos de la deuda neta.
- `assumptions.acquisitions` (corporativo): monto de adquisiciones por año. Afecta balance (activo fijo) y caja,
  pero no el FCFF descontado (se suponen de VPN neutro). Una adquisición cerrada antes de la fecha de valuación ya
  está en la deuda neta del último trimestre: no la vuelvas a capturar.
- `valuation.net_debt_adjustment` (corporativo y FIBRA; opcional, por omisión 0): pasivos que la casa considera deuda
  y que no están en `market.net_debt` (p. ej. revaluación cambiaria posterior al balance, derivados, pasivo laboral).
  Monto positivo = resta valor. Se resta al llegar al capital en el DCF, en VE/EBITDA y en el NAV. Va justificado en
  `valuation.rationale`.
- `assumptions.hybrid_coupons` y `market.hybrid_capital` (corporativo): notas perpetuas o híbridos clasificados en
  capital. Los cupones (después de impuestos, por año) salen de la utilidad al accionista común y de la caja; el
  principal se resta del valor del capital en DCF y múltiplos. En bancos, los cupones AT1 van en la línea de
  minoritario. La historia de `net_income` debe ser la utilidad al común.
- `assumptions.minority_payout` (corporativo): fracción de la utilidad de minoritarios que se les paga como dividendo
  (sale de la caja y del minoritario). Úsalo cuando una subsidiaria con minoritario relevante reparte (p. ej. KOF en
  FEMSA); sin él, el minoritario proyectado (y el de mercado escalado en múltiplos) crece de más.
- **Valor del minoritario en `market.minority_interest`: mismo lente que el activo** (regla del Head, 2026-12-03;
  sustituye a "listado a mercado"). El minoritario se valúa con los mismos supuestos con que la casa valúa los flujos
  de la subsidiaria: su parte del DCF de la subsidiaria con el macro y el deck de la casa, o el valor de la casa si
  la subsidiaria tiene cobertura (p. ej. KOF dentro de FEMSA). Restar a mercado el minoritario de un activo que el DCF
  valúa con otros supuestos castiga (o premia) dos veces. El valor a mercado y la suma de partes a mercado se
  reportan como sensibilidad. Minoritarios inmateriales o sin flujo separable: a libros.
- `valuation.multiples.dividend_yield_target` (corporativo): PO = DPA NTM a la fecha objetivo / rendimiento objetivo.
  Para vehículos que distribuyen casi todo su flujo (FIBRA E, holdings de flujo); se pondera en `weights` como
  `dividend_yield`.
- `historical.*` admite nulos en los años sin dato reportado (excepto el último año en las series requeridas).
  Nunca rellenes con estimados para "que corra el motor".
- **Beta:** entra en el Ke solo si la casa usa el camino (b) del costo de capital; con el camino (a) es referencia.
- **Beta (regla de la casa, 2026-11-29):** `python -m tools.beta <SÍMBOLO_YAHOO> --guardar <carpeta>/fuentes`.
  Replica el método de Damodaran: 2/3 × β de 2 años + 1/3 × β de 5 años, rendimientos semanales contra el **IPC**
  (índice local; la prima país captura el riesgo de México). Se compara con la beta sectorial de Damodaran
  (betaemerg/betaGlobal) y toda diferencia grande se explica (liquidez, R² bajo, cambio de negocio). La beta contra
  MSCI EM se reporta solo como referencia (el IPC tiene β ≈ 0.4 y R² ≈ 0.2 contra EEM: poco informativa). Desviarse de
  la beta de la herramienta requiere justificación y visto bueno del Head.
- **Prueba contra 1 (regla de la casa, 2026-12-09, decisión del usuario):** se usa la beta de la casa solo si es
  significativamente distinta de 1 (prueba t bilateral al 95%, |t| > 1.96); si no, **β = 1**. Error estándar de la
  beta combinada con la covarianza de las ventanas anidadas: EE = √(4/9·EE₂² + 5/9·EE₅²). `tools.beta` lo calcula
  (`beta_regla`, `t_vs_1`). **No hay excepciones de beta:** las que existían (bottom-up por iliquidez o cambio
  estructural, Dimson, proxy de otra emisora) pasaron a β = 1; esas alternativas solo se reportan como sensibilidad.
  Si la beta resultante es 1, λ con operaciones fuera de México = 1 × CRP ponderada / CRP México.
- **Beta corregida por caja (regla de la casa, 2026-12-05):** si la caja neta excedente (fuera de fideicomisos o
  vehículos de proyecto, neta de la deuda de proyecto) supera 15% del valor de mercado del capital, la beta de la
  regresión mide un capital diluido por caja y no se aplica tal cual a los flujos operativos. Se calcula
  β operativa = β regresión ÷ (1 − caja neta / valor de mercado del capital) y se reapalanca a la estructura objetivo;
  la caja se suma al valor. La beta sin corregir y la bottom-up sectorial van como sensibilidades.
  Con la prueba contra 1, la corrección solo aplica cuando la beta de la regresión es significativamente distinta de 1.
- Riesgo país por operaciones (regla de la casa, 2026-11-29): cuando una emisora tiene operaciones
  relevantes fuera de México, `country_risk_lambda = β × CRP ponderada por ingresos / CRP México`, con la tabla
  `ctryprem` de Damodaran (EUA con su CRP de tabla, no cero); documentar pesos y fuentes. Emisoras domésticas: λ = β.

## Modelo `corporativo` (empresas no financieras)

- Ingresos (crecimiento) → EBITDA (margen) → D&A, EBIT → gasto financiero neto (tasa × deuda inicial −
  rendimiento × caja inicial) → impuestos → minoritario → utilidad neta controladora, UPA y DPA (payout).
- Balance simplificado e integrado: caja (cuadre por flujo), capital de trabajo (% ingresos), activo fijo neto
  (+capex −D&A), otros activos netos constantes, deuda (emisión/amortización explícita), minoritario y capital.
- **DCF FCFF:** FCFF = EBIT·(1−t) + D&A − capex − ΔCT. WACC con estructura objetivo; valor terminal de Gordon;
  convención de medio año por defecto. Se reporta el VE/EBITDA implícito en el valor terminal como cruce.
- **Múltiplos:** VE/EBITDA objetivo y/o P/U objetivo. El múltiplo se justifica contra su historia (promedio y
  ±1 desviación estándar de 5 años) y pares (locales y LatAm/EM).
- Los pesos entre métodos son juicio de cada casa.
- **Criterios de la casa:**
    - **Estructura de capital por punto fijo:** cuando la acción está deprimida, la estructura objetivo es la que
      resulta en la fecha del PO (D / (D + E al PO)), no el promedio a mercado, que es circular.
    - **Participaciones remanentes** (p. ej. tras vender una parte a un socio) se valúan netas del ISR de una venta
      a nuestro valor cuando hay pasivo diferido en balance, y con descuento por falta de control si aplica.
    - **RONIC terminal = WACC** salvo ventaja demostrada; el capex terminal se calibra para cumplirlo cuando cambian
      el WACC o el NOPAT.
    - **Caja excedente al rendimiento de la caja (2026-12-09):** cuando la caja neta excedente supera 15% del valor de
      mercado (mismo umbral que la corrección de beta por caja), se declara `valuation.excess_cash` (monto incluido en
      `market.net_debt`) y, en el paso del valor por acción de hoy al PO a 12 meses, esa parte crece a su rendimiento
      (`valuation.excess_cash_yield`; por omisión el `cash_yield` del primer año proyectado) y no al Ke. Si el primer
      año proyectado ya trae trimestres reportados o efectos de una sola vez, el analista da el rendimiento de los
      próximos 12 meses.

## Modelo `banco` (bancos y grupos financieros)

- Cartera (crecimiento) → activos (cartera/activos) → activos productivos → margen financiero (MIN × activos
  productivos promedio) + comisiones + otros → estimaciones (costo de riesgo × cartera promedio) → gastos
  (índice de eficiencia) → impuestos → utilidad neta. Capital = capital previo + UN − dividendos − recompras.
- **Ingreso residual:** valor = capital actual + VP(UN − Ke × capital inicial) + valor terminal sobre el ROE
  sostenible del último año.
- **P/VL justificado** = (ROE sostenible − g) / (Ke − g) sobre el VL por acción a la fecha objetivo.
- Opcional P/U objetivo. Los pesos entre métodos son juicio de cada casa.
- El MIN debe ser consistente con la trayectoria de tasa Banxico del macro (sensibilidad del margen a ±100 pb).
- Aseguradoras y otras financieras no bancarias (p. ej. Q, BOLSA) usan `corporativo` o `banco` según el
  generador de valor; el analista lo justifica en el inicio de cobertura.

## Modelo `fibra` (FIBRAs e inmobiliarias de renta)

- ABR (crecimiento) × ocupación × ingreso por m² ocupado (crecimiento = inflación/indexación + spreads de
  renovación + FX) → ingresos → NOI (margen) → EBITDA (− administración) → FFO (− interés neto) → AFFO
  (− capex de mantenimiento) → distribuciones (payout de AFFO) por CBFI.
- Balance: propiedades de inversión (+ desarrollo + mantenimiento + revaluación), caja, deuda, patrimonio.
- Minoritarios (vehículos consolidados, p. ej. Fibra NEXT en FUNO): `historical.minority_equity` (y opcional
  `minority_ffo`), `assumptions.minority_pct_ffo` y `market.minority_interest`. El FFO/AFFO y la distribución por
  CBFI son los atribuibles; el NAV descuenta al minoritario; LTV y cap rate implícito usan cifras consolidadas.
  LTV y deuda neta/EBITDA se vigilan contra límites regulatorios (CNBV) y covenants.
- **DDM** de distribuciones por CBFI; **NAV** = NOI forward / cap rate − deuda neta; **rendimiento AFFO objetivo**.
- Los pesos entre métodos son juicio de cada casa. Si el Ke de la regla de beta queda debajo del M Bono a 10
  años, DDM 20%, NAV 45%, AFFO 35% (el DDM es el método más sensible a un Ke bajo).
- **NAV neto de la plataforma (FIBRAs con asesor externo o administración interna):** el NAV se reporta neto del
  costo de plataforma (comisión del asesor y gasto corporativo no recuperable) capitalizado al mismo cap rate del NOI,
  porque el inversionista no recibe el NOI bruto.
- Desarrolladores con estructura de SAB (p. ej. VESTA) pueden usar `corporativo` (DCF) o `fibra` (NAV);
  se justifica.

## Ratios de rentabilidad (hoja Ratios; se grafican en el dashboard)
- `corporativo`: **ROIC** = NOPAT / capital invertido promedio (capital de trabajo neto + activo fijo + otros activos
  netos). NOPAT histórico = EBIT × (1 − tasa efectiva del año, acotada a 0-50%) cuando la utilidad antes de impuestos es
  positiva; proyectado = EBIT × (1 − tasa del supuesto). **ROE** = utilidad controladora / capital promedio. **ROA
  (activos netos)** = utilidad controladora / activos netos promedio (caja + capital de trabajo neto + activo fijo +
  otros netos = deuda + minoritario + capital): el modelo no lleva el activo total bruto, por eso se rotula así.
- `banco`: **ROE** y **ROA** (utilidad / activo total promedio).
- `fibra`: **AFFO / NAV contable** = AFFO por CBFI / NAV contable por CBFI promedio del año (rendimiento en efectivo
  del patrimonio a valor en libros).

## Montecarlo del precio objetivo
`tools/modelo/montecarlo.py`; parámetros de la casa en `research/config.yaml` (bloque `montecarlo`, solo el Head los
cambia). `correr` y `correr-todo` lo generan en `output/montecarlo.json` junto con el modelo, así que siempre
corresponde al PO vigente (el dashboard descarta una simulación cuyo PO base o precio ya no coincide). El Montecarlo
nunca toca el escenario base: el PO publicado es el del modelo sin choques.
- **Qué se simula:** 2,000 corridas del modelo COMPLETO (proyección, balance, todos los métodos y su ponderación).
  En cada una se sortea un choque por variable, aplicado a todos los años proyectados (incertidumbre sobre el nivel
  del escenario). Los choques son independientes entre sí y centrados en el caso base.
- **Año en curso (2026-12-11):** todos los choques operativos (idiosincráticos y commodities) pesan por año con la
  exposición w: 0 en años anteriores al de la fecha del precio, la fracción del año que falta por transcurrir en ese
  año y 1 después. Aditivos (crecimientos, ocupación, costo de riesgo): x + w·δ; relativos (márgenes, MIN, capex,
  eficiencia): x·(1 + w·(f − 1)). Lo ya transcurrido del año está observado y no se choca.
- **Simulación conjunta (2026-12-09):** los choques **comunes** de la simulación i (Ke, g, re-rating, cap rate, FX y
  cada commodity) son **los mismos para todas las emisoras**: se sortean con un generador común sembrado con la semilla
  de la casa + i (`sorteo_comun`; cada commodity con su propio generador, para que agregar uno no mueva a los demás).
  Los **idiosincráticos** (operativos de cada emisora) usan la semilla de la casa + crc32 del ticker. La simulación i
  es así un mismo estado del mundo para toda la cobertura, y el riesgo del portafolio y del IPC se mide sumando PO
  simulados (`montecarlo-portafolio`, abajo) en lugar de acotarlo.
- **Choques comunes (desviación estándar):** costo de capital ±100 pb (vía la prima específica del Ke: mueve también
  el WACC); crecimiento terminal ±50 pb; múltiplos y rendimientos objetivo ±15% (un solo choque: re-rating); cap rate
  ±50 pb; USDMXN a 12 meses ±8% (solo emisoras que reportan en USD); commodities: un factor lognormal f_c (media 1) por
  commodity con el σ de `montecarlo.commodities.<nombre>.sigma_rel` (σ del nivel de precio normalizado; los calcula el
  analista de materiales y los aprueba el Head). Los commodities se sortean independientes entre sí (la correlación
  entre metales no se modela).
- **Choques idiosincráticos:** corporativo: crecimiento de ingresos con **σ anual por sector** (abajo; ±200 pb
  persistentes si el sector no tiene σ propio), margen EBITDA con **σ por sector**
  (abajo; ±8% relativo si el sector no tiene σ propio), capex/ingresos ±10% relativo. Banco: crecimiento de cartera
  ±200 pb (captación y comisiones lo acompañan), MIN ±5%, costo de riesgo ±20% relativo con tope de ±150 pb (en la
  aseguradora el "costo de riesgo" es el índice de adquisición + siniestralidad), eficiencia ±4%. FIBRA: ocupación
  ±150 pb (tope 99.5%), crecimiento de la renta ±150 pb, margen NOI ±3%.
- **σ de margen EBITDA por sector** (`montecarlo.corporativo.margen_ebitda_rel_por_sector`): se calibra con la historia
  de los propios modelos con `python -m tools.modelo sigma-margenes`. Por emisora corporativa: desviación estándar
  muestral de ln(margen_t / margen promedio) en sus años históricos (historical.ebitda / historical.revenue; se omiten
  años sin dato o con EBITDA ≤ 0; mínimo 3 años). Por sector (`meta.sector`): mediana de sus emisoras, con piso de 4% y
  tope de 30%. Calibración del 2026-12-09: consumo 6.6%, industriales 6.83%, materiales 12.31%, telecom 4.08%,
  financiero 4.1% (una sola emisora), fibras 4% (una sola emisora, en el piso). Son valores de la casa original:
  recalíbralos con tu cobertura.
- **σ del crecimiento de ingresos por sector** (`montecarlo.corporativo.crecimiento_ingresos_anual_por_sector`,
  2026-12-11): `python -m tools.modelo sigma-ingresos`. Por emisora corporativa: desviación estándar muestral de
  ln(ingresos_t / ingresos_t−1) en sus años históricos (mínimo 3 crecimientos); por sector, mediana de sus emisoras con
  piso de 3% y tope de 20%. A diferencia del resto de los choques, el de crecimiento es **independiente año por año**:
  cada año proyectado recibe su propio N(0, σ_anual), de modo que el nivel de ingresos sigue una caminata aleatoria y su
  dispersión crece con √k (un desplazamiento único para todos los años subestimaba los años cercanos). En "qué mueve el
  PO" se resume como Σε/√n. Sectores sin σ propio: desplazamiento persistente de ±200 pb. Calibración del
  2026-12-11: consumo 4.84%, industriales 12.35% (incluye la recuperación pos-COVID de aeropuertos en 2022), materiales
  10.3%, telecom 3% (piso; mediana 1.89%), financiero 5.08% (una sola emisora), fibras 3.84% (una sola emisora). Muestra corta
  (4 crecimientos en la mayoría de los modelos): se recalibra cuando se amplíen los históricos.
- **Bloque opcional `montecarlo` en `modelo.yaml`** (el validador rechaza claves desconocidas):
  - `sin_rerating: [pe]`: métodos a los que no se aplica el re-rating común porque su múltiplo es el **vehículo de un
    valor ponderado por escenarios discretos**, no un múltiplo de mercado (p. ej. los desenlaces de una fusión o de un
    cambio regulatorio). Método → múltiplo: pe → pe_target, ev_ebitda → ev_ebitda_target, dividend_yield →
    dividend_yield_target, affo_yield → affo_yield_target. El vehículo sigue moviéndose con la UPA (y el FX) simulados,
    porque el motor calcula su PO como múltiplo × UPA.
  - `commodities: [{nombre: cobre, elasticidad_ingresos: 0.85, elasticidad_ebitda: 1.6}, ...]` (solo corporativos):
    con el factor común f_c, el **nivel** de ingresos de los años proyectados se multiplica por f_c^e_ingresos (se
    ajusta el crecimiento del primer año expuesto y los demás conservan su tasa) y el EBITDA por f_c^e_ebitda, vía el
    margen: margen × f_c^(e_ebitda − e_ingresos), con tope [0, 0.95]. El año de la fecha del precio solo recibe el
    choque en la fracción del año que falta por transcurrir (lo ya transcurrido está observado). Un commodity sin σ en
    la config es error de validación. El choque idiosincrático de margen del sector sigue aplicando.
- **Rechazos:** si el motor rechaza la simulación i de una emisora (p. ej. WACC − g por debajo del mínimo de la casa),
  se re-sortean **solo los idiosincráticos**, hasta `intentos_idiosincraticos` (20) veces; los comunes de la
  simulación i nunca se cambian para una emisora sola, porque rompería la simulación conjunta. Si la corrida con solo
  los choques comunes (idiosincráticos en cero) también se rechaza, el rechazo lo causan los comunes y re-sortear no
  sirve: se registra de inmediato. Si sigue rechazada, el PO de esa simulación queda en `null`
  (`descartadas_conjuntas`; `descartadas_por_comunes` dice cuántas fueron por los comunes). Las estadísticas de la
  emisora usan solo las simulaciones válidas (`simulaciones`), es decir, la distribución condicional a que el modelo
  sea admisible, igual que antes con el re-sorteo completo.
- **Salidas:** percentiles del PO (P5-P95), media y desviación, probabilidad de cada recomendación con los umbrales de
  la casa, probabilidad de PO > precio, percentiles del rendimiento total, histograma, "qué mueve el PO"
  (correlación² de cada choque con el PO, normalizada; los commodities salen como «Commodities: <nombre>») y el vector
  `po_simulados` (PO por índice de simulación, 2 decimales, `null` si quedó rechazada). Semillas fijas: resultados
  reproducibles.
- **Bandas de estimados (`proyecciones`, 2026-12-11):** percentiles P10/P25/P50/P75/P90 por año proyectado de cada fila
  de las hojas Resultados y Ratios, sobre las simulaciones válidas. Solo los choques operativos mueven las proyecciones
  (Ke, g y múltiplos mueven el PO, no las cifras). El dashboard dibuja sobre cada año estimado el rango P25-P75 y la
  mediana; la barra sigue siendo el caso base. Se omite el año de la fecha del precio (ya trae trimestres reportados).
  Las métricas derivadas (p. ej. margen financiero ajustado) no llevan banda: el percentil de una resta no es la resta de
  percentiles.
- **Riesgo del portafolio y del IPC** (`python -m tools.modelo montecarlo-portafolio [--pesos ...]`,
  `tools/modelo/montecarlo_portafolio.py`): lee los `po_simulados` de cada emisora con peso, los pesos `peso` y
  `peso_ipc` de `portafolio_modelo` en `research/estrategia/vistas_sectoriales.yaml` (los miembros del IPC con peso
  cero en el portafolio, que no están en esa lista, se completan con las tenencias del NAFTRAC de la fecha de corte,
  normalizadas sin efectivo) y el precio y dividendo NTM de `research/tablero.json`. Por simulación: RTE de cada
  emisora = PO simulado / precio − 1 + dividendo NTM; RTE del portafolio y del IPC = suma ponderada; activo =
  diferencia. Reporta P5/P10/P50/P90/P95, P(RTE portafolio > RTE IPC), P(RTE IPC > 0), el nivel implícito del IPC y la
  fracción de varianza que explican los choques comunes (R² ajustado del RTE simulado sobre los z comunes, con
  términos cuadráticos e interacciones). Las simulaciones con algún PO `null` en una emisora con peso se excluyen y
  se reportan. Escribe `research/estrategia/montecarlo_portafolio.json`. Exige que todos los `montecarlo.json` sean
  de la simulación conjunta (misma semilla y número de simulaciones) y estén al día con el tablero.
- **Uso:** el PO publicado sigue siendo el caso base. La distribución sirve para retar la convicción: una
  recomendación con probabilidad baja de mantenerse (p. ej. < 50%) o un caso base lejos de la mediana se explica en
  el reporte.

## Checklist mínimo de un modelo (lo revisa el Head)

1. Históricos completos, cuadrados contra reportes, con fuente en `fuentes.md`.
2. Cada supuesto clave con justificación y comparado contra su historia de 5 años.
3. Coherencia con macro: crecimiento nominal vs PIB + inflación; tasas vs Banxico/M Bono; FX vs pronóstico.
4. Márgenes y ROIC/ROE de largo plazo razonables vs pares y vs costo de capital (sin creación de valor
   infinita en la perpetuidad).
5. Valor terminal < 75% del VE (o explicación), g ≤ crecimiento nominal de LP.
6. Sensibilidad (WACC/Ke × g) revisada; escenario alcista y bajista descritos en el reporte con su PO.
7. Cero alertas sin explicar.

## Otros mercados

El motor supone México y cierre en diciembre si el modelo no dice otra cosa. Para una empresa de otro país:

```bash
python -m tools.modelo nuevo <TICKER> --sector tecnologia --tipo corporativo --pais US --moneda USD --cierre-fiscal 9
```

**En el modelo** (`meta`):

| Campo | Qué es |
|---|---|
| `country` | País de riesgo, ISO de dos letras entre comillas (`"US"`). Obligatorio si el modelo no es en pesos, o en dólares con precio en pesos |
| `currency`, `market.price_currency` | Moneda de los estados y del precio, códigos ISO. Una acción que cotiza en peniques se captura en libras (`GBP`) |
| `fiscal_year_end_month` | Mes del cierre fiscal. Los años se nombran por el calendario en que cierran: el que termina en enero de 2027 es 2027 |

**En `research/macro/supuestos_macro.yaml`** (los captura el macroeconomista, con fuente y fecha):

```yaml
mercados:
  "US": {prima_riesgo_pais: <decimal>, moneda: USD, crecimiento_nominal: <decimal>, indice: "^GSPC"}
divisas:                                                                                  # no hace falta para MXN ni USD
  EUR: {por_usd_spot: <unidades por dólar>, por_usd_12m: <unidades por dólar>, inflacion: <largo plazo, decimal>}
```

`prima_riesgo_pais` es el CRP de Damodaran. `crecimiento_nominal` (en `moneda`) es el tope de g; si el modelo está en otra moneda, el motor lo
convierte con el diferencial de inflación. Sin él, el motor corre con una alerta. Si falta cualquier otro dato, se detiene y dice cuál. También se puede capturar en `valuation` con su justificación (`country_risk_premium`,
`inflation_local`, `fx_spot` y `fx_12m`, en moneda del precio por una unidad de la moneda del modelo).

**Impuestos.** `valuation.marginal_tax_rate` es obligatoria fuera de México: el 30% de la plantilla es la tasa mexicana.

**Claves.** Si el ticker ya existe en el universo (GAP es Grupo Aeroportuario del Pacífico y también Gap Inc.), usa un sufijo: `GAP.US`.

**Costo de capital.** Mismo marco: `Ke_USD = rf + β × ERP madura + λ × CRP del país`, llevado a la moneda del modelo con el diferencial de
inflación. El Ke fijo en pesos de la casa (`ke_mxn_fijo`) **no se aplica a otros países**, porque ya incluye el riesgo de México. Si tu casa
prefiere un Ke directo, fíjalo por país en `research/config.yaml`: `costo_capital.ke_usd_por_pais: {"US": <decimal>}` (nominal, en dólares).

**Beta.** `python -m tools.beta <SÍMBOLO> --pais US` (usa `mercados.US.indice`) o `--indice ^GSPC`. La acción y el índice deben cotizar en la
misma moneda: para un ADR usa la acción en su bolsa de origen.

**Trimestres.** `nTaa` es el trimestre fiscal de la empresa. Con cierre en septiembre, 1T27 es octubre a diciembre de 2026. En
`research/calendario_resultados.yaml` anota su `cierre` y su `foto_previa` en el renglón de la emisora.

**Umbrales de recomendación.** Son los mismos (15% y 0%) y el rendimiento se mide en la moneda del precio: 15% en dólares no equivale a 15% en
pesos. Tenlo presente al comparar emisoras de mercados distintos.
