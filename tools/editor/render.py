"""Convierte un reporte aprobado (Markdown con encabezado YAML) en HTML/PDF con la identidad de la casa.

Validaciones duras (no se publica si fallan):
- `estado: aprobado` y `revisado_por` (salvo modo borrador, que imprime marca de agua BORRADOR).
- Recomendación, precio objetivo y precio del encabezado = `output/resumen.json` del motor.
- Sin `[DATO PENDIENTE` en el cuerpo (salvo --permitir-pendientes, decisión del Head).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from tools.modelo.formato import fmt_pct
from dataclasses import dataclass, field
from pathlib import Path

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import graficas

REPO_ROOT = Path(__file__).resolve().parents[2]
MARCA_PATH = REPO_ROOT / "marca" / "marca.yaml"
AVISO_PATH = REPO_ROOT / "templates" / "_aviso_legal.md"
TPL_DIR = Path(__file__).parent / "plantilla"

TIPOS = {"inicio_cobertura": "Inicio de cobertura", "reporte_trimestral": "Reporte trimestral",
         "cambio_valuacion": "Cambio de valuación", "macro_mensual": "Macroeconomía", "nota_evento": "Nota de evento",
         "estrategia_mensual": "Estrategia", "nota_estrategia": "Nota de estrategia"}
# métrica principal (barras) y ratio (línea) por tipo de modelo: (hoja, etiqueta, formato)
METRICAS = {"corporativo": (("Resultados", "Ingresos", "num"), ("Resultados", "Margen EBITDA", "pct")),
            "banco": (("Resultados", "Utilidad neta controladora", "num"), ("Ratios", "ROE", "pct")),
            "fibra": (("Resultados", "AFFO por CBFI", "ps"), ("Resultados", "Margen NOI", "pct"))}


class EditorError(Exception):
    pass


@dataclass
class Documento:
    path: Path
    meta: dict
    cuerpo: str
    resumen: dict | None
    problemas: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def leer(path: Path) -> Documento:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if not m:
        raise EditorError(f"{path}: falta el encabezado YAML (--- ... ---)")
    meta = yaml.safe_load(m.group(1)) or {}
    resumen = None
    if meta.get("ticker"):
        rj = path.parent.parent / "output" / "resumen.json"
        if not rj.exists():
            raise EditorError(f"No existe {rj.relative_to(REPO_ROOT)}: corre el modelo antes de editar")
        resumen = json.loads(rj.read_text(encoding="utf-8"))
    return Documento(path, meta, m.group(2), resumen)


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = re.sub(r"[^0-9.\-]", "", v.replace(",", ""))
        try:
            return float(s)
        except ValueError:
            return None
    return None


def validar(doc: Documento, borrador: bool, permitir_pendientes: bool) -> None:
    m, r = doc.meta, doc.resumen
    if not borrador:
        if m.get("estado") != "aprobado":
            doc.problemas.append(f"estado es '{m.get('estado')}', no 'aprobado' (usa --borrador para una vista previa)")
        if not m.get("revisado_por"):
            doc.problemas.append("falta revisado_por (aprobación del Head)")
    if r:
        if str(m.get("recomendacion", "")).upper() != r["rating"]:
            doc.problemas.append(f"recomendación del reporte ({m.get('recomendacion')}) ≠ modelo ({r['rating']})")
        po = _num(m.get("precio_objetivo"))
        if po is None or abs(po - r["target_price"]) > 0.011:
            doc.problemas.append(f"precio objetivo del reporte ({m.get('precio_objetivo')}) ≠ modelo ({r['target_price']:.2f})")
        px = _num(m.get("precio"))
        if px is None or abs(px - r["price"]) > 0.011:
            doc.problemas.append(f"precio del reporte ({m.get('precio')}) ≠ modelo ({r['price']:.2f})")
        if str(m.get("ticker", "")).upper() != str(r["ticker"]).upper():
            doc.problemas.append(f"ticker del reporte ({m.get('ticker')}) ≠ modelo ({r['ticker']})")
    pend = doc.cuerpo.count("[DATO PENDIENTE")
    if pend:
        (doc.avisos if (permitir_pendientes or borrador) else doc.problemas).append(
            f"el cuerpo tiene {pend} marca(s) [DATO PENDIENTE]")
    if re.search(r"\{\{[^}]*\}\}", re.sub(r"\{\{\s*(AVISO_LEGAL[^}]*|grafica:\w+|tabla:\w+)\s*\}\}", "", doc.cuerpo)):
        doc.avisos.append("hay marcadores {{...}} no reconocidos en el cuerpo")


def _graficas(doc: Documento, marca: dict) -> dict[str, str]:
    r = doc.resumen
    if not r:
        return {}
    col = marca["colores"]
    unidad = doc.meta.get("unidad") or ("acción" if r.get("country") or r.get("model_type") != "fibra" else "CBFI")
    distrib = unidad not in ("acción", "CPO")  # CPO es acción: paga dividendo, no distribución
    aj = _ajuste_po(doc.meta, r)
    precio_ref = aj["precio"] if aj else r["price"]
    etq = f"Precio {aj['etiqueta']}" if aj else "Precio actual"
    out = {"valuacion": graficas.valuacion_metodos(r["target_by_method"], r["weights"], precio_ref, r["target_price"],
                                                   r["price_currency"], col["serie_unica"], unidad, distrib, etq,
                                                   doc.meta.get("etiquetas_metodos"))}
    s = r.get("series")
    if s:
        (h1, l1, k1), (h2, l2, k2) = METRICAS.get(r.get("model_type"), METRICAS["corporativo"])
        if r.get("country"):
            l1 = l1.replace("CBFI", "título")
        v1 = s["sheets"].get(h1, {}).get(l1)
        v2 = s["sheets"].get(h2, {}).get(l2)
        unidad_est = r["currency"] if k1 == "ps" else f"{r['currency']} {r['units']}"
        if v1:
            out["estimados"] = graficas.barras_estimados(f"{l1} ({unidad_est})", s["years"], v1, s["n_hist"], col, k1)
        if v2:
            if l2 == "Margen EBITDA" and _es_si(doc.meta.get("ebitda_ajustado")):
                l2 = "Margen EBITDA ajustado"   # el modelo usa EBITDA ajustado (encabezado `ebitda_ajustado: true`)
            out["ratio"] = graficas.linea_ratio(l2, s["years"], v2, s["n_hist"], col["serie_unica"], k2)
    if r.get("sensitivity"):
        out["sensibilidad"] = graficas.tabla_sensibilidad(r["sensitivity"], r["price"], col, r["price_currency"], unidad)
    return out


def _es_si(v) -> bool:
    """Bandera booleana del encabezado (acepta true/sí/si/yes/1)."""
    return v is True or str(v).strip().lower() in ("true", "sí", "si", "yes", "1")


def _ajuste_po(meta: dict, r: dict | None) -> dict | None:
    """Base distinta entre precio y PO (p. ej. escisión: PO ex-derecho vs precio cum-derecho).

    Encabezado opcional del reporte:
        ajuste_po: {etiqueta: ex-INCA, precio: 41.01, nota: "..."}
    El recuadro rotula el PO con la etiqueta y calcula el potencial contra el precio en la misma base.
    """
    aj = meta.get("ajuste_po")
    if not aj or not r:
        return None
    precio = float(aj["precio"])
    return {"etiqueta": str(aj["etiqueta"]), "precio": precio, "nota": aj.get("nota"),
            "potencial": r["target_price"] / precio - 1}


def _usd(meta: dict, r: dict | None) -> dict | None:
    """Emisora que cotiza en dólares con el modelo en pesos (p. ej. TBBB en NYSE).

    Encabezado opcional del reporte: `precio_usd` y `precio_objetivo_usd`. Si ambos existen, el recuadro muestra
    precio, PO, potencial y RTE en USD, con el precio y el PO del modelo (MXN) como referencia.
    """
    if not r:
        return None
    px, po = _num(meta.get("precio_usd")), _num(meta.get("precio_objetivo_usd"))
    if px is None or po is None or px <= 0:
        return None
    potencial = po / px - 1
    return {"precio": px, "po": po, "potencial": potencial, "rte": potencial + (r.get("dividend_yield_ntm") or 0.0)}


def _aviso() -> str:
    t = AVISO_PATH.read_text(encoding="utf-8") if AVISO_PATH.exists() else ""
    return re.sub(r"^\s*---\s*\n", "", t).strip()


def _insertar(cuerpo: str, figs: dict[str, str]) -> str:
    def fig(key: str, cls: str = "fig") -> str:
        return f'\n\n<div class="{cls}">{figs[key]}</div>\n\n' if figs.get(key) else ""
    rep = {"grafica:valuacion": fig("valuacion"), "grafica:estimados": fig("estimados") + fig("ratio"),
           "tabla:sensibilidad": fig("sensibilidad", "fig sens-wrap")}
    faltantes = []
    for k, v in rep.items():
        pat = r"\{\{\s*" + re.escape(k) + r"\s*\}\}"
        if re.search(pat, cuerpo):
            cuerpo = re.sub(pat, lambda _m, v=v: v, cuerpo)
        elif v:
            faltantes.append(v)
    if faltantes:
        bloque = "\n\n## El modelo en gráficas\n" + "".join(faltantes)
        mm = re.search(r"^##\s+.*Riesgos.*$", cuerpo, re.M | re.I)
        cuerpo = cuerpo[:mm.start()] + bloque + "\n\n" + cuerpo[mm.start():] if mm else cuerpo + bloque
    aviso = _aviso()
    if re.search(r"\{\{\s*AVISO_LEGAL[^}]*\}\}", cuerpo):
        cuerpo = re.sub(r"\{\{\s*AVISO_LEGAL[^}]*\}\}", "", cuerpo)
    return cuerpo, aviso


_PALABRAS = re.compile(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]{4,}")


def _es_texto(contenido: str) -> bool:
    plano = re.sub(r"<[^>]+>", "", contenido)
    return bool(_PALABRAS.findall(plano))


def _alinear_texto(html_txt: str) -> str:
    """Columnas cuya mayoría de celdas es texto se alinean a la izquierda (encabezado incluido); las numéricas, a la derecha."""
    def tabla(mt):
        t = mt.group(0)
        filas = re.findall(r"<tr>(.*?)</tr>", t, flags=re.S)
        celdas = [re.findall(r"<td[^>]*>(.*?)</td>", f, flags=re.S) for f in filas]
        celdas = [c for c in celdas if c]
        if not celdas:
            return t
        ncol = max(len(c) for c in celdas)
        texto = set()
        for j in range(1, ncol):
            col = [c[j] for c in celdas if len(c) > j and re.sub(r"<[^>]+>|\s", "", c[j])]
            if col and sum(_es_texto(x) for x in col) * 2 > len(col):
                texto.add(j)
        if not texto:
            return t
        def fila(mf):
            j = -1
            def cel(mc):
                nonlocal j
                j += 1
                tag, attrs, cont = mc.group(1), mc.group(2), mc.group(3)
                if j in texto and "class=" not in attrs:
                    return f'<{tag}{attrs} class="txt">{cont}</{tag}>'
                return mc.group(0)
            return "<tr>" + re.sub(r"<(td|th)([^>]*)>(.*?)</\1>", cel, mf.group(1), flags=re.S) + "</tr>"
        return re.sub(r"<tr>(.*?)</tr>", fila, t, flags=re.S)
    return re.sub(r"<table>.*?</table>", tabla, html_txt, flags=re.S)


def construir_html(doc: Documento, borrador: bool) -> str:
    marca = yaml.safe_load(MARCA_PATH.read_text(encoding="utf-8"))
    figs = _graficas(doc, marca)
    cuerpo, aviso = _insertar(doc.cuerpo, figs)
    # el primer H1 es el título del reporte
    titulo = doc.meta.get("titulo")
    m1 = re.search(r"^#\s+(.+)$", cuerpo, re.M)
    if m1:
        titulo = titulo or m1.group(1).strip()
        cuerpo = cuerpo[:m1.start()] + cuerpo[m1.end():]
    md = markdown.Markdown(extensions=["tables", "sane_lists", "fenced_code", "attr_list", "md_in_html"])
    cuerpo_html = _alinear_texto(md.convert(cuerpo))
    logo_path = REPO_ROOT / marca.get("logo", "")
    logo = logo_path.read_text(encoding="utf-8") if logo_path.suffix == ".svg" and logo_path.exists() else ""
    env = Environment(loader=FileSystemLoader(TPL_DIR), autoescape=select_autoescape(["html"]))
    env.filters["pct"] = lambda v: fmt_pct(v, "−")
    env.filters["ps"] = lambda v: "-" if v is None else f"{v:,.2f}"
    env.filters["x"] = lambda v: "-" if v is None else f"{v:.1f}x"
    env.filters["mm"] = lambda v: "-" if v is None else f"{v:,.0f}"
    css = (TPL_DIR / "estilo.css").read_text(encoding="utf-8")
    return env.get_template("reporte.html.j2").render(
        marca=marca, css=css, logo=logo, meta=doc.meta, r=doc.resumen, titulo=titulo or doc.path.stem,
        tipo=TIPOS.get(doc.meta.get("tipo"), str(doc.meta.get("tipo", "")).replace("_", " ").capitalize()),
        cuerpo=cuerpo_html, aviso=markdown.markdown(aviso), borrador=borrador,
        distribucion=(doc.meta.get("unidad") or ("CBFI" if (doc.resumen or {}).get("model_type") == "fibra" and not (doc.resumen or {}).get("country") else "acción")) not in ("acción", "CPO"),
        fecha=_fecha_larga(doc.meta.get("fecha")), firma=_firma(doc.meta, marca), ajuste=_ajuste_po(doc.meta, doc.resumen),
        usd=_usd(doc.meta, doc.resumen))


SECTORES_FIRMA = {"consumo": "Consumo", "financiero": "Financiero", "telecom-medios": "Telecom y Medios",
                  "materiales": "Materiales", "industriales": "Industriales e Infraestructura",
                  "fibras": "FIBRAs y Bienes Raíces", "general": "Sectorial", "macro-economist": "Economía", "strategist": "Estrategia"}


def _firma(meta: dict, marca: dict) -> str:
    """Firma de cara al público: nunca imprime identificadores internos de agentes."""
    casa = (marca.get("casa") or {}).get("nombre") or "Casa de Research"
    a = str(meta.get("analista") or "").removeprefix("analyst-")
    area = SECTORES_FIRMA.get(a)
    return f"Análisis {area} | {casa}" if area else casa


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _fecha_larga(v) -> str:
    if isinstance(v, str):
        try:
            v = dt.date.fromisoformat(v)
        except ValueError:
            return v
    if isinstance(v, dt.date):
        return f"{v.day} de {MESES[v.month - 1]} de {v.year}"
    return ""


def a_pdf(html_path: Path, pdf_path: Path, marca: dict, pie: str, png_path: Path | None = None) -> None:
    cmd = ["node", str(Path(__file__).parent / "pdf.mjs"), str(html_path), str(pdf_path),
           marca.get("pagina", {}).get("tamano", "Letter"), pie]
    if png_path:
        cmd.append(str(png_path))
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise EditorError(f"Falló la generación del PDF: {res.stderr.strip() or res.stdout.strip()}")


def publicar(path: Path, borrador: bool = False, permitir_pendientes: bool = False, pdf: bool = True,
             vista_previa: bool = False) -> dict:
    doc = leer(path)
    validar(doc, borrador, permitir_pendientes)
    if doc.problemas:
        raise EditorError("No se puede publicar:\n  - " + "\n  - ".join(doc.problemas))
    out_dir = path.parent.parent / "publicados" if doc.resumen else path.parent / "publicados"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = path.stem + ("_BORRADOR" if borrador else "")
    html_path = out_dir / f"{stem}.html"
    html_path.write_text(construir_html(doc, borrador), encoding="utf-8")
    result = {"html": html_path, "avisos": doc.avisos}
    if pdf:
        marca = yaml.safe_load(MARCA_PATH.read_text(encoding="utf-8"))
        pie = f"{marca['casa']['nombre']} · {doc.meta.get('clave_bmv') or doc.meta.get('ticker') or TIPOS.get(doc.meta.get('tipo'), '')} · {doc.meta.get('fecha', '')}"
        pdf_path = out_dir / f"{stem}.pdf"
        png = out_dir / f"{stem}_p1.png" if vista_previa else None
        a_pdf(html_path, pdf_path, marca, pie, png)
        result["pdf"] = pdf_path
        if png:
            result["png"] = png
    return result
