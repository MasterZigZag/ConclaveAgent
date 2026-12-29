"""Formato mínimo de `notas.md`: el reporte de cada emisora, con las mismas secciones en todas las casas.

Obliga solo en las rondas que lo dicen en su `ronda.yaml` (`formato_notas: 1`). Se revisa que cada sección exista y tenga contenido, y
que la recomendación, el precio objetivo y el rendimiento escritos sean los del modelo. No se mide la calidad ni se pide un largo.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

FORMATO = 1
MAX_NOTAS = 400_000
BASE = Path(__file__).with_name("notas_base.md")
SECCIONES = ("Recomendación y precio objetivo", "Tesis", "Estimados", "Supuestos clave", "Costo de capital", "Valuación", "Riesgos",
             "Qué cambiaría la opinión", "Datos pendientes")
CORTAS = (SECCIONES[0], SECCIONES[-1])          # basta una línea; en datos pendientes, «Ninguno»
RATINGS = ("COMPRA", "MANTENER", "VENTA")
NUMERO = re.compile(r"(\(?)(?<![\d.,])([-+]?)(\d[\d,]*(?:\.\d+)?)(?!\d)\s?(%?)(\)?)(?!\s*mes)")
LIMPIO = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2212\uff0d"} | {"*": " ", "_": " "})


def _plano(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).lower()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in t if not unicodedata.combining(ch)).split())


PLANAS = {s: _plano(s) for s in SECCIONES}


def _sin_comentarios(t: str) -> str:
    out, i = [], 0
    while (a := t.find("<!--", i)) >= 0:
        out.append(t[i:a])
        b = t.find("-->", a + 4)
        if b < 0:
            return "".join(out)
        i = b + 3
    return "".join(out) + t[i:]


def secciones(texto: str) -> dict[str, str]:
    """{sección del formato: contenido}. Acepta numeración («## 2. Tesis») y títulos más largos («## Supuestos clave y su porqué»)."""
    out, actual, codigo = {}, None, False
    for linea in _sin_comentarios(texto).splitlines():
        if linea.lstrip().startswith("```"):
            codigo = not codigo
        m = None if codigo else re.match(r"#{1,2}\s+(\S.*)", linea)
        if m:
            titulo = re.sub(r"^\d+ ", "", _plano(m[1]))
            actual = next((s for s in SECCIONES if titulo == PLANAS[s] or titulo.startswith(PLANAS[s] + " ")), None) if linea.startswith("## ") else None
            if actual:
                out.setdefault(actual, [])
        elif actual:
            out[actual].append(linea)
    return {s: "\n".join(v) for s, v in out.items()}


def _cifras(t: str) -> tuple[list[float], list[float]]:
    """(cantidades, porcentajes) escritos en `t`, sin contar plazos («12 meses»). «(11.5%)» es negativo."""
    cantidades, porcentajes = [], []
    for abre, signo, n, pct, cierra in NUMERO.findall(t):
        v = float(n.replace(",", "")) * (-1 if signo == "-" or (abre and cierra and pct and not signo) else 1)
        (porcentajes if pct else cantidades).append(v)
    return cantidades, porcentajes


def problemas(ruta: Path, resumen: dict | None, formato=FORMATO) -> list[str]:
    """Lo que le falta a `notas.md` para cumplir el formato de la ronda. `resumen`: el del modelo, o None si no corre."""
    if formato != FORMATO:
        return [f"la ronda pide el formato de notas {str(formato)[:20]!r} y tu casa tiene el {FORMATO}: actualiza las herramientas de Conclave"]
    try:
        with ruta.open("rb") as f:
            crudo = f.read(MAX_NOTAS + 1)
    except OSError:
        return ["notas.md no se puede leer"]
    if len(crudo) > MAX_NOTAS:
        return [f"notas.md pasa de {MAX_NOTAS // 1000} KB: deja el reporte y mueve los anexos a otro archivo"]
    sec, out = secciones(crudo.decode("utf-8", "replace")), []
    faltan = [s for s in SECCIONES if s not in sec]
    if faltan:
        out.append("notas.md: faltan secciones (títulos con «## »): " + "; ".join(faltan))
    vacias = [s for s in SECCIONES if s in sec and sum(map(str.isalnum, sec[s])) < (4 if s in CORTAS else 60)]
    if vacias:
        out.append("notas.md: secciones sin contenido: " + "; ".join(vacias))
    primera = SECCIONES[0]
    if resumen and primera in sec and primera not in vacias:
        t = sec[primera].translate(LIMPIO)
        cantidades, porcentajes = _cifras(t)
        po, rend = resumen["target_price"], resumen["expected_total_return"] * 100
        dicha = re.search(rf"\b({'|'.join(RATINGS)})\b", t)
        if not dicha or dicha[1] != resumen["rating"]:
            out.append(f"notas.md, «{primera}»: la primera recomendación escrita debe ser la del modelo, {resumen['rating']} (en mayúsculas)")
        if not any(abs(n - po) < 0.0051 for n in cantidades):
            out.append(f"notas.md, «{primera}»: no trae el precio objetivo del modelo, {po:,.2f}")
        if not any(abs(n - rend) < 0.051 for n in porcentajes):
            out.append(f"notas.md, «{primera}»: no trae el rendimiento total esperado del modelo, {rend:.1f}%")
    return out
