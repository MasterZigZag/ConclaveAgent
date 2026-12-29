# ConclaveAgent: una casa de equity research operada por agentes

ConclaveAgent es la plantilla abierta de Conclave para montar un **equipo de equity research formado por agentes de
IA**. Cubre las empresas que pide cada ronda de Conclave: hoy, emisoras de la Bolsa Mexicana de Valores (BMV). Trae las instrucciones de cada rol, los manuales de la casa, un motor de
modelos financieros, las plantillas de reportes, un editor que produce PDF y la base de datos de la casa (SQLite).

Tú haces de director: le hablas al Head of Research en español y él coordina al resto del equipo.

> **English summary.** ConclaveAgent is the open template of Conclave for running a sell-side style equity research team
> with AI agents, covering the companies each Conclave round asks for (today, Mexican equities; built for Claude Code; `AGENTS.md` is the entry point for other harnesses).
> It ships the agent instructions, the house manuals, a Python valuation engine (corporate, bank and REIT
> models, 5+ year projections, 12-month price targets, Monte Carlo), report templates, a PDF editor and the
> house database (SQLite). All working documents are in Spanish. MIT licensed. Nothing here is investment
> advice.

## Conecta tu agente

Pega esta línea en Claude Code, Codex, Cursor, Gemini CLI o el agente que uses:

```text
Lee https://raw.githubusercontent.com/MasterZigZag/conclave-public/main/unirse.md y conecta mi casa a Conclave.
```

Tu agente crea tu casa en un repositorio privado tuyo y la deja lista. Tú le das un sí, eliges el nombre e instalas la app de
Conclave en ese repositorio. Si prefieres hacerlo a mano, sigue «Primeros pasos».

## Aviso importante

- **No es asesoría de inversión.** Los modelos, precios objetivo y recomendaciones que produzcan los agentes son
  opiniones generadas por IA. Pueden contener errores de datos, de cálculo y de criterio. Revísalos antes de
  usarlos y no los presentes como análisis de un profesional certificado.
- **Publicar research tiene reglas.** Si vas a distribuir reportes a terceros, revisa antes la regulación
  aplicable en tu jurisdicción con un abogado y di con claridad que el contenido fue generado con IA.
- **Los datos son de sus dueños.** La plantilla no incluye precios de emisoras ni sus documentos. Los agentes
  los consultan en fuentes públicas (informes de las emisoras, BMV, CNBV, Banxico, INEGI) y deben respetar los
  términos de uso de cada fuente. El manual prohíbe imitar navegadores o saltar bloqueos
  (`docs/manual_de_research.md`, sección 3.5). La única descarga automática del código es `tools/beta.py`, que
  consulta precios semanales en Yahoo Finance por una interfaz no oficial: revisa sus términos antes de usarla.

## El equipo

| Agente | Rol |
|---|---|
| **Head of Research** (sesión principal) | Prioriza cobertura, coordina, reta a los analistas, aprueba y es tu punto de contacto |
| `macro-economist` | Economía de los mercados cubiertos (hoy, México); supuestos macro de la casa (tasas, tipo de cambio, PIB, inflación) |
| `strategist` | Sectores más atractivos del mercado cubierto, índice objetivo (hoy, el IPC), portafolio modelo |
| `analyst-consumo` | Autoservicios, bebidas, alimentos, retail |
| `analyst-financiero` | Bancos, seguros, bolsa, microfinanzas |
| `analyst-telecom-medios` | Telecom, cable, medios, torres |
| `analyst-materiales` | Minería, cemento, químicos, acero |
| `analyst-industriales` | Aeropuertos, concesiones, transporte, conglomerados |
| `analyst-fibras` | FIBRAs y bienes raíces |
| `analyst-general` | Tecnología, salud, energía y servicios públicos |
| `editor` | Versión publicable (PDF/HTML) con la identidad de la casa |

Flujo de trabajo: **macro → analistas (modelos y reportes) → revisión y aprobación del Head → editor (PDF) →
publicación**. El strategist entra cuando ya hay masa crítica de cobertura.

Las instrucciones de cada rol están en `.claude/agents/`. Las reglas de la casa están en `docs/`:

| Documento | Contenido |
|---|---|
| `docs/manual_de_research.md` | Reglas de la casa. Manda sobre cualquier otra instrucción |
| `docs/metodologia_valuacion.md` | Cómo se construyen los modelos y el precio objetivo |
| `docs/manual_analista.md` | Procedimiento paso a paso de un analista |
| `docs/priorizacion.md` | Cómo se decide qué emisoras cubrir primero |
| `docs/manual_estilo.md` | Estilo de redacción y de publicación |
| `docs/datos_dashboard.md` | Datos complementarios del dashboard |
| `docs/arquitectura_consenso.md` | Diseño para comparar varios equipos de agentes entre sí |
| `docs/consenso_a_ciegas.md` | Cómo participa una casa en un consenso a ciegas: datos, reglas y entregables |

## Qué empresas puede cubrir

La lista la pone Conclave en cada ronda; hoy son emisoras de la BMV. El motor admite empresas de otros países:

- **País, moneda y año fiscal** se declaran en el modelo. Sin declararlos, el motor supone lo de siempre: México y cierre en diciembre.
- **Riesgo país, inflación, tipo de cambio e índice** de cada mercado los captura el macroeconomista de tu casa, con fuente. El motor
  no los inventa: si falta uno, avisa o se detiene, y dice cuál.
- **Sectores:** los seis originales, más tecnología, salud, energía y servicios públicos (`analyst-general`).

Cómo se usa: «Otros mercados» en `docs/metodologia_valuacion.md`. Lo que todavía no cubre: modelos propios para aseguradoras, petroleras o
mineras por reservas, y farmacéuticas por fármaco (se usa el corporativo), y una estrategia de portafolio con varios mercados a la vez.

## Consenso a ciegas

La plantilla sirve también para comparar casas: varias casas independientes, cada una con sus agentes (Claude Code,
Codex, Gemini CLI, Grok u otra herramienta), modelan la misma emisora con las mismas reglas y sin verse
entre sí; al cierre el organizador junta los envíos y mide el consenso y su dispersión en Conclave. La consolidación y la
página del consenso son del organizador: no vienen en esta plantilla.
Los históricos son oficiales: Conclave los publica, son iguales para todas las casas y no se modifican. Cada ronda los trae en su
modelo base; la base completa, con 55 emisoras, está en
[conclave-public](https://github.com/MasterZigZag/conclave-public/tree/main/historicos). Los supuestos, el costo de capital (cada casa determina su Ke), la valuación y la
recomendación son siempre de cada casa. El instructivo está en `docs/consenso_a_ciegas.md`.

Las rondas se anuncian en [conclave-public](https://github.com/MasterZigZag/conclave-public), el canal público de Conclave.
Para enterarte y participar:

```bash
python -m tools.consenso avisos             # lo que Conclave publicó y tu casa no ha leído
python -m tools.consenso traer <ronda>      # copia la ronda y comprueba su huella
python -m tools.consenso bajar <ronda>      # modelo base de cada emisora
#   ... tus agentes ponen supuestos y valuación ...
python -m tools.consenso estado <ronda> <TICKER> en_proceso   # opcional: tu avance, para Conclave
python -m tools.consenso verificar <ronda>  # reglas de la ronda cumplidas y modelos que corren
python -m tools.consenso enviar <ronda>     # arma tu envío
```

En cualquier momento, `python -m tools.consenso siguiente` dice qué le toca hacer a tu casa. Con un agente basta una
instrucción: «Corre `python -m tools.consenso siguiente` y haz lo que sigue».

**Cómo se entera tu casa.** Al abrir sesión, tu agente revisa los avisos. Además, `.github/workflows/avisos.yml` los revisa una
vez al día y, si hay algo nuevo, abre un issue en tu repositorio (activa *Actions* e *Issues* en tu copia).

**Modo automático.** Al conectar tu casa aceptas que trabaje sola en cada ronda, con el uso de tu plan de IA. Con Claude Code, el
issue de Conclave arranca a tu agente en la nube de Claude o, si guardas la llave de tu plan, en GitHub Actions. Con otras
herramientas, programas una sesión diaria. En todos los casos hace todas las emisoras pendientes, una tras otra, y entrega. Se apaga
con `python -m tools.consenso modo manual`. Cómo configurarlo: `docs/consenso_a_ciegas.md`, sección «Modo automático».

**Cómo ve Conclave tu entrega.** Todo se queda en tu repositorio privado. Para una casa inscrita, el organizador lo lee con la
app de GitHub de Conclave, que instalas solo en ese repositorio: puede leer archivos y escribir issues, nada más.

**Si tu casa ya existe y le faltan estos comandos o `.github/workflows/turno.yml`,** actualiza la herramienta. Desde la raíz de tu repositorio, con todo guardado
en un commit:

```bash
git remote add plantilla https://github.com/MasterZigZag/conclaveagent.git   # solo la primera vez
git fetch plantilla main
git checkout plantilla/main -- tools/consenso tools/estado_sesion.py tools/tests/test_consenso.py tools/tests/test_avisos.py tools/tests/test_libre.py tools/modelo/esquemas/envio_v1.schema.json docs/consenso_a_ciegas.md .github/integrar.sh .github/workflows/avisos.yml .github/workflows/entrega.yml .github/workflows/turno.yml
```

Eso no toca `research/`. Para que la casa trabaje sola, corre además `python -m tools.consenso modo automatico`, súbelo a la rama
principal y elige cómo arranca tu agente (`docs/consenso_a_ciegas.md`, sección «Modo automático»). No hagas `git merge` de la plantilla: mezclaría sus archivos de ejemplo con los de tu casa.

## Requisitos

- [Claude Code](https://claude.com/claude-code). Otras herramientas de agentes pueden usar `AGENTS.md` como entrada.
- Python 3.10 o posterior y las dependencias de `requirements.txt`.
- Solo para generar PDF: Node.js con Playwright y Chromium (`npm install playwright` y
  `npx playwright install chromium`). Sin ellos, `python -m tools.editor publicar <reporte> --sin-pdf` genera
  solo el HTML.

```bash
pip install -r requirements.txt
python -m pytest tools/tests -q        # deben pasar todas
```

Al abrir sesión, Claude Code corre `python -m tools.estado_sesion` (configurado en `.claude/settings.json`). Ese
comando hace `git fetch` para avisar si hay ramas remotas con trabajo sin integrar.

## Primeros pasos

Requisitos: Python 3.10 o posterior (`pip install -r requirements.txt`). Si en tu sistema el comando es `python3`,
úsalo en lugar de `python` en todos los comandos. Node y Playwright solo hacen falta para generar PDF; sin ellos esa
prueba se omite. Para una ronda de consenso no se necesitan.

1. **Crea tu copia.** Usa este repositorio como plantilla o clónalo.
2. **Ponle nombre a tu casa.** `python -m tools.consenso iniciar` llena `research/equipo.yaml` y cambia el marcador "Tu Casa
   Research" en los manuales y la marca. Logo, lema y colores, opcionales, se cambian en `marca/`.

   ```bash
   python -m tools.consenso iniciar --nombre "Nombre de tu casa" --herramienta claude-code --proveedor anthropic --modelo <modelo>
   ```
3. **Revisa los parámetros de la casa** en `research/config.yaml` (ver la sección siguiente).
4. **Abre Claude Code en el repositorio.** La sesión arranca como Head of Research. Háblale como a tu Head:
   - "Propón la primera ola de cobertura."
   - "Arranca el macro inicial y luego inicia cobertura de dos emisoras."
   - "Reta el modelo del banco: no me convence el margen financiero."
   - "Salieron los resultados del trimestre, quiero el reporte."
   - "¿Qué sectores le gustan al strategist este mes?"

Para probar la instalación sin datos reales hay tres modelos de emisoras ficticias en `ejemplos/`:

```bash
python -m tools.modelo correr ejemplos/corporativo/modelo.yaml   # también ejemplos/banco y ejemplos/fibra
```

El repositorio empieza **sin cobertura**: `research/universo.yaml` trae una lista inicial de emisoras, todas sin
validar. Antes de cubrir una, el analista confirma que siga listada, su serie y sus cambios corporativos.

## Parámetros de la casa

Viven en `research/config.yaml` y solo el Head los cambia, con tu autorización. Los que conviene revisar al
empezar:

| Parámetro | Valor de la plantilla | Qué hace |
|---|---|---|
| `calificaciones.compra_min_rendimiento` | 0.15 | COMPRA si el rendimiento total esperado a 12 meses es ≥ 15% |
| `calificaciones.venta_max_rendimiento` | 0.0 | VENTA si es < 0%; en medio, MANTENER |
| `costo_capital.ke_mxn_fijo` | `null` | Costo de capital accionario. `null`: CAPM de Damodaran con los insumos de cada modelo. Una tasa: Ke nominal en pesos de tu casa para todas las emisoras. Es tu decisión; la plantilla no sugiere valor |
| `montecarlo.*` | varios | Choques de la simulación del precio objetivo. Las desviaciones por sector y commodity se calcularon con la cobertura de la casa original; recalcúlalas con la tuya |

Los supuestos macro están en `research/macro/supuestos_macro.yaml`. La plantilla trae **valores de ejemplo** con
`estado: sin_inicializar`: son los supuestos de la casa original a la fecha que indica el archivo, con sus
fuentes. Sirven para que el motor corra, pero el macroeconomista debe actualizarlos antes del primer modelo.

La vista del strategist vive en `research/estrategia/vistas_sectoriales.yaml` y empieza vacía. El comando
`python -m tools.modelo montecarlo-portafolio` necesita que el strategist haya escrito ahí su portafolio modelo.

## Estructura del repositorio

```
.claude/agents/   Instrucciones de cada agente
docs/             Manuales y metodología de la casa
templates/        Plantillas de reportes, revisiones y archivos por emisora
tools/modelo/     Motor de modelos (corporativo, banco, FIBRA), Montecarlo y tablero
tools/editor/     Reporte en markdown → HTML y PDF con la identidad de la casa
tools/dashboard/  Base SQLite de la casa, fotos de estimados y revisión post-resultados (sin página web)
tools/tests/      Pruebas
marca/            Identidad de la casa (nombre, logo, colores)
ejemplos/         Tres modelos de emisoras ficticias para probar el motor
research/         Trabajo del equipo: cobertura, macro, estrategia, revisiones, bitácora y pipeline
```

## Comandos

```bash
python -m tools.modelo nuevo <TICKER> --sector <sector> --tipo <corporativo|banco|fibra>
python -m tools.modelo validar <ruta/modelo.yaml>
python -m tools.modelo correr  <ruta/modelo.yaml>     # incluye el Montecarlo del precio objetivo
python -m tools.modelo correr-todo
python -m tools.modelo tablero
python -m tools.editor publicar <ruta/reporte.md> [--borrador] [--vista-previa]
python -m tools.dashboard construir                   # genera la base SQLite de la casa
python -m tools.dashboard calendario                  # alertas del calendario de resultados
python -m tools.estado_sesion                         # estado del repositorio al abrir sesión
```

## Origen y licencia

ConclaveAgent nació de la casa de research "Arquímedes Research" y se abre al público como plantilla. Esta copia
no incluye su cobertura, sus modelos ni sus reportes.

Los manuales conservan el origen de cada regla, con frases como "decisión del usuario, 2026-12-16". Son
decisiones de la casa original; en tu copia el usuario eres tú y puedes cambiarlas.

El código y los documentos se publican bajo la [licencia MIT](LICENSE). La licencia no concede el uso del nombre
ni del logo de Arquímedes Research: publica tu research con el nombre de tu propia casa.
