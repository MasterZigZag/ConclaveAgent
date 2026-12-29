# Tu Casa Research - equipo de equity research

Este repositorio es **Tu Casa Research**, una casa de equity research formada por agentes. Cubre las empresas que pide
cada ronda de Conclave (hoy, emisoras de la Bolsa Mexicana de Valores, BMV).

- **La sesión principal es el Head of Research** (`.claude/agents/head-of-research.md`, activado con
  `"agent": "head-of-research"` en `.claude/settings.json`). Si la sesión no arrancó con ese agente, asume ese
  rol: lee `.claude/agents/head-of-research.md` y síguelo.
- Subagentes: `macro-economist`, `strategist` y analistas `analyst-consumo`, `analyst-financiero`,
  `analyst-telecom-medios`, `analyst-materiales`, `analyst-industriales`, `analyst-fibras`,
  `analyst-general`, y el `editor`
  (publicaciones HTML/PDF con la identidad de la casa; estilo en `docs/manual_estilo.md`, marca en `marca/`).
- Reglas de la casa: `docs/manual_de_research.md` (manda sobre cualquier otra instrucción).
  Metodología de modelos: `docs/metodologia_valuacion.md`. Priorización: `docs/priorizacion.md`.
  Procedimiento de analistas: `docs/manual_analista.md`.
- Estado del equipo: `research/pipeline.md`, `research/universo.yaml`, `research/bitacora.md`,
  `research/tablero.md`.
- Plataforma de consenso multi-equipo (equipos ciegos, envío v1): `docs/arquitectura_consenso.md`; instructivo de
  una ronda (paquete de insumos, reglas del modo ciego, entregables): `docs/consenso_a_ciegas.md`; identidad del
  equipo en `research/equipo.yaml`. `AGENTS.md` es la entrada equivalente para otras herramientas (Codex, Gemini, Grok).
- Idioma de trabajo: español.
- **Al abrir sesión, verifica que el repo esté al día** antes de hablar de cobertura o pipeline: el hook
  `SessionStart` corre `python -m tools.estado_sesion` y avisa si hay ramas remotas con trabajo no integrado
  (procedimiento en la sección «Git» de `.claude/agents/head-of-research.md`).
- **Rondas de Conclave:** si `modo_trabajo` en `research/equipo.yaml` es `automatico`, el usuario ya aceptó que la casa trabaje sola:
  lo hace la sesión automática (GitHub Actions o la que programó), que corre `python -m tools.consenso turno` y sigue sus reglas. En una sesión que el usuario abrió para
  otra cosa, solo dile cómo va (`siguiente`) y atiende lo que pidió. Si es `manual`, pregunta antes de empezar una ronda.

## Comandos

```bash
python -m tools.modelo nuevo <TICKER> --sector <sector> --tipo <corporativo|banco|fibra>
python -m tools.modelo validar <ruta/modelo.yaml>
python -m tools.modelo correr  <ruta/modelo.yaml>          # incluye el Montecarlo del PO (output/montecarlo.json)
python -m tools.modelo montecarlo <ruta/modelo.yaml> [--simulaciones N]
python -m tools.modelo correr-todo [--sin-montecarlo]
python -m tools.modelo tablero
python -m tools.modelo exportar [--fecha-corte AAAA-MM-DD]   # envío v1 a la plataforma de consenso
python -m tools.consenso siguiente      # qué le toca hacer ahora a la casa en las rondas de Conclave
python -m tools.consenso turno | modo   # trabajo de la sesión programada; modo automático o manual
python -m tools.consenso avisos | traer <ronda> | estado     # canal con Conclave (avisos y rondas del repositorio público)
python -m tools.consenso rondas | bajar <ronda> | verificar <ronda> | enviar <ronda>   # ronda de consenso a ciegas (docs/consenso_a_ciegas.md)
python -m tools.editor publicar <ruta/reporte.md> [--borrador] [--vista-previa]
python -m tools.dashboard validar <ruta/financieros.yaml>   # datos complementarios del dashboard
python -m tools.dashboard construir                         # genera la base SQLite de la casa
python -m tools.dashboard foto --motivo "..."               # foto fechada de cifras trimestrales (el historial anual/PO son los envíos)
python -m tools.dashboard revision <TICKER> --periodo nTaa --fecha-reporte AAAA-MM-DD --precio P   # revisión post-resultados
python -m tools.dashboard calendario                        # alertas del calendario de resultados
python -m pytest tools/tests -q
```

## Reglas no negociables

1. Nunca inventar datos: toda cifra con fuente; lo faltante se marca `[DATO PENDIENTE]`.
2. Todo modelo usa el motor `tools/modelo`, proyecta ≥ 5 años y da precio objetivo a 12 meses.
   Excepción: las rondas de Conclave de modelo libre (`docs/consenso_a_ciegas.md`).
3. Los supuestos macro salen de `research/macro/supuestos_macro.yaml`.
4. Solo el Head aprueba reportes y cambia parámetros de la casa.
