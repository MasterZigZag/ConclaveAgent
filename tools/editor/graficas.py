"""Gráficas estándar de los reportes (SVG estático para HTML/PDF).

Reglas (skill dataviz): una sola escala por gráfica (nunca doble eje), trazos delgados, extremo de dato
redondeado de 4px anclado a la línea base, líneas de 2px, marcadores >= 8px, rejilla tenue, etiquetas directas
selectivas, leyenda cuando hay >= 2 series y texto siempre en tintas de texto (nunca en el color de la serie).
Paletas validadas con scripts/validate_palette.js (ver marca/marca.yaml).
"""
from __future__ import annotations

import math
import re
from html import escape

from tools.modelo.formato import fmt_pct

FONT = "Inter, 'Segoe UI', Helvetica, Arial, sans-serif"
MENOS = "\u2212"   # signo menos tipográfico (manual de estilo); Inter lo trae en todos sus pesos
# Inter convierte por contexto (`calt`) la «x» en «×» cuando le sigue un dígito ("14.1x 2027E" -> "14.1× 2027E") y
# no en otros casos ("14.1x (30%)"). El manual pide «x» en los múltiplos: se apaga `calt` en todas las gráficas.
SVG_ESTILO = "font-feature-settings:'calt' 0"


def _svg(W: float, H: float, etiqueta: str) -> str:
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="{FONT}" '
            f'style="{SVG_ESTILO}" role="img" aria-label="{escape(etiqueta)}">')


def _menos(s: str) -> str:
    """Cifra formateada con el signo menos tipográfico (U+2212) en lugar del guion."""
    return s.replace("-", MENOS)


def _texto(s: str) -> str:
    """Texto libre de una gráfica (títulos, etiquetas del encabezado): múltiplos con «x», nunca «×» (12.5x)."""
    return escape(re.sub(r"(\d)\s?×", r"\1x", str(s)))


def _fmt(v: float, kind: str) -> str:
    if v is None:
        return "-"
    if v == 0:
        return "0"
    if kind == "pct":
        return _menos(f"{v:.1%}")
    if kind == "ps":
        return _menos(f"{v:,.2f}")
    if abs(v) >= 1000:
        return _menos(f"{v:,.0f}")
    return _menos(f"{v:,.1f}")


def _marcas(lo: float, hi: float, objetivo: int = 4, kind: str = "num") -> tuple[float, list[float]]:
    """Marcas «bonitas» del eje: paso de 1, 2, 2.5 o 5 x 10^k, uniformes y que cubren [lo, hi].

    Elige el paso cuyo número de intervalos queda más cerca de `objetivo` (desempate: el que menos rango desperdicia).
    En porcentajes descarta los pasos que pedirían dos decimales (0.25%): el manual de estilo usa un decimal.
    """
    if hi - lo < 1e-12:
        pad = abs(hi) * 0.1 or 0.01
        lo, hi = lo - pad, hi + pad
    e = math.floor(math.log10((hi - lo) / objetivo))
    mejor = None
    for k in (e - 1, e, e + 1):
        for m in (1, 2, 2.5, 5):
            paso = m * 10.0 ** k
            if kind == "pct" and _decimales(paso * 100) > 1:
                continue
            a, b = math.floor(lo / paso + 1e-9), math.ceil(hi / paso - 1e-9)
            clave = (abs((b - a) - objetivo), (b - a) * paso - (hi - lo))
            if mejor is None or clave < mejor[0]:
                mejor = (clave, paso, a, b)
    if mejor is None:   # rango menor a ~0.1 pp: se admite el paso fino
        return _marcas(lo, hi, objetivo)
    _, paso, a, b = mejor
    return paso, [round(i * paso, 12) for i in range(a, b + 1)]


def _decimales(paso: float) -> int:
    for d in range(7):
        if abs(round(paso, d) - paso) <= abs(paso) * 1e-6:
            return d
    return 6


def _fmt_marca(v: float, paso: float, kind: str) -> str:
    """Rótulo de una marca del eje: tantos decimales como pide el paso (nunca 7.2% para una marca de 7.25%)."""
    if kind == "pct":
        d = max(1, _decimales(paso * 100))
        return _menos(f"{v * 100:.{d}f}%")
    if abs(v) < abs(paso) * 1e-9:
        return "0"
    d = max(2 if kind == "ps" else 0, _decimales(paso))
    return _menos(f"{v:,.{d}f}")


def _ancho_texto(s: str, size: float = 9.0) -> float:
    """Ancho aproximado de un rótulo numérico en Inter (cifras ~0.6 em)."""
    return len(s) * size * 0.6


def _rotulos_eje(n: int, n_hist: int, max_todos: int = 12) -> set[int]:
    """Índices de años rotulados en el eje X.

    Hasta `max_todos` años se rotulan todos. Con más, uno de cada dos (alternancia anclada en el último reportado)
    más el primero, el último reportado y el último; se omite el vecino inmediato de un rótulo obligatorio para que
    no se enciman.
    """
    if n <= max_todos:
        return set(range(n))
    fijos = {0, n - 1} | ({n_hist - 1} if 0 < n_hist <= n else set())
    ancla = n_hist - 1 if 0 < n_hist <= n else 0
    alternos = {i for i in range(n) if (i - ancla) % 2 == 0 and not any(abs(i - f) == 1 for f in fijos)}
    return fijos | alternos


def _bar_path(x: float, y_base: float, w: float, h: float, r: float = 4.0) -> str:
    """Barra vertical con esquinas redondeadas solo en el extremo del dato (arriba si h>0)."""
    r = min(r, w / 2, abs(h))
    if h >= 0:
        top = y_base - h
        return (f"M{x:.1f},{y_base:.1f} V{top + r:.1f} Q{x:.1f},{top:.1f} {x + r:.1f},{top:.1f} "
                f"H{x + w - r:.1f} Q{x + w:.1f},{top:.1f} {x + w:.1f},{top + r:.1f} V{y_base:.1f} Z")
    bot = y_base - h
    return (f"M{x:.1f},{y_base:.1f} V{bot - r:.1f} Q{x:.1f},{bot:.1f} {x + r:.1f},{bot:.1f} "
            f"H{x + w - r:.1f} Q{x + w:.1f},{bot:.1f} {x + w:.1f},{bot - r:.1f} V{y_base:.1f} Z")


def _hbar_path(x0: float, y: float, length: float, h: float, r: float = 4.0) -> str:
    r = min(r, h / 2, length)
    x1 = x0 + length
    return (f"M{x0:.1f},{y:.1f} H{x1 - r:.1f} Q{x1:.1f},{y:.1f} {x1:.1f},{y + r:.1f} V{y + h - r:.1f} "
            f"Q{x1:.1f},{y + h:.1f} {x1 - r:.1f},{y + h:.1f} H{x0:.1f} Z")


def _leyenda(W: float, items: list[tuple[str, str]]) -> str:
    """Leyenda alineada a la derecha; cada elemento es (etiqueta, marcador SVG dibujado en x=0)."""
    out = []
    x0 = W - 85 * len(items)
    for k, (lab, marcador) in enumerate(items):
        x = x0 + k * 85
        out.append(f'<g transform="translate({x},0)">{marcador}</g>'
                   f'<text x="{x + (14 if marcador.startswith("<rect") else 22)}" y="14" font-size="9.5" '
                   f'fill="#666666">{lab}</text>')
    return "".join(out)


def _eje_y(marcas: list[float], paso: float, kind: str, sy, L: float, W: float, R: float) -> list[str]:
    out = []
    for v in marcas:
        y = sy(v)
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="#e7e7e7" stroke-width="1"/>'
                   f'<text x="{L - 6}" y="{y + 3:.1f}" font-size="9" fill="#666666" text-anchor="end" '
                   f'style="font-variant-numeric:tabular-nums">{_fmt_marca(v, paso, kind)}</text>')
    return out


def barras_estimados(titulo: str, years: list[str], values: list, n_hist: int, colores: dict,
                     kind: str = "num", nota: str = "") -> str:
    """Barras por año: reportado (tono oscuro) vs estimado (tono claro) de la misma rampa.

    Eje con marcas bonitas que incluyen el cero. La cifra de una barra negativa va debajo de su extremo (y debajo de
    cualquier barra vecina que alcance su ancho), con espacio reservado sobre el eje de años.
    """
    pts = [(y, v, i < n_hist) for i, (y, v) in enumerate(zip(years, values)) if v is not None]
    if not pts:
        return ""
    W, H, R, T, B = 560, 230, 12, 40, 30
    n = len(pts)
    nh = sum(1 for *_, h in pts if h)          # años reportados entre los que sí tienen dato
    vals = [v for _, v, _ in pts]
    paso, marcas = _marcas(min(min(vals), 0), max(max(vals), 0), 4, kind)
    label_idx = {0, n - 1} | ({nh - 1} if nh else set())
    tope = (31 if nota else 21) + 7              # la cifra más alta no invade título, nota ni leyenda
    ph = H - T - B
    for intento in range(5):
        vlo, vhi = marcas[0], marcas[-1]
        sy = lambda v, vlo=vlo, vhi=vhi: T + ph * (vhi - v) / (vhi - vlo)  # noqa: E731
        L = max(44, int(10 + 5.6 * max(len(_fmt_marca(v, paso, kind)) for v in marcas)))
        slot = (W - L - R) / n
        bw = min(34.0, slot * 0.6)
        cxs = [L + slot * i + slot / 2 for i in range(n)]
        etiquetas = {}
        for i in label_idx:
            v = vals[i]
            txt = _fmt(v, kind)
            mitad = _ancho_texto(txt) / 2
            # barras del mismo signo que alcanzan el ancho de la cifra (la propia incluida)
            vecinas = [vals[j] for j in range(n) if abs(cxs[j] - cxs[i]) < mitad + bw / 2 and (vals[j] < 0) == (v < 0)]
            ty = max(sy(u) for u in vecinas) + 11 if v < 0 else min(sy(u) for u in vecinas) - 4
            etiquetas[i] = (ty, txt)
        bajo = max((ty for i, (ty, _) in etiquetas.items() if vals[i] < 0), default=None)
        alto = min((ty for i, (ty, _) in etiquetas.items() if vals[i] >= 0), default=None)
        crece_abajo = bajo is not None and bajo > H - B - 2
        crece_arriba = alto is not None and alto < tope
        if not (crece_abajo or crece_arriba) or intento == 4:
            break
        marcas = ([round(marcas[0] - paso, 12)] if crece_abajo else []) + marcas + \
                 ([round(marcas[-1] + paso, 12)] if crece_arriba else [])
    out = [_svg(W, H, titulo),
           f'<text x="0" y="14" font-size="12" font-weight="600" fill="#191919">{_texto(titulo)}</text>']
    if nota:
        out.append(f'<text x="0" y="28" font-size="9.5" fill="#666666">{_texto(nota)}</text>')
    # leyenda: solo las series presentes (sin «Reportado» si ningún año reportado tiene dato)
    items = [(lab, f'<rect x="0" y="5" width="10" height="10" rx="2" fill="{col}"/>')
             for lab, col, hay in (("Reportado", colores["serie_real"], nh > 0),
                                   ("Estimado", colores["serie_estimada"], nh < n)) if hay]
    out.append(_leyenda(W, items))
    out += _eje_y(marcas, paso, kind, sy, L, W, R)
    y0 = sy(0)
    eje_idx = _rotulos_eje(n, nh)
    for i, (yr, v, is_hist) in enumerate(pts):
        x = L + slot * i + (slot - bw) / 2
        col = colores["serie_real"] if is_hist else colores["serie_estimada"]
        out.append(f'<path d="{_bar_path(x, y0, bw, y0 - sy(v))}" fill="{col}"><title>{yr}: {_fmt(v, kind)}</title></path>')
        if i in eje_idx:
            out.append(f'<text x="{x + bw / 2:.1f}" y="{H - B + 14}" font-size="9" fill="#666666" text-anchor="middle">{yr}</text>')
        if i in etiquetas:
            ty, txt = etiquetas[i]
            out.append(f'<text x="{x + bw / 2:.1f}" y="{ty:.1f}" font-size="9" fill="#191919" text-anchor="middle" '
                       f'style="font-variant-numeric:tabular-nums">{txt}</text>')
    out.append(f'<line x1="{L}" x2="{W - R}" y1="{y0:.1f}" y2="{y0:.1f}" stroke="#c2c2c2" stroke-width="1"/>')
    out.append("</svg>")
    return "".join(out)


def linea_ratio(titulo: str, years: list[str], values: list, n_hist: int, color: str, kind: str = "pct") -> str:
    """Una serie: tramo reportado continuo y tramo estimado punteado (misma serie, misma escala).

    Eje con marcas bonitas (paso 1-2-2.5-5 x 10^k, espaciado uniforme). La cifra de un punto va arriba, salvo en un
    valle (punto por debajo de sus dos vecinos), donde va abajo para no cruzarse con la línea.
    """
    pts = [(i, y, v) for i, (y, v) in enumerate(zip(years, values)) if v is not None]
    if len(pts) < 2:
        return ""
    W, H, L, R, T, B = 560, 190, 44, 12, 32, 30
    vals = [v for _, _, v in pts]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.03   # holgura mínima; el espacio de las cifras lo asegura el ciclo de abajo
    paso, marcas = _marcas(lo - pad, hi + pad, 4, kind)
    ph = H - T - B
    n = len(years)
    last_i = pts[-1][0]
    rotular = [k for k, (i, _, _) in enumerate(pts) if i in (n_hist - 1, last_i)]

    def abajo(k: int) -> bool:
        vec = [pts[j][2] for j in (k - 1, k + 1) if 0 <= j < len(pts)]
        return bool(vec) and all(pts[k][2] < u for u in vec)   # valle estricto

    for intento in range(5):
        vlo, vhi = marcas[0], marcas[-1]
        sy = lambda v, vlo=vlo, vhi=vhi: T + ph * (vhi - v) / (vhi - vlo)  # noqa: E731
        crece_abajo = any(abajo(k) and sy(pts[k][2]) + 15 > H - B - 2 for k in rotular)
        crece_arriba = any(not abajo(k) and sy(pts[k][2]) - 15 < 20 for k in rotular)
        if not (crece_abajo or crece_arriba) or intento == 4:
            break
        marcas = ([round(marcas[0] - paso, 12)] if crece_abajo else []) + marcas + \
                 ([round(marcas[-1] + paso, 12)] if crece_arriba else [])
    L = max(L, int(10 + 5.6 * max(len(_fmt_marca(v, paso, kind)) for v in marcas)))
    sx = lambda i: L + (W - L - R) * (i + 0.5) / n  # noqa: E731
    hay_rep = any(i < n_hist for i, _, _ in pts)
    hay_est = any(i >= n_hist for i, _, _ in pts)
    items = [(lab, f'<line x1="0" x2="18" y1="10" y2="10" stroke="{color}" stroke-width="2"{dash}/>')
             for lab, dash, hay in (("Reportado", "", hay_rep), ("Estimado", ' stroke-dasharray="4 3"', hay_est)) if hay]
    out = [_svg(W, H, titulo),
           f'<text x="0" y="14" font-size="12" font-weight="600" fill="#191919">{_texto(titulo)}</text>',
           _leyenda(W, items)]
    out += _eje_y(marcas, paso, kind, sy, L, W, R)
    hist = [(sx(i), sy(v)) for i, _, v in pts if i < n_hist]
    est = [(sx(i), sy(v)) for i, _, v in pts if i >= n_hist - 1]
    poly = lambda ps: " ".join(f"{x:.1f},{y:.1f}" for x, y in ps)  # noqa: E731
    if len(hist) >= 2:
        out.append(f'<polyline points="{poly(hist)}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>')
    if len(est) >= 2:
        out.append(f'<polyline points="{poly(est)}" fill="none" stroke="{color}" stroke-width="2" stroke-dasharray="4 3" stroke-linejoin="round"/>')
    eje_idx = _rotulos_eje(n, n_hist)
    for k, (i, y, v) in enumerate(pts):
        cx, cy = sx(i), sy(v)
        out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{color}" stroke="#ffffff" stroke-width="2"><title>{y}: {_fmt(v, kind)}</title></circle>')
        if i in eje_idx:
            out.append(f'<text x="{cx:.1f}" y="{H - B + 14}" font-size="9" fill="#666666" text-anchor="middle">{y}</text>')
        if k in rotular:
            ty = cy + 15 if abajo(k) else cy - 8
            out.append(f'<text x="{cx:.1f}" y="{ty:.1f}" font-size="9" fill="#191919" text-anchor="middle" '
                       f'style="font-variant-numeric:tabular-nums">{_fmt(v, kind)}</text>')
    out.append("</svg>")
    return "".join(out)


def valuacion_metodos(metodos: dict, pesos: dict, precio: float, po: float, moneda: str, color: str,
                      unidad: str = "acción", distribucion: bool = False,
                      etiqueta_precio: str = "Precio actual", etiquetas: dict | None = None) -> str:
    """Precio objetivo por método (barras horizontales) con referencia del precio actual.

    `etiquetas` (opcional, del encabezado `etiquetas_metodos` del reporte) reemplaza el nombre de un método cuando el
    modelo lo usa como vehículo de otra cosa (p. ej. `pe` para un escenario ponderado).
    """
    nombres = {"dcf": "DCF (FCFF)", "ev_ebitda": "VE/EBITDA objetivo", "pe": "P/U objetivo",
               "residual_income": "Ingreso residual", "pbv": "P/VL justificado", "ddm": "Descuento de distribuciones",
               "nav": "NAV (cap rate)", "affo_yield": "Rendimiento AFFO", "dividend_yield": "Rendimiento por distribución" if distribucion else "Rendimiento por dividendo"}
    nombres.update({str(k): str(v) for k, v in (etiquetas or {}).items()})
    rows = [(f"{nombres.get(k, k)} ({pesos.get(k, 0):.0%})", v) for k, v in metodos.items()]
    rows.append(("Precio objetivo ponderado", po))
    W, rh, L, R, T = 560, 26, 170, 60, 34
    H = T + rh * len(rows) + 26
    top = max([v for _, v in rows] + [precio]) * 1.08
    raw = top / 5
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    vmax = math.ceil(top / step) * step
    sx = lambda v: L + (W - L - R) * v / vmax  # noqa: E731
    xp = sx(precio)
    out = [_svg(W, H, "Precio objetivo por método"),
           f'<text x="0" y="14" font-size="12" font-weight="600" fill="#191919">Precio objetivo a 12 meses por método ({escape(moneda)} por {escape(unidad)})</text>']
    for k in range(round(vmax / step) + 1):   # marcas por índice: sin deriva de punto flotante
        t = round(k * step, 12)
        x = sx(t)
        out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{T - 6}" y2="{H - 22}" stroke="#e7e7e7" stroke-width="1"/>'
                   f'<text x="{x:.1f}" y="{H - 8}" font-size="9" fill="#666666" text-anchor="middle" '
                   f'style="font-variant-numeric:tabular-nums">{_fmt_marca(t, step, "num")}</text>')
    for i, (lab, v) in enumerate(rows):
        y = T + i * rh
        last = i == len(rows) - 1
        out.append(f'<text x="{L - 8}" y="{y + 14}" font-size="9.5" fill="#191919" text-anchor="end" '
                   f'font-weight="{600 if last else 400}">{_texto(lab)}</text>')
        neg = v < 0   # el eje empieza en 0: un valor negativo no tiene barra y su cifra se rotula junto al eje
        if not neg:
            out.append(f'<path d="{_hbar_path(L, y + 4, max(sx(v) - L, 0.5), 14)}" fill="{"#0e3d7e" if last else color}">'
                       f'<title>{_texto(lab)}: {_menos(f"{v:,.2f}")}</title></path>')
        x_lab = sx(max(v, 0)) + 5
        if x_lab - 4 <= xp <= x_lab + 40:   # la etiqueta chocaría con la línea del precio: la paso al otro lado
            x_lab = max(sx(max(v, 0)), xp) + 5
        txt = _menos(f"{v:,.2f}") + (" (negativo, fuera de escala)" if neg else "")
        out.append(f'<text x="{x_lab:.1f}" y="{y + 15}" font-size="9.5" fill="#191919" '
                   f'style="font-variant-numeric:tabular-nums">{txt}</text>')
    out.append(f'<line x1="{xp:.1f}" x2="{xp:.1f}" y1="{T - 6}" y2="{H - 22}" stroke="#191919" stroke-width="1.5" stroke-dasharray="3 3"/>'
               f'<text x="{xp + 4:.1f}" y="{T - 8}" font-size="9" fill="#191919">{_texto(etiqueta_precio)} {_menos(f"{precio:,.2f}")}</text>')
    out.append("</svg>")
    return "".join(out)


def _mix(c1: str, c2: str, t: float) -> str:
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def _lum(c: str) -> float:
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def tabla_sensibilidad(sens: dict, precio: float, colores: dict, moneda: str, unidad: str = "acción") -> str:
    """Tabla de sensibilidad con escala divergente centrada en el precio actual (gris = en línea con el precio)."""
    if not sens:
        return ""
    rows = [f'<table class="sens"><caption>Valor por {escape(unidad)} hoy ({escape(moneda)}): {escape(sens["row_label"])} (filas) '
            f'frente a {escape(sens["col_label"])} (columnas). Azul: por arriba del precio actual ({_menos(f"{precio:,.2f}")}); rojo: por debajo.</caption>',
            "<thead><tr><th></th>" + "".join(f"<th>{fmt_pct(c, '−')}</th>" for c in sens["cols"]) + "</tr></thead><tbody>"]
    for rv, vals in zip(sens["rows"], sens["values"]):
        cells = []
        for v in vals:
            if v is None:
                cells.append('<td class="na">n.a.</td>')
                continue
            d = max(-1.0, min(1.0, (v / precio - 1) / 0.30))
            pole = colores["divergente_alto"] if d >= 0 else colores["divergente_bajo"]
            bg = _mix(colores["divergente_neutro"], pole, abs(d) * 0.85)
            ink = "#ffffff" if _lum(bg) < 0.30 else "#191919"
            cells.append(f'<td style="background:{bg};color:{ink}">{_menos(f"{v:,.2f}")}</td>')
        rows.append(f"<tr><th>{fmt_pct(rv, '−')}</th>{''.join(cells)}</tr>")
    rows.append("</tbody></table>")
    return "".join(rows)
