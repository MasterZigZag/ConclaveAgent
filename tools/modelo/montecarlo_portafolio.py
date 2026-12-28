"""Riesgo del portafolio modelo y del IPC como simulación conjunta (python -m tools.modelo montecarlo-portafolio).

Insumos:
- `output/montecarlo.json` de cada emisora con peso: vector `po_simulados` por índice de simulación. Como los choques
  comunes de la simulación i son los mismos para toda la cobertura (`montecarlo.sorteo_comun`), la simulación i es un
  mismo estado del mundo y los RTE de las emisoras se pueden sumar con sus pesos.
- Pesos del portafolio modelo y del IPC: `portafolio_modelo` de `research/estrategia/vistas_sectoriales.yaml` (`peso`
  y `peso_ipc`, en fracción). Los miembros del IPC con peso cero en el portafolio no aparecen en esa lista; si los
  `peso_ipc` suman menos de 1, los faltantes salen del archivo de tenencias del NAFTRAC de la misma fecha
  (`fuentes/<fecha_corte_mercado>_NAFTRAC_holdings_blackrock.csv`, normalizado sin efectivo), que es la fuente que
  declara el propio archivo de vistas. Sin ese archivo se renormaliza y se avisa.
- Precio y dividendo NTM de `research/tablero.json` (deben coincidir con el precio y el PO base de cada simulación).

Por simulación i: RTE_e = PO_e,i / precio_e − 1 + rendimiento por dividendo NTM_e; RTE del portafolio = Σ peso × RTE_e;
del IPC = Σ peso_ipc × RTE_e; activo = portafolio − IPC. Una simulación en la que alguna emisora con peso quedó en
`null` (rechazada con esos choques comunes) se excluye y se reporta.

Fracción de la varianza que explican los choques comunes: R² ajustado de la regresión del RTE simulado sobre los z de
los choques comunes (lineales, cuadráticos e interacciones; capta la convexidad ante Ke y g). El resto es
idiosincrático. Por factor se reporta el R² de la regresión sobre ese factor solo (lineal + cuadrático).
"""
from __future__ import annotations

import csv
import datetime as dt
import itertools
import json
import math
from pathlib import Path

from .core import REPO_ROOT, ModelError, load_yaml
from .montecarlo import CHOQUES_COMUNES, PREFIJO_COMMODITY, _percentil, etiqueta, sorteo_comun

COVERAGE = REPO_ROOT / "research" / "cobertura"
PESOS_DEFAULT = REPO_ROOT / "research" / "estrategia" / "vistas_sectoriales.yaml"
TABLERO_DEFAULT = REPO_ROOT / "research" / "tablero.json"
SALIDA_DEFAULT = REPO_ROOT / "research" / "estrategia" / "montecarlo_portafolio.json"
PCTS = (5, 10, 50, 90, 95)
# ticker del NAFTRAC -> ticker de la casa cuando el prefijo no basta
ALIAS_NAFTRAC = {"PE&OLES": "PEOLES"}


# --------------------------------------------------------------------------- pesos
def _ticker_naftrac(t: str, conocidos: set[str]) -> str | None:
    t = t.strip().strip('"')
    for k, v in ALIAS_NAFTRAC.items():
        if t.startswith(k):
            return v
    cands = [c for c in conocidos if t.startswith(c)]
    return max(cands, key=len) if cands else None


def _pesos_naftrac(path: Path, conocidos: set[str]) -> dict[str, float]:
    """Pesos del NAFTRAC normalizados sin efectivo, con los tickers de la casa."""
    filas = list(csv.reader(path.read_text(encoding="utf-8-sig").splitlines()))
    i0 = next(i for i, f in enumerate(filas) if f and f[0].strip() == "Ticker")
    cab = filas[i0]
    iw, ic = cab.index("Weight (%)"), cab.index("Asset Class")
    out: dict[str, float] = {}
    for f in filas[i0 + 1:]:
        if len(f) <= iw or f[ic].strip() != "Renta Variable":
            continue
        tk = _ticker_naftrac(f[0], conocidos)
        if tk is None:
            raise ModelError(f"{path.name}: no se reconoce el ticker '{f[0]}' en la cobertura")
        out[tk] = out.get(tk, 0.0) + float(f[iw].replace(",", ""))
    tot = sum(out.values())
    return {k: v / tot for k, v in out.items()}


def cargar_pesos(path: Path, conocidos: set[str]) -> tuple[dict[str, float], dict[str, float], dict]:
    if not path.exists():
        raise ModelError(f"{path}: no existe; el strategist lo crea al publicar su vista (portafolio_modelo)")
    v = load_yaml(path)
    pm = v.get("portafolio_modelo")
    if not isinstance(pm, list) or not pm:
        raise ModelError(f"{path}: falta la lista 'portafolio_modelo' con {{ticker, peso, peso_ipc}}")
    port = {x["ticker"]: float(x.get("peso") or 0.0) for x in pm}
    ipc = {x["ticker"]: float(x.get("peso_ipc") or 0.0) for x in pm}
    info = {"archivo": str(path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path),
            "fecha": str(v.get("fecha") or ""), "estado": v.get("estado"),
            "suma_peso": sum(port.values()), "suma_peso_ipc_lista": sum(ipc.values())}
    if abs(info["suma_peso"] - 1) > 0.005:
        raise ModelError(f"{path}: los pesos del portafolio modelo suman {info['suma_peso']:.4f}, no 1")
    if info["suma_peso_ipc_lista"] < 0.995:
        fecha = str(v.get("fecha_corte_mercado") or "")[:10]
        csv_path = path.parent / "fuentes" / f"{fecha}_NAFTRAC_holdings_blackrock.csv"
        if csv_path.exists():
            naf = _pesos_naftrac(csv_path, conocidos)
            faltan = {k: w for k, w in naf.items() if k not in ipc}
            ipc.update(faltan)
            info["ipc_completado_con"] = str(csv_path.relative_to(REPO_ROOT) if csv_path.is_relative_to(REPO_ROOT)
                                             else csv_path)
            info["ipc_agregados"] = {k: round(w, 4) for k, w in sorted(faltan.items(), key=lambda x: -x[1])}
            dif = max((abs(naf[k] - ipc[k]) for k in ipc if k in naf), default=0.0)
            info["dif_max_vs_naftrac"] = round(dif, 5)
        else:
            info["aviso"] = (f"peso_ipc suma {info['suma_peso_ipc_lista']:.4f} y no está {csv_path.name}: "
                             "se renormaliza la lista")
    tot = sum(ipc.values())
    ipc = {k: w / tot for k, w in ipc.items()}
    info["suma_peso_ipc"] = 1.0
    return port, ipc, info


# --------------------------------------------------------------------------- regresión (sin numpy)
def _resolver(a: list[list[float]], b: list[float]) -> list[float]:
    """Gauss-Jordan con pivoteo parcial; columnas casi singulares quedan en cero."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    escala = max((abs(m[i][i]) for i in range(n)), default=1.0) or 1.0
    piv_cols = []
    r = 0
    for c in range(n):
        p = max(range(r, n), key=lambda i: abs(m[i][c]), default=None)
        if p is None or abs(m[p][c]) < 1e-10 * escala:
            continue
        m[r], m[p] = m[p], m[r]
        pv = m[r][c]
        m[r] = [x / pv for x in m[r]]
        for i in range(n):
            if i != r and m[i][c]:
                f = m[i][c]
                m[i] = [x - f * y for x, y in zip(m[i], m[r])]
        piv_cols.append(c)
        r += 1
    x = [0.0] * n
    for i, c in enumerate(piv_cols):
        x[c] = m[i][n]
    return x


def r2_ajustado(y: list[float], cols: list[list[float]]) -> float:
    """R² ajustado de la regresión de y sobre las columnas dadas (más constante)."""
    n, k = len(y), len(cols)
    if n <= k + 1:
        return float("nan")
    X = [[1.0] * n] + cols
    xtx = [[sum(a * b for a, b in zip(X[i], X[j])) for j in range(k + 1)] for i in range(k + 1)]
    xty = [sum(a * b for a, b in zip(X[i], y)) for i in range(k + 1)]
    beta = _resolver(xtx, xty)
    my = sum(y) / n
    sst = sum((v - my) ** 2 for v in y)
    if not sst:
        return 0.0
    ssr = sum((v - sum(bj * X[j][t] for j, bj in enumerate(beta))) ** 2 for t, v in enumerate(y))
    r2 = 1 - ssr / sst
    return 1 - (1 - r2) * (n - 1) / (n - k - 1)


def _columnas(zs: dict[str, list[float]], interacciones: bool = True) -> list[list[float]]:
    ks = list(zs)
    cols = [zs[k] for k in ks] + [[v * v for v in zs[k]] for k in ks]
    if interacciones:
        cols += [[a * b for a, b in zip(zs[i], zs[j])] for i, j in itertools.combinations(ks, 2)]
    return cols


# --------------------------------------------------------------------------- simulación conjunta
def _stats(xs: list[float], base: float | None = None) -> dict:
    o = sorted(xs)
    n = len(xs)
    media = sum(xs) / n
    desv = math.sqrt(sum((x - media) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    out = {"base": base, "media": media, "desviacion": desv}
    out.update({f"p{q}": _percentil(o, q) for q in PCTS})
    return out


def _ruta_mc(tk: str) -> Path:
    rutas = sorted(COVERAGE.glob(f"*/{tk}/output/montecarlo.json"))
    if not rutas:
        raise ModelError(f"{tk}: no hay output/montecarlo.json (corre `python -m tools.modelo correr-todo`)")
    return rutas[0]


def calcular(pesos_path: Path = PESOS_DEFAULT, tablero_path: Path = TABLERO_DEFAULT,
             cargar_mc=None) -> dict:
    """Simulación conjunta del portafolio modelo, del IPC y del activo. `cargar_mc(ticker) -> dict` para pruebas."""
    if not Path(tablero_path).exists():
        raise ModelError(f"{tablero_path}: no existe; corre `python -m tools.modelo tablero`")
    tablero = {r["ticker"]: r for r in json.loads(Path(tablero_path).read_text(encoding="utf-8"))}
    port, ipc, info = cargar_pesos(Path(pesos_path), set(tablero))
    tks = sorted({k for k, w in port.items() if w} | {k for k, w in ipc.items() if w})
    faltan = [t for t in tks if t not in tablero]
    if faltan:
        raise ModelError(f"Emisoras con peso sin fila en el tablero: {faltan}")
    cargar_mc = cargar_mc or (lambda t: json.loads(_ruta_mc(t).read_text(encoding="utf-8")))
    mcs = {t: cargar_mc(t) for t in tks}

    monedas = {m.get("moneda", "MXN") for m in mcs.values()}
    if len(monedas) > 1:
        raise ModelError(f"El portafolio mezcla precios en {', '.join(sorted(monedas))}: sus rendimientos no se pueden sumar sin tipo de cambio")

    # consistencia: simulación conjunta, misma semilla, mismo número de índices y mismos comunes; al día con el tablero
    viejas = [t for t, m in mcs.items() if not m.get("conjunta") or "po_simulados" not in m]
    if viejas:
        raise ModelError(f"Montecarlo sin simulación conjunta (versión anterior del motor): {viejas}. "
                         "Corre `python -m tools.modelo correr-todo`")
    firma = {(m["semilla_comun"], m["simulaciones_indice"], tuple(m["choques_comunes"])) for m in mcs.values()}
    if len(firma) != 1:
        raise ModelError(f"Las simulaciones no comparten semilla común, número de simulaciones o choques comunes: {firma}")
    semilla, n, comunes = next(iter(firma))
    desfasadas = [t for t, m in mcs.items()
                  if round(m["po_base"], 2) != round(tablero[t]["target_price"], 2)
                  or round(m["precio"], 4) != round(tablero[t]["price"], 4)]
    if desfasadas:
        raise ModelError(f"Montecarlo desfasado contra el tablero (PO base o precio): {desfasadas}. "
                         "Corre `correr-todo` y `tablero`")

    dy = {t: tablero[t].get("dividend_yield_ntm") or 0.0 for t in tks}
    precio = {t: tablero[t]["price"] for t in tks}
    validos, excl_por = [], {}
    for i in range(n):
        nulos = [t for t in tks if mcs[t]["po_simulados"][i] is None]
        for t in nulos:
            excl_por[t] = excl_por.get(t, 0) + 1
        if not nulos:
            validos.append(i)
    if len(validos) < 10:
        raise ModelError(f"Solo {len(validos)} simulaciones válidas para todas las emisoras con peso")

    def rte(t: str, i: int) -> float:
        return mcs[t]["po_simulados"][i] / precio[t] - 1 + dy[t]

    def pot(t: str, i: int) -> float:
        return mcs[t]["po_simulados"][i] / precio[t] - 1

    r_port = [sum(w * rte(t, i) for t, w in port.items() if w) for i in validos]
    r_ipc = [sum(w * rte(t, i) for t, w in ipc.items() if w) for i in validos]
    p_ipc = [sum(w * pot(t, i) for t, w in ipc.items() if w) for i in validos]
    act = [a - b for a, b in zip(r_port, r_ipc)]
    base_rte = {t: tablero[t]["expected_total_return"] for t in tks}
    b_port = sum(w * base_rte[t] for t, w in port.items() if w)
    b_ipc = sum(w * base_rte[t] for t, w in ipc.items() if w)
    b_pot = sum(w * tablero[t]["upside"] for t, w in ipc.items() if w)

    # choques comunes de cada simulación válida (se regeneran: son deterministas en semilla + i)
    coms = [c[len(PREFIJO_COMMODITY):] for c in comunes if c.startswith(PREFIJO_COMMODITY)]
    zs_full = [sorteo_comun(semilla, i, coms) for i in validos]
    claves = [c for c in comunes if c in CHOQUES_COMUNES or c.startswith(PREFIJO_COMMODITY)]
    # solo los comunes que mueven a alguna emisora con peso (p. ej. el cap rate sin FIBRAs no entra)
    usados = [c for c in claves if any(c in {m["choque"] for m in mcs[t]["motores"]} for t in tks)]
    zs = {c: [z[c] for z in zs_full] for c in usados}
    cols = _columnas(zs)

    def descomp(y: list[float]) -> dict:
        r2 = r2_ajustado(y, cols)
        por = {c: max(0.0, r2_ajustado(y, _columnas({c: zs[c]}, interacciones=False))) for c in usados}
        return {"fraccion_varianza_comunes": max(0.0, r2),
                "r2_por_factor": [{"choque": c, "etiqueta": etiqueta(c), "r2": round(v, 4)}
                                  for c, v in sorted(por.items(), key=lambda x: -x[1])]}

    ipc_cfg = (load_yaml(Path(pesos_path)).get("ipc_objetivo") or {})
    nivel0 = (ipc_cfg.get("base") or {}).get("nivel")
    nv = len(validos)
    out = {
        "generado": dt.datetime.now().isoformat(timespec="seconds"),
        "pesos": info, "tablero": str(Path(tablero_path).relative_to(REPO_ROOT)
                                      if Path(tablero_path).is_relative_to(REPO_ROOT) else tablero_path),
        "emisoras": len(tks), "semilla_comun": semilla, "choques_comunes": list(comunes),
        "simulaciones_indice": n, "simulaciones_validas": nv, "excluidas": n - nv,
        "excluidas_por_emisora": dict(sorted(excl_por.items(), key=lambda x: -x[1])),
        "rte_portafolio": _stats(r_port, b_port),
        "rte_ipc": _stats(r_ipc, b_ipc),
        "activo": _stats(act, b_port - b_ipc),
        "potencial_precio_ipc": _stats(p_ipc, b_pot),
        "prob_portafolio_supera_ipc": sum(1 for x in act if x > 0) / nv,
        "prob_rte_ipc_positivo": sum(1 for x in r_ipc if x > 0) / nv,
        "prob_rte_portafolio_negativo": sum(1 for x in r_port if x < 0) / nv,
        "varianza_comun": {"portafolio": descomp(r_port), "ipc": descomp(r_ipc), "activo": descomp(act)},
        "metodo_varianza": "R² ajustado del RTE simulado sobre los z comunes (lineales, cuadráticos e interacciones); "
                           "por factor, R² ajustado con ese factor solo (lineal + cuadrático)",
    }
    if nivel0:
        out["nivel_ipc"] = {"base_actual": nivel0, **{k: (nivel0 * (1 + v) if isinstance(v, float) else v)
                                                       for k, v in out["potencial_precio_ipc"].items()
                                                       if k != "desviacion"}}
    return out


def escribir(res: dict, path: Path = SALIDA_DEFAULT) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def resumen_texto(res: dict) -> str:
    pc = lambda v: f"{v:+.1%}"  # noqa: E731
    lin = [f"Simulación conjunta: {res['emisoras']} emisoras con peso, {res['simulaciones_validas']:,} de "
           f"{res['simulaciones_indice']:,} simulaciones válidas ({res['excluidas']} excluidas por PO nulo)"]
    if res["excluidas_por_emisora"]:
        lin.append("  Nulos por emisora: " + ", ".join(f"{k} {v}" for k, v in res["excluidas_por_emisora"].items()))
    for k, nom in (("rte_portafolio", "RTE portafolio"), ("rte_ipc", "RTE IPC"), ("activo", "Activo (pp)"),
                   ("potencial_precio_ipc", "Potencial precio IPC")):
        s = res[k]
        lin.append(f"  {nom:<22} base {pc(s['base'])} | media {pc(s['media'])} | σ {s['desviacion']:.1%} | "
                   + " | ".join(f"P{q} {pc(s[f'p{q}'])}" for q in PCTS))
    if "nivel_ipc" in res:
        nv = res["nivel_ipc"]
        lin.append("  Nivel IPC a 12m        " + " | ".join(f"P{q} {nv[f'p{q}']:,.0f}" for q in PCTS))
    lin.append(f"  P(RTE portafolio > RTE IPC) {res['prob_portafolio_supera_ipc']:.1%} | P(RTE IPC > 0) "
               f"{res['prob_rte_ipc_positivo']:.1%} | P(RTE portafolio < 0) {res['prob_rte_portafolio_negativo']:.1%}")
    for k in ("portafolio", "ipc", "activo"):
        v = res["varianza_comun"][k]
        lin.append(f"  Varianza explicada por choques comunes ({k}): {v['fraccion_varianza_comunes']:.0%} ("
                   + ", ".join(f"{f['etiqueta']} {f['r2']:.0%}" for f in v["r2_por_factor"][:4]) + ")")
    return "\n".join(lin)
