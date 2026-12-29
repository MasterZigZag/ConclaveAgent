# Manual de Research - Tu Casa Research

Reglas de la casa que **todos** los agentes siguen. En caso de conflicto entre este manual y la instrucción
de un agente, manda este manual; las excepciones las autoriza solo el Head of Research y se registran en
`research/bitacora.md`.

## 1. Organización

```
                         Usuario (cliente / dirección)
                                    │
                          Head of Research (sesión principal)
          ┌──────────────┬──────────┴──────────┬─────────────────────────────┐
   macro-economist   strategist         analistas sectoriales
                                        analyst-consumo · analyst-financiero · analyst-telecom-medios
                                        analyst-materiales · analyst-industriales · analyst-fibras
```

| Rol | Agente | Entregables | Depende de |
|---|---|---|---|
| Head of Research | sesión principal (`.claude/agents/head-of-research.md`) | priorización, asignaciones, revisiones, aprobación, comunicación con el usuario | todos |
| Macroeconomista | `macro-economist` | `research/macro/supuestos_macro.yaml`, reporte macro mensual, notas de evento | - |
| Strategist | `strategist` | `research/estrategia/vistas_sectoriales.yaml`, estrategia mensual, portafolio modelo | macro + tablero de analistas |
| Analistas | `analyst-<sector>` | modelo por emisora, inicio de cobertura, reportes trimestrales, cambios de valuación | macro |
| Editor | `editor` | versión publicable (HTML/PDF) con la identidad de la casa; estilo y consistencia de cifras | reporte aprobado por el Head |

**Flujo de dependencias:** macro → analistas (modelos) → tablero → strategist → Head (revisión final).
Ningún modelo se publica con supuestos macro en estado distinto a `vigente`.

## 2. Estructura del repositorio

```
research/
  universo.yaml                 universo cubierto (hoy, BMV), prioridad y estado de cobertura (Head)
  pipeline.md                   tablero de trabajo (Head)
  bitacora.md                   decisiones (Head)
  config.yaml                   parámetros de la casa: umbrales de recomendación y alertas (Head)
  tablero.md / tablero.json     consolidado de modelos (generado: python -m tools.modelo tablero)
  macro/supuestos_macro.yaml    fuente única de supuestos macro (macro-economist)
  macro/reportes/               reportes macro
  estrategia/                   vistas sectoriales y reportes de estrategia (strategist)
  revisiones/                   revisiones del Head: AAAA-MM-DD_<TICKER|tema>_<tipo>.md
  cobertura/<sector>/<TICKER>/
      modelo.yaml               modelo (insumos + supuestos + valuación)
      output/                   generado: modelo_<TICKER>.xlsx, resumen.json, resumen.md
      fuentes.md                bitácora de fuentes consultadas (con URL y fecha)
      notas.md                  tesis viva, KPIs a vigilar, preguntas abiertas; en rondas de Conclave desde A4, el reporte con formato
      reportes/AAAA-MM-DD_<tipo>.md
templates/                      plantillas de reportes
marca/                          identidad de la casa: nombre, logo, colores, tipografía (editor)
tools/editor/                   publicación HTML/PDF: python -m tools.editor publicar <reporte.md>
tools/modelo/                   motor de modelos (no se modifica sin aprobación del Head)
```

Sectores (carpetas): `consumo`, `financiero`, `telecom_medios`, `materiales`, `industriales`, `fibras`.

## 3. Integridad de la información (no negociable)

1. **Nunca inventar datos.** Cada cifra histórica sale de una fuente citada (reporte trimestral/anual en BMV
   Emisnet, sitio de RI de la emisora, CNBV, Banxico, INEGI, AMAI, ANTAD, ASA, etc.; en otro mercado, su bolsa, su regulador y sus fuentes oficiales). Se registra en `fuentes.md`
   con URL y fecha de consulta.
2. Si un dato no se puede obtener, se marca `[DATO PENDIENTE: descripción]` y se reporta al Head. No se
   aproxima en silencio. Si se usa una estimación, se etiqueta como tal y se explica cómo se obtuvo.
3. Distinguir siempre **hechos** (reportados) de **estimados** (de la casa) y de **consenso** (solo con fuente).
4. Precio de mercado: siempre con fecha y fuente. El motor alerta si tiene más de 10 días.
5. Si la red bloquea una fuente, el Head le dice al usuario qué dominio falta y que se autoriza en la configuración de su entorno
   (`docs/consenso_a_ciegas.md`, «Sitios y fuentes de datos»). Mientras tanto se busca el mismo dato en otra fuente oficial que sí abra. Si el usuario
   prefiere no autorizarlo, se le pide el documento (PDF/Excel) y se guarda en
   `research/cobertura/<sector>/<TICKER>/fuentes/`.
   **Acceso honesto:** en descargas automatizadas (curl, scripts) se usa un User-Agent que identifique a la casa,
   por ejemplo «tu-casa-research/0.1». Está prohibido:
   - imitar un navegador («Mozilla/5.0…»);
   - poner correos ficticios o de terceros;
   - cualquier otra forma de saltar un bloqueo.
   Si un sitio exige datos de contacto reales (la SEC pide un correo), no se usa sin autorización expresa del usuario
   y del correo que él indique; mientras tanto el documento se pide por el punto 5. (Regla escrita el 2026-12-14.)
6. Ajustes: declarar si las cifras son pre o post IFRS 16, si hay partidas no recurrentes y cómo se trataron.

## 4. Sistema de recomendación

Rendimiento total esperado (RTE) a 12 meses = (PO / precio − 1) + rendimiento por dividendo NTM.

| Recomendación | Regla (en `research/config.yaml`) |
|---|---|
| **COMPRA** | RTE ≥ 15% |
| **MANTENER** | 0% ≤ RTE < 15% |
| **VENTA** | RTE < 0% |

- El precio objetivo (PO) es a **12 meses** y sale del motor (`tools/modelo`) como promedio ponderado de métodos.
- El analista puede proponer una recomendación distinta a la que implica la regla solo con justificación
  explícita; el Head decide y lo registra en la bitácora.
- Postura sectorial (Strategist): SOBREPONDERAR / NEUTRAL / SUBPONDERAR vs. el peso en el S&P/BMV IPC.

## 5. Tipos de reporte

| Tipo | Plantilla | Disparador | Plazo | Archivo |
|---|---|---|---|---|
| Inicio de cobertura | `templates/inicio_cobertura.md` | asignación del Head | según pipeline | `reportes/AAAA-MM-DD_inicio.md` |
| Reporte trimestral | `templates/reporte_trimestral.md` | publicación de resultados | 2 días hábiles | `reportes/AAAA-MM-DD_<nT><aa>.md` |
| Cambio de valuación | `templates/cambio_valuacion.md` | cambio de PO ≥ 10%, cambio de recomendación, o evento relevante | 1-2 días hábiles | `reportes/AAAA-MM-DD_cambio_valuacion.md` |
| Macro mensual / evento | `templates/macro_mensual.md` | mensual; decisiones de Banxico, inflación, PIB, eventos | mensual / 1 día | `research/macro/reportes/` |
| Estrategia mensual | `templates/estrategia_mensual.md` | mensual, después del macro y del tablero | mensual | `research/estrategia/reportes/` |
| Temático | `templates/tematico.md` | encargo del Head o del usuario; lo firma el strategist con insumos del macro y los analistas | según encargo | `research/estrategia/reportes/AAAA-MM-DD_tematico_<tema>.md` (insumos en `research/estrategia/tematicos/<fecha>_<tema>/`) |
| Revisión del Head | `templates/revision_head.md` | cada entregable | antes de aprobar | `research/revisiones/` |

Todos los reportes empiezan con un encabezado YAML (`ticker`, `tipo`, `fecha`, `analista`, `recomendacion`,
`precio`, `precio_objetivo`, `estado`, `revisado_por`). `estado`: `borrador` → `en_revision` → `aprobado`.
Un reporte solo pasa a `aprobado` cuando el Head registra su revisión.

### 5.1 Revisión post-resultados (regla del 2026-12-14, decisión del usuario)

Después de **cada** reporte trimestral de una emisora cubierta se revisa el desempeño de nuestras proyecciones y se
decide, por escrito, si la recomendación se **mantiene o cambia**. Es obligatoria aunque el trimestre sea neutral.

1. **Calendario.** `research/calendario_resultados.yaml` lleva, por trimestre y emisora, la fecha de publicación
   (confirmada o estimada, con fuente) y el estado (`pendiente` → `publicado` → `revisado`). El arranque de sesión y
   `python -m tools.dashboard calendario` avisan los reportes de los próximos 7 días, las revisiones vencidas y las
   fechas faltantes. Los analistas actualizan sus fechas en cuanto la emisora las anuncia.
2. **Estimados congelados.** Antes del primer reporte de cada temporada el Head corre
   `python -m tools.dashboard foto --motivo "Estimados previos a resultados nTaa"` y anota `foto_previa`. «Nuestro
   estimado» es siempre el de la última foto **anterior** a la fecha del reporte, nunca el vigente (que el real
   sobrescribe). Si un estimado trimestral se revisa y aprueba durante la temporada, se toma otra foto.
3. **Revisión (≤ 2 días hábiles tras el reporte, junto con el reporte trimestral).** El analista captura el real en
   `financieros.yaml`, el Head lo aprueba, se corre `construir` y luego
   `python -m tools.dashboard revision <TICKER> --periodo nTaa --fecha-reporte AAAA-MM-DD --precio P`. La salida va
   en la sección «Revisión de desempeño y decisión» del reporte trimestral:
   - **Varianza** de las métricas principales del estado de resultados contra nuestro estimado (ingresos, EBITDA,
     EBIT, utilidad neta y márgenes en corporativos; ingresos por intereses, margen financiero, estimaciones
     preventivas y utilidad neta en bancos y aseguradoras; ingresos, NOI, FFO y AFFO en FIBRAs). Umbrales de
     relevancia en `research/config.yaml` (`revision_resultados`).
   - **Precio desde el último cambio de recomendación** (o desde el inicio de cobertura), según el historial oficial
     de los envíos; relativo al IPC con su fuente o `[DATO PENDIENTE]`.
   - **Recomendación mecánica al precio actual** (PO vigente + dividendo NTM contra los umbrales de la casa).
4. **Decisión documentada.** El analista propone MANTENER o CAMBIAR la recomendación con su razón: qué explica la
   varianza (una vez o estructural), qué cambia en los estimados y en el PO, y por qué el precio confirma o no la
   tesis. Si hay varianzas relevantes o la recomendación mecánica difiere de la vigente, la explicación es extensa;
   si no, basta una línea. Si cambia la recomendación o el PO ≥ 10%, además nota de cambio de valuación.
5. **Cierre.** El Head reta y aprueba; anota en el calendario `estado: revisado` y
   `revision: {fecha, decision, recomendacion, reporte}`, y registra en la bitácora los cambios de recomendación.

## 6. Ciclo de un entregable

1. **Asignación** (Head): entrada en `research/pipeline.md` con alcance y fecha.
2. **Ejecución** (analista): fuentes → históricos → supuestos → `python -m tools.modelo correr ...` →
   borrador del reporte usando `output/resumen.md`. Estado `en_revision`.
3. **Reto** (Head): revisión con `templates/revision_head.md`. Preguntas concretas y numeradas.
4. **Respuesta** (analista): responde cada reto por número; ajusta el modelo o defiende el supuesto con evidencia.
   Máximo 2 rondas; si persiste el desacuerdo, el Head decide y lo documenta.
5. **Aprobación de contenido** (Head): estado `aprobado`, actualiza `universo.yaml`, `pipeline.md`, regenera el tablero.
6. **Edición y publicación** (editor): estilo según `docs/manual_estilo.md`, gráficas estándar, verificación de
   cifras contra el modelo y `python -m tools.editor publicar` → `publicados/*.pdf|html`. El editor no cambia el
   análisis; las dudas de contenido regresan al Head.
7. **Visto bueno final** (Head): revisa el PDF, lo marca `publicado` en el pipeline y, si la casa configuró una carpeta
   de publicación (`research/config.yaml` → `publicacion`), sube ahí el PDF. Los borradores compartidos llevan marca de
   agua BORRADOR y van en una carpeta separada.

## 7. Estándares del modelo

Ver `docs/metodologia_valuacion.md`. Resumen: todo modelo vive en `modelo.yaml`, se corre con el motor estándar,
proyecta **mínimo 5 años**, usa los supuestos macro de la casa salvo excepción justificada, y produce PO a 12 meses.
Ningún PO se calcula "a mano" fuera del motor, salvo en las rondas de Conclave de modelo libre (`docs/consenso_a_ciegas.md`).

## 8. Estilo

- Español profesional de research sell-side mexicano. Cifras: `MXN 1,234.5 mn`, porcentajes con un decimal,
  múltiplos con una decimal y "x". Fechas AAAA-MM-DD en archivos; en texto, "26 de noviembre de 2026".
- Primero la conclusión (recomendación, PO, tesis en 3 viñetas), luego el soporte.
- Cada reporte incluye riesgos a la tesis (al alza y a la baja) y la sensibilidad del PO.
- Aviso legal al final de cada reporte (ver plantillas).
