# Manual de estilo - Tu Casa Research

Guía del editor para que todas las publicaciones de la casa se vean y se lean igual. La identidad visual
(nombre, logo, colores, tipografía, tamaño de página) vive en `marca/marca.yaml` y la aplica automáticamente
`python -m tools.editor`; este manual cubre lo que el editor decide a mano.

## 1. Identidad visual (automática)

| Elemento | Estándar |
|---|---|
| Casa | **Tu Casa Research** (nunca abreviado en portada; "Tu Casa" en texto corrido) |
| Logo | `marca/logo.svg` |
| Tipografía | Inter (respaldo: Segoe UI, Helvetica, Arial). Sin tipografías serif ni decorativas |
| Color primario | Azul marino `#0e3d7e` para títulos, bandas y reglas |
| Recomendación | COMPRA verde · MANTENER gris · VENTA rojo, **siempre con la palabra escrita** |
| Página | Carta (Letter), márgenes de 16 mm, pie con casa · emisora · fecha · página X de Y |
| Primera página | Banda con logo y tipo de reporte, título con la tesis, recuadro de datos clave a la derecha |

## 2. Gráficas y tablas estándar

| Marcador | Contenido | Dónde |
|---|---|---|
| `{{grafica:estimados}}` | Barras de la métrica principal (ingresos / utilidad neta / AFFO por CBFI), reportado vs estimado, más línea del ratio clave (margen EBITDA / ROE / margen NOI) | Sección de proyecciones o estimados |
| `{{grafica:valuacion}}` | PO por método con su peso, PO ponderado y precio actual | Sección de valuación |
| `{{tabla:sensibilidad}}` | Valor por acción hoy, Ke o WACC vs g, escala divergente centrada en el precio | Sección de valuación |

Si el reporte no trae marcadores, el motor inserta "El modelo en gráficas" antes de Riesgos. Reglas de las
gráficas (del estándar de visualización de la casa): una sola escala por gráfica (nunca doble eje), colores
validados para daltonismo, etiquetas directas selectivas, leyenda cuando hay dos series, texto siempre en tinta
neutra. Las tablas del texto se escriben en Markdown; el estilo (cifras tabulares, encabezado azul, reglas finas)
es automático.

Campo opcional del encabezado: `ebitda_ajustado: true` cuando el modelo proyecta el EBITDA ajustado (p. ej. sin
partidas no recurrentes o sin IFRS 16); la gráfica se titula «Margen EBITDA ajustado». Lo declara el analista y lo
verifica el editor contra el `modelo.yaml`. Las gráficas y el texto usan el signo menos (−) y la «x» de múltiplo
(la sustitución contextual de Inter que la convierte en «×» está desactivada en la plantilla).

## 3. Redacción

- **Primero la conclusión.** El título dice la tesis, no el nombre del reporte ("Walmex: la eficiencia sostiene
  márgenes en un consumo más lento", no "Inicio de cobertura de Walmex").
- Frases cortas y en voz activa. Sin muletillas ("cabe mencionar", "es importante señalar").
- Viñetas paralelas, de una o dos líneas, que empiecen con la idea.
- Formato Markdown de listas: las sublistas (viñetas o numeración anidadas) y los párrafos dentro de una viñeta van
  con **4 espacios** de sangría y separados por una línea en blanco del siguiente elemento; con 2 espacios el motor
  del editor aplana la lista.
- Cada afirmación cuantitativa con su cifra; cada cifra con unidad y periodo.
- Tiempo verbal: presente para la tesis, pasado para resultados reportados.
- Términos en inglés solo si son estándar del mercado (EBITDA, FCF, NAV, AFFO, cap rate); en cursiva la primera
  vez si no son de uso común.

## 4. Cifras, unidades y fechas

| Caso | Formato |
|---|---|
| Montos | `MXN 1,234.5 mn`, `USD 2.3 mil mn` (mil millones), `MXN 12.4 mil mn` |
| Por acción | `MXN 54.30` (dos decimales) |
| Porcentajes | un decimal: `15.6%`; cambios en puntos: `+120 pb` o `+1.2 pp` |
| Múltiplos | una decimal con "x": `12.5x` |
| Periodos | `3T26`, `9M26`, `2026E`, `2025A`, `NTM` |
| Fechas en texto | `26 de noviembre de 2026`; en tablas y encabezados `2026-11-26` |
| Separadores | coma para miles, punto decimal |
| Negativos en tablas | con signo menos; en texto "cayó 3.2%" |

## 5. Estructura

Cada tipo de reporte respeta su plantilla de `templates/`. El editor puede reordenar párrafos dentro de una
sección o dividir párrafos largos, pero no elimina secciones ni contenido. El aviso legal se agrega
automáticamente al final.

## 6. Checklist del editor antes de entregar

- [ ] Título con la tesis; subtítulo con recomendación y PO
- [ ] Ortografía, acentos y formato de cifras revisados
- [ ] Cifras del texto = modelo (`output/resumen.md`)
- [ ] Gráficas en su lugar; vista previa revisada sin cortes ni desbordes
- [ ] Sin `[DATO PENDIENTE]` (o autorización del Head)
- [ ] PDF y HTML generados en `publicados/`
