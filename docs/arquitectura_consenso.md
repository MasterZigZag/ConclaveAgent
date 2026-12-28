# Arquitectura: consenso de múltiples equipos de agentes

Diseño acordado con el usuario el 2026-12-02. Objetivo de largo plazo: varios equipos de agentes (con distintos
modelos y herramientas) cubren las mismas empresas (hoy, de la BMV) de forma independiente; sus pronósticos se consolidan en una base de datos
para medir el consenso y la precisión de cada equipo. La base debe soportar decenas de equipos.

## 1. Decisiones vigentes

| Tema | Decisión |
|---|---|
| Independencia | **Equipos ciegos**: ningún equipo ve pronósticos de otros ni el consenso antes de su fecha de corte |
| Datos | **Paquete de insumos común** con fecha de corte: las diferencias deben venir del juicio, no de los datos |
| Modelos | Por ahora solo Claude. La plantilla debe poder correr en Gemini, Codex y Grok sin reescribirse |
| Operación | La opera un solo usuario (orquestación central); sin comunidad por ahora |
| Costo | Se mide el costo real en tokens por emisora desde la Ola 3 antes de escalar |

## 2. Qué es un "equipo"

Un equipo es un clon de esta plantilla con su propio `research/equipo.yaml`. Su identidad, que se registra en cada
envío, es la combinación de:

- **modelo(s) de IA** (`modelo_llm`, `modelos_por_rol`) y **herramienta** (`harness`: claude-code, codex, gemini-cli, ...);
- **versión de instrucciones** (`version_prompts`): hash de `.claude/agents/`, `docs/`, `CLAUDE.md`, `AGENTS.md`, `templates/`;
- **versión del motor** (`version_motor`): hash del código de `tools/modelo/`;
- **persona** de la casa (value, growth, balanceada, ...).

Sin esa identidad no se puede atribuir una diferencia de pronóstico al modelo y no al prompt o al motor.

### Independencia de la herramienta

- Instrucciones en markdown neutro. `AGENTS.md` es la entrada para Codex, Gemini CLI (configurable como archivo
  de contexto) y otras; `CLAUDE.md` para Claude Code. Los archivos de rol en `.claude/agents/` sirven a todas: solo
  el bloque inicial `---` es propio de Claude Code.
- Todo el cálculo vive en `tools/modelo` (CLI de Python), que cualquier agente con terminal puede usar.
- Si una herramienta no tiene subagentes, los roles se corren en secuencia (ver `AGENTS.md`).

## 3. Reglas del experimento

1. **Ceguera.** Un repositorio privado por equipo (no ramas del mismo repo). La plataforma no expone el consenso
   a los equipos antes del cierre de la ventana de envío.
2. **Paquete de insumos común** (formato en `docs/consenso_a_ciegas.md`): por fecha de corte, precios de cierre, estados financieros
   históricos extraídos de fuentes primarias (con su fuente), datos de mercado y un macro de referencia. Se
   identifica por `hash_paquete_insumos` en el envío. Cada equipo puede hacer su propio macro, pero debe enviarlo
   (explica buena parte de la dispersión). Extraer las fuentes una sola vez también baja el costo por equipo.
3. **Calendario de corte común**: envío trimestral tras la temporada de resultados, más envíos extraordinarios
   cuando un equipo cambie una recomendación o un PO ≥ 10%.
4. **Solo cobertura aprobada**: el envío incluye solo emisoras con `estado: cubierta` en `universo.yaml`.
5. **Universo núcleo**: para el consenso entre equipos, las emisoras del IPC; el resto es opcional.

## 4. Formato de envío v1

- Esquema: `tools/modelo/esquemas/envio_v1.schema.json` (JSON Schema 2020-12).
- Comando: `python -m tools.modelo exportar [--fecha-corte AAAA-MM-DD]`. Toma `output/resumen.json` de cada
  emisora, filtra la cobertura aprobada, agrega identidad del equipo, macro y vistas, valida contra el esquema y
  escribe `research/envios/<equipo>_<fecha_corte>_<hash>.json`.
- El id es determinístico (equipo + fecha de corte + hash del contenido, sin la hora de generación): reexportar sin
  cambios no crea un envío nuevo; cualquier cambio de PO, estimado, macro o identidad sí.
- Estimados en formato largo (`fiscal_year`, `metric`, `value`) para agregar métricas sin cambiar el esquema.
  Unidades y moneda por emisora (`currency`, `units`; precio y PO en `price_currency`).
- El envío refleja el **modelo vigente** a la fecha de corte; puede diferir del PDF publicado, que es una fotografía a
  su fecha (p. ej. tras la actualización Damodaran de diciembre).
- Cambios incompatibles del formato ⇒ `envio_v2` (los v1 se siguen leyendo).

## 5. Archivo de fotos (local) y base de datos (plataforma)

**Local (hoy):** los JSON de `research/envios/` son la fuente de verdad y se versionan en git.
`research/envios/fotos.sqlite` es derivado (no se versiona): `exportar` agrega cada envío nuevo y
`python -m tools.modelo fotos --reconstruir` lo rehace desde los JSON. Las tablas solo admiten INSERT (triggers).
La base de la casa `research/base/arquimedes.db` (dashboard) también importa estos JSON en cada `construir`
(`envios`, `envios_recomendaciones`, `envios_estimados`): son el único historial anual y de PO de la casa; las fotos
propias del dashboard solo guardan cifras trimestrales, que el envío v1 no lleva.

**Plataforma (Fase 3):** Postgres. Volumen pequeño (decenas de equipos × ~90 emisoras × ~20 métricas × años ≈
pocos millones de filas). Principios: solo se agregan filas (append-only), todo con fecha (point-in-time, para
reconstruir "el consenso al 15-mar-2027" sin usar información posterior), llave de emisora por ISIN + serie.

| Tabla | Contenido |
|---|---|
| `grupos` | equipo: id, nombre, persona, operador, alta |
| `agentes` | equipo, rol, sector, harness, proveedor, modelo, versión de instrucciones |
| `corridas` / `envios` | id del envío, equipo, fecha de corte, generado, commit, versión de motor e instrucciones, hash de macro e insumos, JSON original |
| `emisoras` | ISIN, serie, ticker, nombre, sector común, vigencia (para deslistes y escisiones) |
| `mapa_sectores` | sector de cada equipo → sector común |
| `recomendaciones` | envío, emisora, rating y `rating_score` (1/0/−1), PO, fecha objetivo, precio de referencia, Ke, WACC, g, valor justo hoy |
| `estimaciones` | envío, emisora, año fiscal, métrica, valor, moneda, unidades (formato largo) |
| `supuestos_macro` | envío, variable, periodo, valor (formato largo) |
| `vistas_sectoriales` | envío, sector, postura |
| `precios` | emisora, fecha, cierre, cierre ajustado (para calificar el PO y el rendimiento) |
| `reales` | emisora, año fiscal, métrica, valor reportado, fuente (para calificar estimados) |

Vistas: `ultimo_envio` (último envío vigente por equipo a una fecha, excluyendo envíos más viejos que N días),
`consenso` (por emisora: n equipos, % COMPRA/MANTENER/VENTA, mediana y dispersión de PO y estimados, revisiones
recientes) y `precision_equipo` (error de UPA/EBITDA vs real, acierto del PO a 12 meses, rendimiento de las COMPRAS
vs IPC). El SQLite local ya implementa `envios`, `recomendaciones`, `estimaciones`, `ultimo_envio` y
`consenso_actual` con esa forma.

Normalización necesaria antes de agregar: escala de rating, moneda (emisoras que reportan en USD: GMEXICO, CEMEX),
unidades y mapeo de sectores.

## 6. La plantilla y los datos de cada equipo

Este repositorio es la plantilla. Cada equipo que la clona genera sus propios datos:

| Plantilla (se copia igual a cada equipo) | Datos del equipo (propios de cada clon) |
|---|---|
| `tools/` (motor, editor, esquemas, pruebas) | `research/cobertura/`, `research/revisiones/`, `research/envios/` |
| `docs/` (manuales y metodología) | `research/macro/`, `research/estrategia/`, `research/tablero.*` |
| `.claude/agents/`, `CLAUDE.md`, `AGENTS.md` | `research/bitacora.md`, `research/pipeline.md` |
| `templates/` | `research/equipo.yaml`, `research/config.yaml` (umbrales: decidir si son comunes) |
| `marca/` (o una marca por equipo) | `research/universo.yaml` (estado de cobertura; la lista base es común) |

Pasos propuestos:
1. Repo `plantilla` = este repo sin `research/` de datos, con `research/` vacío y archivos semilla; los equipos
   se crean como repos privados desde la plantilla.
2. Los cambios de plantilla (motor, manuales) se publican con versión y cada equipo los incorpora en la siguiente
   fecha de corte, no a mitad de una ventana (para que `version_motor` sea comparable).
3. `universo.yaml` se separa en lista base común (emisoras, serie, ISIN) y estado de cobertura del equipo.
4. Decidir si los umbrales de recomendación (`config.yaml`) son comunes (recomendado: sí, para comparar ratings)
   o parte de la persona del equipo.

## 7. Fases

| Fase | Contenido | Estado |
|---|---|---|
| 0 | Esquema de envío v1, `exportar`, archivo de fotos local, `AGENTS.md`, este documento | Hecha 2026-12-02 |
| 1 | Paquete de insumos común; segundo equipo Claude (otro modelo o persona), ciego, en repo propio, sobre el universo IPC; medición de costo | En curso: primer ensayo el 2026-12-21 (cinco casas, una emisora; instructivo en `docs/consenso_a_ciegas.md`). Falta: repos y entornos separados, universo IPC, costo |
| 2 | Orquestador sin intervención humana (GitHub Actions o VM) y equipos en Gemini, Codex y Grok | Pendiente |
| 3 | Postgres, tablero de consenso y calificación de equipos contra precios y reales | Pendiente |

## 8. Medición de costo (desde la Ola 3)

Claude Code guarda la transcripción de cada sesión en `~/.claude/projects/<proyecto>/<sesión>.jsonl`; cada
respuesta del modelo trae `usage` (`input_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`,
`output_tokens`). Las transcripciones de subagentes se guardan junto a la de la sesión. Al cierre de cada tanda,
el Head suma el uso por agente y emisora, lo valúa con la tabla de precios vigente del proveedor y lo registra
en la bitácora. Las transcripciones viven en el contenedor de la sesión y se pierden al reciclarlo, así que la
medición se hace antes de cerrar la sesión.
