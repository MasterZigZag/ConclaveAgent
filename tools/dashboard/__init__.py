"""Dashboard web de la casa.

Junta, por emisora cubierta, las cifras anuales del motor (`output/resumen.json`) con los datos
complementarios capturados por los analistas (`financieros.yaml`: utilidad bruta, ingresos por intereses,
trimestres) y genera una página estática autocontenida en `web/index.html` (+ `web/datos.json`).

    python -m tools.dashboard validar research/cobertura/<sector>/<TICKER>/financieros.yaml
    python -m tools.dashboard construir
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re
import math
import shutil
from html import escape
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COVERAGE = REPO_ROOT / "research" / "cobertura"
UNIVERSO = REPO_ROOT / "research" / "universo.yaml"
WEB_DIR = REPO_ROOT / "web"
PLANTILLA = Path(__file__).parent / "plantilla" / "index.html"
LOGO = REPO_ROOT / "marca" / "logo.svg"
MARCA = REPO_ROOT / "marca" / "marca.yaml"


def casa() -> dict:
    """Nombre de la casa según marca/marca.yaml: {"nombre", "nombre_corto"}. Es el único lugar donde se define."""
    try:
        c = (yaml.safe_load(MARCA.read_text(encoding="utf-8")) or {}).get("casa") or {}
    except OSError:
        c = {}
    nombre = c.get("nombre") or "Casa de Research"
    return {"nombre": nombre, "nombre_corto": c.get("nombre_corto") or nombre}

TOLERANCIA = 0.005  # 0.5% para el cuadre trimestres vs anual del modelo

# Métricas por tipo de modelo: clave -> (etiqueta, fila del motor en la hoja Resultados o None)
METRICAS: dict[str, list[tuple[str, str, str | None]]] = {
    "corporativo": [
        ("ingresos", "Ingresos", "Ingresos"),
        ("utilidad_bruta", "Utilidad bruta", None),
        ("ebit", "EBIT", "EBIT"),
        ("ebitda", "EBITDA", "EBITDA"),
        ("utilidad_neta", "Utilidad neta", "Utilidad neta controladora"),
    ],
    "banco": [
        ("ingresos_por_intereses", "Ingresos por intereses", None),
        ("margen_financiero", "Margen financiero (utilidad neta de intereses)", "Margen financiero"),
        ("estimaciones_preventivas", "Estimaciones preventivas (costo de riesgo)", "Estimaciones preventivas"),
        ("margen_financiero_ajustado", "Margen financiero ajustado por riesgos", None),
        ("utilidad_neta", "Utilidad neta", "Utilidad neta controladora"),
    ],
    "fibra": [
        ("ingresos", "Ingresos totales", "Ingresos totales"),
        ("noi", "NOI", "NOI"),
        ("ebitda", "EBITDA", "EBITDA"),
        ("ffo", "FFO atribuible", "FFO atribuible"),
        ("affo", "AFFO", "AFFO"),
    ],
}
# Ratios de rentabilidad (solo anuales, del motor): clave -> (etiqueta, hoja, fila). Se grafican en % y no se capturan
# en financieros.yaml. ROA de no financieras: sobre activos netos (el modelo no lleva el activo total bruto).
RATIOS: dict[str, list[tuple[str, str, str, str]]] = {
    "corporativo": [("roic", "ROIC", "Ratios", "ROIC (NOPAT / capital invertido)"), ("roe", "ROE", "Ratios", "ROE"),
                    ("roa", "ROA (activos netos)", "Ratios", "ROA (utilidad neta / activos netos)")],
    "banco": [("roe", "ROE", "Ratios", "ROE"), ("roa", "ROA", "Ratios", "ROA")],
    "fibra": [("affo_nav", "AFFO / NAV", "Ratios", "AFFO / NAV contable")],
}
# Métricas derivadas: clave -> (minuendo, sustraendo)
DERIVADAS = {"margen_financiero_ajustado": ("margen_financiero", "estimaciones_preventivas")}
# Base para márgenes (% de ...)
BASE_MARGEN = {"corporativo": "ingresos", "fibra": "ingresos", "banco": None}  # en bancos no hay margen: la línea de intereses incluye derivados en bruto
FORMULA_DERIVADA = {"margen_financiero_ajustado": "Calculado: margen financiero − estimaciones preventivas"}

# Perfiles de presentación: emisoras que el motor modela con un tipo, pero cuyas líneas significan otra cosa.
# Una aseguradora modelada como banco (subsector "seguros" en universo.yaml) usa las mismas claves y filas del motor
# con etiquetas propias, y su línea derivada es la utilidad técnica (primas devengadas − costo técnico), no
# "margen financiero − estimaciones", que en una aseguradora no tiene significado económico.
PERFILES: dict[str, dict] = {
    "aseguradora": {
        "tipo": "banco",
        "etiquetas": {
            "ingresos_por_intereses": "Primas devengadas (de retención)",
            "estimaciones_preventivas": "Costo técnico (adquisición + siniestralidad)",
            "margen_financiero_ajustado": "Utilidad técnica",
            "margen_financiero": "Producto de inversiones",
            "utilidad_neta": "Utilidad neta",
        },
        "orden": ["ingresos_por_intereses", "estimaciones_preventivas", "margen_financiero_ajustado",
                  "margen_financiero", "utilidad_neta"],
        "derivadas": {"margen_financiero_ajustado": ("ingresos_por_intereses", "estimaciones_preventivas")},
        "formulas": {"margen_financiero_ajustado": "Calculado: primas devengadas − costo técnico"},
        "base_margen": "ingresos_por_intereses",
    },
}
PERFIL_POR_SUBSECTOR = {("banco", "seguros"): "aseguradora"}


def perfil_de(tipo: str, subsector: str | None) -> str | None:
    return PERFIL_POR_SUBSECTOR.get((tipo, (subsector or "").strip().lower()))


def metricas_de(tipo: str, perfil: str | None = None) -> list[tuple[str, str, str | None, str | None]]:
    """[(clave, etiqueta, fila del motor, fórmula si es derivada)] para el tipo de modelo y el perfil."""
    base = {c: (c, et, fila) for c, et, fila in METRICAS[tipo]}
    if not perfil:
        return [(c, et, fila, FORMULA_DERIVADA.get(c)) for c, et, fila in METRICAS[tipo]]
    pf = PERFILES[perfil]
    return [(c, pf["etiquetas"].get(c, base[c][1]), base[c][2], pf["formulas"].get(c, FORMULA_DERIVADA.get(c)))
            for c in pf["orden"]]


# --------------------------------------------------------------------------- utilidades
def _load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _num(x):
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _periodo(p) -> str:
    return str(p).strip()


def _anio_trimestre(p: str) -> tuple[int, int, bool]:
    """'3T26' -> (2026, 3, False); '4T26E' -> (2026, 4, True)."""
    est = p.endswith("E")
    q = p.rstrip("E")
    t, yy = q.split("T")
    return 2000 + int(yy), int(t), est


def _anio(p: str) -> int:
    return int(p[:4])


def ratios_de(tipo: str) -> list[tuple[str, str]]:
    return [(c, et) for c, et, _, _ in RATIOS.get(tipo, [])]


def _serie_modelo(resumen: dict) -> tuple[list[str], dict[str, list]]:
    s = resumen.get("series", {})
    return s.get("years", []), s.get("sheets", {}).get("Resultados", {})


def _anual_modelo(resumen: dict, tipo: str) -> dict[str, dict[str, float | None]]:
    """{métrica: {periodo: valor}} desde el motor."""
    years, res = _serie_modelo(resumen)
    out: dict[str, dict[str, float | None]] = {}
    for clave, _, fila in METRICAS[tipo]:
        if fila and fila in res:
            out[clave] = {y: _num(v) for y, v in zip(years, res[fila])}
    hojas = resumen.get("series", {}).get("sheets", {})
    for clave, _, hoja, fila in RATIOS.get(tipo, []):
        if fila in hojas.get(hoja, {}):
            out[clave] = {y: _num(v) for y, v in zip(years, hojas[hoja][fila])}
    return out


# Múltiplos de valuación a precio actual (del motor; etiquetas en inglés por pedido del usuario): clave -> (etiqueta, fila de la hoja Ratios, campo NTM del resumen,
# formato). Los años salen de la hoja Ratios (precio actual sobre la cifra de cada año); la columna NTM, del resumen.
MULTIPLOS: dict[str, list[tuple[str, str, str, str | None, str]]] = {
    "corporativo": [("pu", "P/E", "P/U", "pe_ntm", "x"), ("ve_ebitda", "EV/EBITDA", "VE/EBITDA", "ev_ebitda_ntm", "x")],
    "banco": [("pu", "P/E", "P/U", "pe_ntm", "x"), ("pvl", "P/BV", "P/VL", "pbv_current", "x")],
    "fibra": [("p_ffo", "P/FFO", "P/FFO", "p_ffo_ntm", "x"), ("affo_nav", "AFFO/NAV", "AFFO / NAV contable", None, "pct"),
              ("p_nav", "P/NAV", "Precio / NAV contable", None, "x")],
}
N_MULTIPLOS_EST = 3      # años estimados que se muestran (además del último real)


def _cagr_upa(r: dict) -> tuple[float | None, str | None]:
    """CAGR de la UPA del primer año estimado al quinto siguiente (hoy 2026E-2031E) y la etiqueta del periodo.

    Es el crecimiento del PEG del resumen de cobertura (decisión del usuario, 2026-12-17): se mide desde el primer
    año estimado y no desde el último real (`eps_cagr_5y` del motor), para que un año real atípico no lo distorsione.
    Sale de la serie de UPA del motor (hoja Resultados). None si la UPA de alguno de los extremos no es positiva."""
    s = r.get("series") or {}
    years, upa = s.get("years") or [], (s.get("sheets") or {}).get("Resultados", {}).get("UPA")
    est = [i for i, y in enumerate(years) if str(y).endswith("E")]
    if not upa or len(est) < 6:
        return None, None
    a, b = _num(upa[est[0]]), _num(upa[est[5]])
    periodo = f"{years[est[0]]}-{years[est[5]]}"
    if a is None or b is None or a <= 0 or b <= 0:
        return None, periodo
    return (b / a) ** 0.2 - 1, periodo


def _multiplos(carpeta: Path, r: dict, tipo: str) -> dict | None:
    """Tabla de múltiplos: último año real + N_MULTIPLOS_EST estimados + NTM; en FIBRAs, cap rates implícito y objetivo.

    Todo sale del motor (output/resumen.json) y del modelo (valuation.cap_rate); nada se recalcula aquí."""
    years = r.get("series", {}).get("years", [])
    ratios = r.get("series", {}).get("sheets", {}).get("Ratios", {})
    reales = [y for y in years if y.endswith("A")]
    est = [y for y in years if y.endswith("E")][:N_MULTIPLOS_EST]
    periodos = reales[-1:] + est
    filas = []
    for clave, etiqueta, fila, campo_ntm, fmt in MULTIPLOS.get(tipo, []):
        serie = dict(zip(years, ratios.get(fila, [])))
        valores = {p: _num(serie.get(p)) for p in periodos}
        ntm = _num(r.get(campo_ntm)) if campo_ntm else None
        if any(v is not None for v in valores.values()) or ntm is not None:
            filas.append({"clave": clave, "etiqueta": etiqueta, "formato": fmt, "valores": valores, "ntm": ntm})
    cap = {}
    if tipo == "fibra":
        cap["implicito"] = _num(r.get("implied_cap_rate"))
        mp = carpeta / "modelo.yaml"
        if mp.exists():
            cap["objetivo"] = _num(((_load_yaml(mp) or {}).get("valuation") or {}).get("cap_rate"))
        cap = {k: v for k, v in cap.items() if v is not None}
    if not filas and not cap:
        return None
    return {"periodos": periodos, "filas": filas, "cap_rate": cap}


def _lista(bloque: dict, clave: str, n: int) -> list | None:
    v = bloque.get(clave)
    if v is None:
        return None
    if not isinstance(v, list):
        raise ValueError(f"'{clave}' debe ser lista")
    if len(v) != n:
        raise ValueError(f"'{clave}' tiene {len(v)} valores y hay {n} periodos")
    return [_num(x) for x in v]


def _derivar(datos: dict[str, dict[str, float | None]], perfil: str | None = None) -> None:
    derivadas = PERFILES[perfil]["derivadas"] if perfil else DERIVADAS
    for clave, (a, b) in derivadas.items():
        if a in datos and b in datos:
            datos[clave] = {
                p: (datos[a][p] - datos[b].get(p)) if datos[a][p] is not None and datos[b].get(p) is not None else None
                for p in datos[a]
            }


# --------------------------------------------------------------------------- validación
def validar(path: Path) -> tuple[list[str], list[str]]:
    """Regresa (errores, alertas) de un financieros.yaml contra el modelo de su carpeta."""
    errores: list[str] = []
    alertas: list[str] = []
    fin = _load_yaml(path)
    carpeta = path.parent
    modelo = _load_yaml(carpeta / "modelo.yaml")
    resumen_p = carpeta / "output" / "resumen.json"
    if not resumen_p.exists():
        return [f"No existe {resumen_p}: corre el modelo primero"], []
    resumen = json.loads(resumen_p.read_text(encoding="utf-8"))
    tipo = resumen.get("model_type", modelo.get("meta", {}).get("model_type"))
    claves = [c for c, _, _ in METRICAS[tipo]]

    if fin.get("ticker") != resumen.get("ticker"):
        errores.append(f"ticker {fin.get('ticker')} != modelo {resumen.get('ticker')}")
    if fin.get("moneda") != resumen.get("currency"):
        errores.append(f"moneda {fin.get('moneda')} != modelo {resumen.get('currency')}")
    if fin.get("unidades", "millones") != resumen.get("units", "millones"):
        errores.append("unidades distintas a las del modelo")

    anual_mod = _anual_modelo(resumen, tipo)
    years, _ = _serie_modelo(resumen)
    notas = fin.get("notas") or {}

    # ---- anual complementario
    an = fin.get("anual") or {}
    anual_fin: dict[str, dict[str, float | None]] = {}
    if an:
        pers = [_periodo(p) for p in an.get("periodos", [])]
        extra = [p for p in pers if p not in years]
        if extra:
            errores.append(f"anual.periodos fuera del modelo: {extra}")
        for c in claves:
            if c in ("periodos",):
                continue
            try:
                v = _lista(an, c, len(pers))
            except ValueError as e:
                errores.append(f"anual: {e}")
                continue
            if v is None:
                continue
            anual_fin[c] = dict(zip(pers, v))
            if c in anual_mod:
                for p, x in anual_fin[c].items():
                    m = anual_mod[c].get(p)
                    if x is not None and m is not None and abs(x - m) > TOLERANCIA * max(abs(m), 1):
                        alertas.append(f"anual {c} {p}: {x:,.1f} difiere del modelo {m:,.1f}")
        fuentes = {str(k): v for k, v in (an.get("fuentes") or {}).items()}
        for c, serie in anual_fin.items():
            for p, x in serie.items():
                if p.endswith("A") and x is not None and p not in fuentes:
                    errores.append(f"anual {c} {p} reportado sin fuente en anual.fuentes")
            if any(p.endswith("E") and x is not None for p, x in serie.items()) and not an.get("supuestos"):
                errores.append(f"anual {c}: hay estimados sin 'supuestos'")
    for c in ("utilidad_bruta", "ingresos_por_intereses"):
        if c in claves and c not in anual_fin and c not in notas:
            alertas.append(f"anual: falta '{c}' (o explicación en notas)")

    # ---- coherencia entre líneas (anual)
    comb = {c: {**anual_mod.get(c, {}), **{p: v for p, v in anual_fin.get(c, {}).items() if v is not None}}
            for c in set(anual_mod) | set(anual_fin)}
    if tipo == "corporativo" and "utilidad_bruta" in comb:
        for p, ub in comb["utilidad_bruta"].items():
            ing, ebit = comb.get("ingresos", {}).get(p), comb.get("ebit", {}).get(p)
            if ub is None or ing in (None, 0):
                continue
            if not 0 < ub / ing < 1:
                errores.append(f"anual {p}: margen bruto {ub / ing:.1%} fuera de (0, 100%)")
            if ebit is not None and ub < ebit:
                alertas.append(f"anual {p}: utilidad bruta {ub:,.0f} < EBIT {ebit:,.0f}")
    if tipo == "banco" and "ingresos_por_intereses" in comb:
        for p, ii in comb["ingresos_por_intereses"].items():
            mf = comb.get("margen_financiero", {}).get(p)
            if ii is not None and mf is not None and ii < mf:
                errores.append(f"anual {p}: ingresos por intereses {ii:,.0f} < margen financiero {mf:,.0f}")

    # ---- trimestral
    tr = fin.get("trimestral") or {}
    if not tr:
        alertas.append("sin bloque trimestral")
        return errores, alertas
    pers = [_periodo(p) for p in tr.get("periodos", [])]
    try:
        info = [_anio_trimestre(p) for p in pers]
    except ValueError:
        return errores + [f"trimestral.periodos con formato inválido (usar 1T24 ... 4T26E): {pers}"], alertas
    fuentes = {str(k): v for k, v in (tr.get("fuentes") or {}).items()}
    trim: dict[str, list] = {}
    for c in claves:
        if c in DERIVADAS:
            continue
        try:
            v = _lista(tr, c, len(pers))
        except ValueError as e:
            errores.append(f"trimestral: {e}")
            continue
        if v is None:
            if c not in notas:
                alertas.append(f"trimestral: falta '{c}' (o explicación en notas)")
            continue
        trim[c] = v
    for p, (_, _, est) in zip(pers, info):
        if not est and p not in fuentes and any(trim[c][pers.index(p)] is not None for c in trim):
            errores.append(f"trimestral {p}: reportado sin fuente en trimestral.fuentes")
    if any(est for _, _, est in info) and not tr.get("supuestos"):
        errores.append("trimestral: hay estimados sin 'supuestos'")

    # cuadre contra el anual (modelo o anual complementario)
    for c, serie in trim.items():
        ref = comb.get(c, {})
        por_anio: dict[int, list] = {}
        for (a, q, est), x in zip(info, serie):
            por_anio.setdefault(a, []).append((q, est, x))
        for a, lst in sorted(por_anio.items()):
            qs = sorted(q for q, _, _ in lst)
            if qs != [1, 2, 3, 4] or any(x is None for _, _, x in lst):
                continue
            total = sum(x for _, _, x in lst)
            p_ref = next((p for p in ref if _anio(p) == a), None)
            if p_ref is None or ref[p_ref] is None:
                continue
            m = ref[p_ref]
            dif = (total - m) / abs(m) if m else 0
            if abs(dif) > TOLERANCIA:
                hay_est = any(est for _, est, _ in lst)
                msg = f"trimestral {c} {a}: suma de trimestres {total:,.1f} vs anual {p_ref} {m:,.1f} ({dif:+.2%})"
                if hay_est:
                    errores.append(msg + " -> los estimados deben cuadrar con el modelo")
                elif f"cuadre_{a}" in notas or f"cuadre_{c}_{a}" in notas:
                    alertas.append(msg + " (explicado en notas)")
                else:
                    errores.append(msg + " -> explicar en notas.cuadre_<año> (p. ej. reexpresión)")
    return errores, alertas


# --------------------------------------------------------------------------- construcción
# Nombre de cada método de valuación (mismos que las gráficas del editor). Un reporte aprobado puede renombrar un
# método con `etiquetas_metodos` en su encabezado cuando el modelo lo usa como vehículo de otra cosa
# (p. ej. `pe` = "Escenario de fusión").
NOMBRES_METODOS = {"dcf": "DCF (FCFF)", "ev_ebitda": "VE/EBITDA objetivo", "pe": "P/U objetivo",
                   "residual_income": "Ingreso residual", "pbv": "P/VL justificado",
                   "ddm": "Descuento de distribuciones", "nav": "NAV (cap rate)", "affo_yield": "Rendimiento AFFO",
                   "dividend_yield": "Rendimiento por dividendo"}


def _reporte_vigente(carpeta: Path) -> dict:
    """Encabezado YAML del reporte aprobado más reciente de la emisora ({} si no hay)."""
    for rp in sorted((carpeta / "reportes").glob("*.md"), reverse=True):
        txt = rp.read_text(encoding="utf-8")
        if not txt.startswith("---"):
            continue
        try:
            fm = yaml.safe_load(txt.split("---", 2)[1]) or {}
        except yaml.YAMLError:
            continue
        if fm.get("revisado_por") == "head-of-research" and fm.get("estado") in ("aprobado", "publicado"):
            return fm
    return {}


def _etiquetas_metodos(metodos: dict, rep: dict, nombre: str) -> dict[str, str]:
    base = dict(NOMBRES_METODOS)
    if "FIBRA" in (nombre or "").upper():
        base["dividend_yield"] = "Rendimiento por distribución"
    base.update({str(k): str(v) for k, v in (rep.get("etiquetas_metodos") or {}).items()})
    return {k: base.get(k, k) for k in (metodos or {})}


# Estados financieros anuales que la ficha muestra además del P&L (selector P&L / Balance / Flujo). Salen del motor
# (output/resumen.json: series.sheets + series.filas). Bancos y aseguradoras no llevan flujo de efectivo (su valor
# se explica por ROE y capital); el modelo FIBRA no tiene hoja de flujo y se presenta su generación de flujo
# (FFO -> AFFO -> distribución) con filas de la hoja Resultados.
FILAS_OCULTAS = {"Comprobación (debe ser 0)"}
RENOMBRAR_FILAS = {"Otros activos netos (cuadre)": "Otros activos netos"}
# Aseguradora modelada como banco: las líneas del balance bancario significan otra cosa
BALANCE_PERFIL = {"aseguradora": {"Captación": "Reservas técnicas", "Activos productivos": "Inversiones (float)",
                                  "Activos totales": "Activos totales", "Capital contable": "Capital contable",
                                  "Capital / activos": "Capital / activos"}}
FLUJO_FIBRA = [("Generación de flujo", "seccion", False, 0), ("FFO consolidado", "num", False, 0),
               ("FFO atribuible", "num", True, 0), ("Capex de mantenimiento", "num", False, 0),
               ("AFFO", "num", True, 0), ("AFFO por CBFI", "ps", False, 0), ("Distribución por CBFI", "ps", True, 0)]
TIPOS_REPORTE = {"inicio_cobertura": "Inicio de cobertura", "cambio_valuacion": "Cambio de valuación",
                 "trimestral": "Reporte trimestral", "nota_evento": "Nota de evento", "actualizacion": "Actualización",
                 "reanudacion": "Reanudación de cobertura"}


def _estado(filas: list, valores: dict, years: list[str], renombrar: dict | None = None) -> list[dict]:
    out = []
    for et, f, b, sang in filas:
        if f == "seccion":
            out.append({"concepto": et, "formato": "seccion", "negrita": True, "sangria": 0, "valores": {}})
            continue
        if et in FILAS_OCULTAS or et not in valores or (renombrar is not None and et not in renombrar):
            continue
        nombre = (renombrar or {}).get(et) or RENOMBRAR_FILAS.get(et, et)
        out.append({"concepto": nombre, "formato": f, "negrita": bool(b), "sangria": int(sang),
                    "valores": {y: _num(v) for y, v in zip(years, valores[et])}})
    # sin secciones vacías
    return [x for i, x in enumerate(out)
            if x["formato"] != "seccion" or (i + 1 < len(out) and out[i + 1]["formato"] != "seccion")]


def _estados(r: dict, tipo: str, perfil: str | None) -> dict:
    s = r.get("series", {})
    years, sh, filas = s.get("years", []), s.get("sheets", {}), s.get("filas", {})
    est = {}
    if filas.get("Balance"):
        bal = _estado(filas["Balance"], sh.get("Balance", {}), years, BALANCE_PERFIL.get(perfil))
        # año sin capital contable en el modelo (histórico no capturado): sin balance ese año, aunque el motor
        # arrastre partidas constantes (otros activos netos) o ceros de relleno
        ancla = next((f for f in bal if f["concepto"].startswith(("Capital contable", "Patrimonio"))), None)
        if ancla and not s.get("sin_ancla"):
            vacios = {y for y, v in ancla["valores"].items() if v is None}
            for f in bal:
                f["valores"] = {y: (None if y in vacios else v) for y, v in f["valores"].items()}
        est["balance"] = bal
    if tipo == "corporativo" and filas.get("Flujo"):
        est["flujo"] = _estado(filas["Flujo"], sh.get("Flujo", {}), years)
    elif tipo == "fibra":
        est["flujo"] = _estado(FLUJO_FIBRA, sh.get("Resultados", {}), years)
    return {k: v for k, v in est.items() if v}


def _reportes(carpeta: Path) -> list[dict]:
    """PDFs publicados con su reporte aprobado por el Head (más reciente primero)."""
    out = []
    for pdf in sorted((carpeta / "publicados").glob("*.pdf"), reverse=True):
        md = carpeta / "reportes" / f"{pdf.stem}.md"
        if not md.exists():
            continue
        txt = md.read_text(encoding="utf-8")
        try:
            fm = yaml.safe_load(txt.split("---", 2)[1]) or {} if txt.startswith("---") else {}
        except yaml.YAMLError:
            fm = {}
        if fm.get("revisado_por") != "head-of-research" or fm.get("estado") not in ("aprobado", "publicado"):
            continue
        titulo = next((ln[2:].strip() for ln in txt.split("---", 2)[-1].splitlines() if ln.startswith("# ")), "")
        tipo = str(fm.get("tipo") or "")
        out.append({"fecha": str(fm.get("fecha") or pdf.stem[:10]), "tipo": tipo,
                    "tipo_nombre": TIPOS_REPORTE.get(tipo, tipo.replace("_", " ").capitalize()),
                    "titulo": titulo, "recomendacion": fm.get("recomendacion"),
                    "precio_objetivo": _num(fm.get("precio_objetivo")),
                    "archivo": str(pdf.relative_to(REPO_ROOT))})
    return sorted(out, key=lambda x: x["fecha"], reverse=True)


def _montecarlo(carpeta: Path, r: dict) -> dict | None:
    """output/montecarlo.json, solo si corresponde al modelo vigente (mismo PO base y precio)."""
    mp = carpeta / "output" / "montecarlo.json"
    if not mp.exists():
        return None
    mc = json.loads(mp.read_text(encoding="utf-8"))
    if round(mc.get("po_base", -1), 4) != round(r.get("target_price") or 0, 4) or \
            round(mc.get("precio", -1), 4) != round(r.get("price") or 0, 4):
        return None   # simulación vieja: se regenera con `python -m tools.modelo correr`
    out = {k: mc[k] for k in ("simulaciones", "descartadas", "semilla", "generado", "precio", "po_base", "media",
                               "desviacion", "percentiles", "prob_recomendacion", "prob_po_sobre_precio",
                               "rte_percentiles", "histograma", "motores")}
    out["umbrales"] = {"compra": mc["umbrales"]["compra_min_rendimiento"], "venta": mc["umbrales"]["venta_max_rendimiento"]}
    out["rend_dividendo_ntm"] = mc.get("rendimiento_dividendo_ntm")
    out["bandas"] = _bandas_montecarlo(mc.get("proyecciones"), r.get("model_type"))
    return out


PCT_BANDAS = (10, 25, 50, 75, 90)


def _bandas_montecarlo(proy: dict | None, tipo: str | None) -> dict:
    """{métrica: {periodo: [p10, p25, p50, p75, p90]}} de las proyecciones del Montecarlo (solo años estimados).

    Se mapean las mismas filas del motor que grafica el dashboard (METRICAS y RATIOS); las métricas derivadas no llevan
    banda (un percentil de una resta no es la resta de percentiles)."""
    if not proy or tipo not in METRICAS:
        return {}
    per, hojas = proy.get("periodos") or [], proy.get("hojas") or {}
    pares = [(c, "Resultados", fila) for c, _, fila in METRICAS[tipo] if fila] + \
            [(c, hoja, fila) for c, _, hoja, fila in RATIOS.get(tipo, [])]
    out: dict[str, dict[str, list]] = {}
    for clave, hoja, fila in pares:
        f = (hojas.get(hoja) or {}).get(fila)
        if not f or not all(f"p{q}" in f for q in PCT_BANDAS):
            continue
        out[clave] = {p: [_num(f[f"p{q}"][k]) for q in PCT_BANDAS] for k, p in enumerate(per)
                      if all(_num(f[f"p{q}"][k]) is not None for q in PCT_BANDAS)}
    return out


def _universo() -> dict[str, dict]:
    u = _load_yaml(UNIVERSO)
    out = {}
    for sector, blk in (u.get("sectores") or {}).items():
        for e in blk.get("emisoras", []):
            if e["ticker"] in out:
                raise ValueError(f"universo.yaml: la clave {e['ticker']!r} está repetida; usa un sufijo para la de otro mercado (p. ej. GAP.US)")
            out[e["ticker"]] = {**e, "sector_clave": sector}
    return out


def _emisora(carpeta: Path, uni: dict[str, dict]) -> dict | None:
    rp = carpeta / "output" / "resumen.json"
    if not rp.exists():
        return None
    r = json.loads(rp.read_text(encoding="utf-8"))
    tipo = r["model_type"]
    u = uni.get(r["ticker"], {})
    perfil = perfil_de(tipo, u.get("subsector"))
    years, _ = _serie_modelo(r)
    n_hist = r.get("series", {}).get("n_hist", sum(1 for y in years if y.endswith("A")))
    anual = _anual_modelo(r, tipo)
    del_motor = sorted([c, p] for c, ser in anual.items() for p, v in ser.items() if v is not None)
    fin_p = carpeta / "financieros.yaml"
    fin = _load_yaml(fin_p) if fin_p.exists() else {}
    # Solo se publica lo aprobado por el Head (regla de la casa: solo el Head aprueba)
    if fin.get("revisado_por") != "head-of-research":
        fin = {}
    notas = {str(k): str(v) for k, v in (fin.get("notas") or {}).items()}
    fuentes_a, fuentes_t, sup_a, sup_t = {}, {}, None, None

    an = fin.get("anual") or {}
    if an:
        pers = [_periodo(p) for p in an.get("periodos", [])]
        for c, _, fila in METRICAS[tipo]:
            v = an.get(c)
            if isinstance(v, list) and len(v) == len(pers):
                base = anual.setdefault(c, {y: None for y in years})
                for p, x in zip(pers, v):
                    if p in base and (base[p] is None or fila is None):
                        base[p] = _num(x)
        fuentes_a = {str(k): str(v) for k, v in (an.get("fuentes") or {}).items()}
        sup_a = an.get("supuestos")
    for c, _, _ in METRICAS[tipo]:
        anual.setdefault(c, {y: None for y in years})
    _derivar(anual, perfil)

    trim_per: list[str] = []
    trim: dict[str, dict[str, float | None]] = {}
    tr = fin.get("trimestral") or {}
    if tr:
        trim_per = [_periodo(p) for p in tr.get("periodos", [])]
        for c, _, _ in METRICAS[tipo]:
            v = tr.get(c)
            if isinstance(v, list) and len(v) == len(trim_per):
                trim[c] = {p: _num(x) for p, x in zip(trim_per, v)}
        for c, _, _ in METRICAS[tipo]:
            trim.setdefault(c, {p: None for p in trim_per})
        _derivar(trim, perfil)
        fuentes_t = {str(k): str(v) for k, v in (tr.get("fuentes") or {}).items()}
        sup_t = tr.get("supuestos")

    rep = _reporte_vigente(carpeta)
    campos = ["ticker", "name", "sector", "model_type", "analyst", "currency", "price_currency", "units",
              "last_update", "price", "price_date", "target_price", "target_date", "upside",
              "dividend_yield_ntm", "expected_total_return", "rating", "cost_of_equity", "wacc",
              "terminal_growth", "market_cap", "pe_ntm", "ev_ebitda_ntm", "pbv_current", "roe_next",
              "p_ffo_ntm", "affo_yield_ntm", "ltv_last", "net_debt_ebitda_last", "target_by_method", "weights"]
    cagr_upa, cagr_periodo = _cagr_upa(r)
    return {
        **{k: r.get(k) for k in campos},
        "eps_cagr_fwd": cagr_upa, "eps_cagr_fwd_periodo": cagr_periodo,
        "nombre_corto": u.get("nombre", r.get("name")),
        "subsector": u.get("subsector"),
        "conviccion": rep.get("conviccion"),
        "etiquetas_metodos": _etiquetas_metodos(r.get("target_by_method"), rep, r.get("name")),
        "perfil": perfil,
        "metricas": [{"clave": c, "etiqueta": e, **({"formula": f} if f else {})} for c, e, _, f in metricas_de(tipo, perfil)]
                    + [{"clave": c, "etiqueta": e, "formato": "pct"} for c, e in ratios_de(tipo)],
        "base_margen": PERFILES[perfil]["base_margen"] if perfil else BASE_MARGEN[tipo],
        "anual": {"periodos": years, "n_hist": n_hist, "datos": anual, "fuentes": fuentes_a,
                  "supuestos": sup_a, "fuente_modelo": "Modelo de la casa (tools/modelo), output/resumen.json"},
        "trimestral": {"periodos": trim_per, "datos": trim, "fuentes": fuentes_t, "supuestos": sup_t},
        "notas": notas,
        "estados": _estados(r, tipo, perfil),
        "montecarlo": _montecarlo(carpeta, r),
        "multiplos": _multiplos(carpeta, r, tipo),
        "reportes": _reportes(carpeta),
        "tiene_financieros": bool(fin),
        "carpeta": str(carpeta.relative_to(REPO_ROOT) if carpeta.is_relative_to(REPO_ROOT) else carpeta),
        "_del_motor": del_motor,
    }


def datos_casa() -> dict:
    """Estructura consolidada (la usan la página y la base SQLite)."""
    uni = _universo()
    emisoras = []
    for carpeta in sorted(COVERAGE.glob("*/*/")):
        # misma regla que los envíos de consenso: solo cobertura aprobada (estado `cubierta` en el universo)
        if (carpeta / "modelo.yaml").exists() and uni.get(carpeta.name, {}).get("estado") == "cubierta":
            e = _emisora(carpeta, uni)
            if e:
                emisoras.append(e)
    return {
        "casa": casa()["nombre"],
        "casa_corta": casa()["nombre_corto"],
        "generado": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "emisoras": emisoras,
        "sin_cobertura": [
            {"ticker": t, "nombre": u.get("nombre"), "sector": u.get("sector_clave"), "subsector": u.get("subsector")}
            for t, u in uni.items() if t not in {e["ticker"] for e in emisoras}
        ],
    }


# La página es pública: lleva cifras, valuación, estados financieros del modelo y los PDF publicados, con una sola
# fuente genérica. Las fuentes por periodo, las notas de trabajo (cuadres, pendientes, discrepancias), los supuestos
# de captura y los nombres de los agentes se quedan en la base y los YAML.


# Horizonte que muestra la página: los modelos proyectan hasta 2031E-2040E, pero la página solo enseña hasta este año
# (decisión del usuario, 2026-12-08). La base SQLite y los modelos conservan el horizonte completo.
ULTIMO_ANIO_PAGINA = 2031


def _recortar_horizonte(e: dict, ultimo: int = ULTIMO_ANIO_PAGINA) -> None:
    an = e["anual"]
    quitar = {p for p in an.get("periodos", []) if _anio(p) > ultimo}
    if not quitar:
        return
    an["periodos"] = [p for p in an["periodos"] if p not in quitar]
    for serie in (an.get("datos") or {}).values():
        for p in quitar:
            serie.pop(p, None)
    for filas in (e.get("estados") or {}).values():
        for f in filas or []:
            for p in quitar:
                (f.get("valores") or {}).pop(p, None)


# Múltiplos en inglés en toda la página (pedido del usuario, 2026-12-12 y 2026-12-17). Los modelos y los reportes
# conservan la nomenclatura en español (P/U, VE/EBITDA, P/VL); la página pública traduce al mostrar, en cualquier
# texto: etiquetas de filas del motor, nombres de métodos y títulos de reportes.
_MULTIPLOS_EN = [
    (re.compile(r"(?<![\w/])VE\s*/\s*Ventas\b"), "EV/Sales"),
    (re.compile(r"(?<![\w/])VE\s*/\s*(?=[A-Z])"), "EV/"),
    (re.compile(r"(?<![\w/])P\s*/\s*U\b(?!\w)"), "P/E"),
    (re.compile(r"(?<![\w/])P\s*/\s*V[LC]\b"), "P/BV"),
    (re.compile(r"(?<![\w/])P\s*/\s*Ventas\b"), "P/Sales"),
    (re.compile(r"(?<![\w/])DN\s*/\s*EBITDA"), "Net debt/EBITDA"),
    (re.compile(r"\bDeuda neta\s*/\s*EBITDA"), "Net debt / EBITDA"),
    (re.compile(r"\bPrecio\s*/\s*NAV\b"), "P/NAV"),
    (re.compile(r"\b((?:EV|P|Net debt)\s?/\s?[A-Za-z]+) objetivo\b"), r"Target \1"),
    (re.compile(r"\b(P/BV) justificado\b"), r"Justified \1"),
]


def multiplos_en_ingles(texto: str) -> str:
    for patron, repl in _MULTIPLOS_EN:
        texto = patron.sub(repl, texto)
    return texto


def _traducir_multiplos(o):
    """Aplica `multiplos_en_ingles` a todos los textos (valores, no llaves) de la estructura."""
    if isinstance(o, dict):
        return {k: (v if k == "archivo" else _traducir_multiplos(v)) for k, v in o.items()}
    if isinstance(o, list):
        return [_traducir_multiplos(v) for v in o]
    return multiplos_en_ingles(o) if isinstance(o, str) else o


def datos_publicos(datos: dict) -> dict:
    out = copy.deepcopy(datos)
    out.pop("fuente", None)
    for x in out.get("sin_cobertura", []):  # sin notas de trabajo del universo (p. ej. "(validar situación)")
        x["nombre"] = re.sub(r"\s*\((?:validar|situación especial)[^)]*\)", "", x.get("nombre") or "")
    for e in out["emisoras"]:
        e.pop("analyst", None)
        e["notas"] = {}
        _recortar_horizonte(e)
        for frec in ("anual", "trimestral"):
            b = e[frec]
            b["supuestos"] = None
            # la página solo cita «cifras publicadas por la empresa y proyecciones de la casa»;
            # las fuentes por periodo (documento, página) se quedan en la base y en financieros.yaml
            b["fuentes"] = {}
            b.pop("fuente_modelo", None)
        # PDFs publicados: la página los sirve desde web/reportes/<TICKER>/ (los copia `construir`)
        for r in e.get("reportes") or []:
            r["archivo"] = f"reportes/{e['ticker']}/{Path(r['archivo']).name}"
    return _traducir_multiplos(out)


def construir(db_path: Path | None = None) -> Path:
    """YAML -> base SQLite -> página: la página se arma SOLO con lo que hay en la base.

    Si esta copia no trae la plantilla de la página (la plantilla abierta no la incluye), se construye solo la base."""
    from .basedatos import construir_db, datos_desde_db

    db = construir_db(db_path)
    if not PLANTILLA.exists():
        return db
    privados = datos_desde_db(db)
    datos = datos_publicos(privados)
    WEB_DIR.mkdir(exist_ok=True)
    # copia de los PDFs publicados (no se versiona: web/reportes/ está en .gitignore; el original vive en publicados/)
    dest = WEB_DIR / "reportes"
    if dest.exists():
        shutil.rmtree(dest)
    for e in privados["emisoras"]:
        for r in e.get("reportes") or []:
            (dest / e["ticker"]).mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / r["archivo"], dest / e["ticker"] / Path(r["archivo"]).name)
    (WEB_DIR / "datos.json").write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    logo = LOGO.read_text(encoding="utf-8") if LOGO.exists() else ""
    out = WEB_DIR / "index.html"
    out.write_text(pagina(datos, logo), encoding="utf-8")
    return out


def pagina(datos: dict, logo: str = "") -> str:
    """HTML autocontenido de la página a partir de la estructura pública (la usa también el tablero de consenso)."""
    js = json.dumps(datos, ensure_ascii=False, separators=(",", ":"), default=str)
    js = js.replace("</", "<\\/").replace("<!--", "<\\!--")
    if not PLANTILLA.exists():
        raise FileNotFoundError("Esta copia no incluye la plantilla de la página web (tools/dashboard/plantilla/).")
    html = PLANTILLA.read_text(encoding="utf-8")
    html = html.replace("/*__DATOS__*/null", js).replace("<!--__LOGO__-->", logo)
    return html.replace("__CASA__", escape(datos.get("casa") or casa()["nombre"], quote=True))
