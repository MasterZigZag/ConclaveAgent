"""Simulación Montecarlo del precio objetivo (PO a 12 meses), conjunta para toda la cobertura.

Cada simulación sortea un juego de choques sobre los supuestos del `modelo.yaml` y vuelve a correr el modelo COMPLETO
con el motor (proyección, balance, todos los métodos de valuación y su ponderación). La distribución resultante del PO
mide qué tan sensible es la conclusión a los supuestos que más pesan; no sustituye al escenario base, que sigue siendo
el PO publicado (el Montecarlo nunca toca el escenario base).

Choques (parámetros de la casa en `research/config.yaml`, bloque `montecarlo`; metodología en
docs/metodologia_valuacion.md, sección Montecarlo):
- **Comunes** (los mismos para TODAS las emisoras en la simulación i): costo de capital (vía la prima específica del
  Ke, que también mueve el WACC), crecimiento terminal, re-rating de múltiplos/rendimientos objetivo (lognormal), cap
  rate (FIBRAs), USDMXN a 12 meses (emisoras que reportan en USD) y un factor lognormal por commodity
  (`montecarlo.commodities`). Se sortean con un generador común sembrado con `semilla de la casa + i`
  (`sorteo_comun`); cada commodity con su propio generador (`semilla:i:nombre`), para que agregar uno a la config no
  cambie los demás. Así, la simulación i es un mismo "estado del mundo" para toda la cobertura y el riesgo del
  portafolio y del IPC se puede medir como simulación conjunta (`montecarlo_portafolio.py`).
- **Idiosincráticos** (generador propio de la emisora, `semilla + crc32(ticker)`):
  corporativo: crecimiento de ingresos, margen EBITDA (σ por sector: `corporativo.margen_ebitda_rel_por_sector`,
  calibrado con `python -m tools.modelo sigma-margenes`; si el sector no está, `margen_ebitda_rel`) y capex/ingresos;
  banco: crecimiento de cartera (con captación y comisiones), MIN, costo de riesgo y eficiencia;
  FIBRA: ocupación, crecimiento de la renta por m² y margen NOI.
Cada choque es UNO por simulación y se aplica a todos los años proyectados (incertidumbre sobre el nivel del
escenario, que es lo que mueve la valuación). Los choques son independientes entre sí. Solo se chocan supuestos
capturados en el modelo.

Bloque opcional `montecarlo` del `modelo.yaml` (lo valida `bloque_modelo`; claves desconocidas = error):
- `sin_rerating: [pe, ...]`: métodos a los que NO se aplica el re-rating común, porque su múltiplo es el vehículo de un
  valor ponderado por escenarios discretos (p. ej. los desenlaces de una fusión o de un cambio regulatorio) y no un múltiplo de
  mercado. Método -> múltiplo: pe -> pe_target, ev_ebitda -> ev_ebitda_target, dividend_yield ->
  dividend_yield_target, affo_yield -> affo_yield_target.
- `commodities: [{nombre, elasticidad_ingresos, elasticidad_ebitda}]` (solo corporativos): con el factor común f_c
  (media 1, σ de `montecarlo.commodities.<nombre>.sigma_rel`), el NIVEL de ingresos de los años proyectados se
  multiplica por f_c^elasticidad_ingresos (ajustando el crecimiento del primer año; los demás conservan su tasa) y el
  EBITDA por f_c^elasticidad_ebitda, vía el margen: margen × f_c^(e_ebitda − e_ingresos), con tope [0, 0.95]. El año
  de la fecha del precio solo recibe el choque en la fracción del año posterior a esa fecha (lo transcurrido ya está
  observado). Un commodity sin σ en la config es error de validación.

Rechazos: si el motor rechaza la simulación i de una emisora (p. ej. WACC − g < mínimo de la casa), se re-sortean SOLO
los idiosincráticos, hasta `intentos_idiosincraticos` veces; los comunes de la simulación i nunca cambian para una
emisora sola (rompería la simulación conjunta). Si la corrida con solo los choques comunes (idiosincráticos en cero)
también se rechaza, el rechazo lo causan los comunes y re-sortear no sirve: se registra de inmediato. Una simulación
que sigue rechazada queda como `null` en `po_simulados` y se cuenta en `descartadas_conjuntas`; las estadísticas de
la emisora usan solo las válidas (la distribución condicional a que el modelo sea admisible, como antes).
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import random
import statistics
import zlib
from pathlib import Path

from . import run_model
from .core import MIN_PROJECTION_YEARS, ModelError, as_date, load_config, load_yaml, fx_rates, fy_de, mes_cierre, num, remaining_fraction

PERCENTILES = (5, 10, 25, 50, 75, 90, 95)
DEFAULTS = {
    "simulaciones": 2000, "semilla": 20261208, "bins": 36, "intentos_idiosincraticos": 20,
    "costo_capital_pb": 100, "crecimiento_terminal_pb": 50, "multiplos_rel": 0.15, "cap_rate_pb": 50,
    "fx_12m_rel": 0.08,
    "commodities": {},
    "corporativo": {"crecimiento_ingresos_pb": 200, "margen_ebitda_rel": 0.08, "capex_rel": 0.10,
                    "margen_ebitda_rel_por_sector": {}},
    "banco": {"crecimiento_cartera_pb": 200, "min_rel": 0.05, "costo_riesgo_rel": 0.20, "costo_riesgo_max_pb": 150,
              "eficiencia_rel": 0.04},
    "fibra": {"ocupacion_pb": 150, "crecimiento_renta_pb": 150, "margen_noi_rel": 0.03},
}
# choques comunes (mismo z para todas las emisoras en la simulación i); los commodities se agregan con su prefijo
CHOQUES_COMUNES = ("ke", "g", "multiplos", "cap_rate", "fx")
PREFIJO_COMMODITY = "commodity:"
ETIQUETAS = {
    "ke": "Costo de capital", "g": "Crecimiento terminal", "multiplos": "Múltiplos objetivo", "cap_rate": "Cap rate",
    "fx": "USDMXN a 12 meses", "commodity": "Commodities", "ingresos": "Crecimiento de ingresos",
    "margen": "Margen EBITDA", "capex": "Capex", "cartera": "Crecimiento de cartera", "min": "Margen financiero (MIN)",
    "riesgo": "Costo de riesgo", "eficiencia": "Eficiencia (gasto/ingreso)", "ocupacion": "Ocupación",
    "renta": "Renta por m²", "noi": "Margen NOI", "fx_local": "Tipo de cambio a 12 meses",
}
# método de valuación -> clave del múltiplo/rendimiento objetivo que mueve el re-rating
METODO_OBJETIVO = {"ev_ebitda": "ev_ebitda_target", "pe": "pe_target", "dividend_yield": "dividend_yield_target",
                   "affo_yield": "affo_yield_target"}
CLAVES_BLOQUE = ("sin_rerating", "commodities")
CLAVES_COMMODITY = ("nombre", "elasticidad_ingresos", "elasticidad_ebitda", "nota", "fuente")
# calibración del σ de margen por sector (sigma-margenes)
SIGMA_MARGEN_PISO, SIGMA_MARGEN_TOPE = 0.04, 0.30
# calibración del σ ANUAL del crecimiento de ingresos por sector (sigma-ingresos)
SIGMA_INGRESOS_PISO, SIGMA_INGRESOS_TOPE = 0.03, 0.20


def etiqueta(choque: str) -> str:
    """Etiqueta legible de un choque; los commodities salen como «Commodities: <nombre>»."""
    if choque.startswith(PREFIJO_COMMODITY):
        return f"{ETIQUETAS['commodity']}: {choque[len(PREFIJO_COMMODITY):]}"
    return ETIQUETAS[choque]


def _orden_choque(choque: str) -> tuple:
    base = "commodity" if choque.startswith(PREFIJO_COMMODITY) else choque
    return list(ETIQUETAS).index(base), choque


def parametros(cfg: dict | None = None) -> dict:
    p = copy.deepcopy(DEFAULTS)
    for k, v in ((cfg or load_config()).get("montecarlo") or {}).items():
        if isinstance(v, dict) and isinstance(p.get(k), dict):
            p[k].update(v)
        else:
            p[k] = v
    return p


# --------------------------------------------------------------------------- bloque `montecarlo` del modelo
def sigma_commodity(p: dict, nombre: str) -> float:
    """σ lognormal del commodity en la config de la casa; error claro si no está."""
    c = (p.get("commodities") or {}).get(nombre)
    s = c.get("sigma_rel") if isinstance(c, dict) else None
    if s is None:
        raise ModelError(
            f"El commodity '{nombre}' de montecarlo.commodities no tiene σ en research/config.yaml "
            f"(montecarlo.commodities.{nombre}.sigma_rel). Lo calcula el analista de materiales y lo aprueba el Head.")
    s = num(s, f"montecarlo.commodities.{nombre}.sigma_rel (config)")
    if s < 0:
        raise ModelError(f"montecarlo.commodities.{nombre}.sigma_rel (config) debe ser >= 0")
    return s


def bloque_modelo(data: dict, p: dict | None = None) -> dict:
    """Valida y normaliza el bloque opcional `montecarlo` del modelo.yaml.

    Devuelve {"sin_rerating": [métodos], "commodities": [{"nombre", "elasticidad_ingresos", "elasticidad_ebitda"}]}.
    """
    p = p if p is not None else parametros()
    blk = data.get("montecarlo")
    out: dict = {"sin_rerating": [], "commodities": []}
    if blk is None:
        return out
    if not isinstance(blk, dict):
        raise ModelError("'montecarlo' debe ser un mapeo con 'sin_rerating' y/o 'commodities'")
    desconocidas = sorted(set(blk) - set(CLAVES_BLOQUE))
    if desconocidas:
        raise ModelError(f"Claves desconocidas en 'montecarlo': {desconocidas} (válidas: {list(CLAVES_BLOQUE)})")

    val = data.get("valuation") or {}
    mult = val.get("multiples") or {}
    sr = blk.get("sin_rerating") or []
    if not isinstance(sr, list):
        raise ModelError("'montecarlo.sin_rerating' debe ser una lista de métodos (p. ej. [pe])")
    for m in sr:
        if m not in METODO_OBJETIVO:
            raise ModelError(f"montecarlo.sin_rerating: '{m}' no es un método con múltiplo objetivo "
                             f"(válidos: {list(METODO_OBJETIVO)})")
        clave = METODO_OBJETIVO[m]
        presente = (val if m == "affo_yield" else mult).get(clave) is not None
        if not presente:
            ruta = f"valuation.{clave}" if m == "affo_yield" else f"valuation.multiples.{clave}"
            raise ModelError(f"montecarlo.sin_rerating incluye '{m}', pero el modelo no captura {ruta}")
    if len(set(sr)) != len(sr):
        raise ModelError("montecarlo.sin_rerating tiene métodos repetidos")
    out["sin_rerating"] = list(sr)

    coms = blk.get("commodities") or []
    if not isinstance(coms, list):
        raise ModelError("'montecarlo.commodities' debe ser una lista de {nombre, elasticidad_ingresos, elasticidad_ebitda}")
    if coms and (data.get("meta") or {}).get("model_type") != "corporativo":
        raise ModelError("montecarlo.commodities solo aplica a modelos corporativos (choca ingresos y margen EBITDA)")
    vistos: set[str] = set()
    for j, c in enumerate(coms):
        ruta = f"montecarlo.commodities[{j}]"
        if not isinstance(c, dict):
            raise ModelError(f"{ruta} debe ser un mapeo {{nombre, elasticidad_ingresos, elasticidad_ebitda}}")
        desc = sorted(set(c) - set(CLAVES_COMMODITY))
        if desc:
            raise ModelError(f"Claves desconocidas en {ruta}: {desc} (válidas: {list(CLAVES_COMMODITY)})")
        nombre = c.get("nombre")
        if not isinstance(nombre, str) or not nombre.strip():
            raise ModelError(f"{ruta}.nombre es obligatorio (clave de montecarlo.commodities en research/config.yaml)")
        if nombre in vistos:
            raise ModelError(f"montecarlo.commodities: '{nombre}' repetido")
        vistos.add(nombre)
        ei = num(c.get("elasticidad_ingresos"), f"{ruta}.elasticidad_ingresos")
        ee = num(c.get("elasticidad_ebitda"), f"{ruta}.elasticidad_ebitda")
        sigma_commodity(p, nombre)
        out["commodities"].append({"nombre": nombre, "elasticidad_ingresos": ei, "elasticidad_ebitda": ee})
    return out


# --------------------------------------------------------------------------- sorteos
def _factor(sigma: float, z: float) -> float:
    """Factor lognormal con media 1 a partir de una normal estándar z."""
    return math.exp(sigma * z - sigma * sigma / 2)


def _lognormal(rng: random.Random, sigma: float) -> tuple[float, float]:
    """(factor con media 1, z normal estándar)."""
    z = rng.gauss(0.0, 1.0)
    return _factor(sigma, z), z


def nombres_commodities(p: dict) -> list[str]:
    return sorted((p.get("commodities") or {}).keys())


def sorteo_comun(semilla: int, i: int, commodities: list[str] | tuple = ()) -> dict[str, float]:
    """Choques comunes (z normales estándar) de la simulación i: idénticos para todas las emisoras.

    Generador común `semilla + i` para Ke, g, re-rating, cap rate y FX (siempre se sortean todos, apliquen o no a la
    emisora, para que el estado del mundo no dependa de quién lo lee); cada commodity con su propio generador.
    """
    rng = random.Random(int(semilla) + int(i))
    z = {k: rng.gauss(0.0, 1.0) for k in CHOQUES_COMUNES}
    for nombre in sorted(commodities):
        z[PREFIJO_COMMODITY + nombre] = random.Random(f"{int(semilla)}:{int(i)}:{nombre}").gauss(0.0, 1.0)
    return z


def monedas_fx(data: dict) -> list[str]:
    """Monedas del modelo cuyo tipo de cambio necesita un choque aparte del USDMXN (que ya es uno de los comunes)."""
    par = {(data.get("meta") or {}).get("currency", "MXN"), (data.get("market") or {}).get("price_currency", "MXN")}
    return sorted(par - {"USD", "MXN"}) if len(par) > 1 else []


def _sorteo_comun_desde(rng: random.Random, p: dict) -> dict[str, float]:
    """Comunes sacados del generador de la emisora (uso suelto de aplicar_choques, sin simulación conjunta)."""
    z = {k: rng.gauss(0.0, 1.0) for k in CHOQUES_COMUNES}
    for nombre in nombres_commodities(p):
        z[PREFIJO_COMMODITY + nombre] = rng.gauss(0.0, 1.0)
    return z


# --------------------------------------------------------------------------- choques sobre el YAML
def _clip(x: float, lo: float | None = None, hi: float | None = None) -> float:
    if lo is not None:
        x = max(lo, x)
    if hi is not None:
        x = min(hi, x)
    return x


def _como_lista(asum: dict, key: str, n: int) -> list[float] | None:
    v = asum.get(key)
    if v is None:
        return None
    return [float(x) for x in v] if isinstance(v, list) else [float(v)] * n


def sigma_margen(p: dict, sector: str | None) -> float:
    q = p["corporativo"]
    por_sector = q.get("margen_ebitda_rel_por_sector")
    por_sector = por_sector if isinstance(por_sector, dict) else {}
    return float(por_sector.get(sector, q["margen_ebitda_rel"]))


def sigma_crecimiento_anual(p: dict, sector: str | None) -> float | None:
    """σ ANUAL del crecimiento de ingresos del sector (`corporativo.crecimiento_ingresos_anual_por_sector`, calibrado
    con `python -m tools.modelo sigma-ingresos`), o None si el sector no tiene σ propio.

    Con σ anual, cada año proyectado recibe su propio choque independiente N(0, σ_anual): el nivel de ingresos sigue
    una caminata aleatoria y su dispersión crece con √k en el año k (la de un año cercano no queda subestimada). Sin σ
    del sector se usa el desplazamiento persistente de `crecimiento_ingresos_pb` (un solo choque para todos los años)."""
    por_sector = p["corporativo"].get("crecimiento_ingresos_anual_por_sector")
    por_sector = por_sector if isinstance(por_sector, dict) else {}
    return float(por_sector[sector]) if sector in por_sector else None


def _exposicion(d: dict, n: int) -> list[float] | None:
    """Peso del choque por año proyectado: 0 antes del año de la fecha del precio, la fracción restante del año en ese
    año y 1 después (la parte transcurrida del año en curso ya no es incierta). None si el modelo no trae años."""
    hy = [int(y) for y in (d.get("historical") or {}).get("years") or []]
    if not hy:
        return None
    py = [hy[-1] + k + 1 for k in range(n)]
    d0 = as_date((d.get("market") or {}).get("price_date"), "market.price_date")
    mes = mes_cierre(d.get("meta") or {})
    y0 = fy_de(d0, mes)
    return [0.0 if y < y0 else (remaining_fraction(d0, mes) if y == y0 else 1.0) for y in py]


def _mapear_exp(asum: dict, key: str, f, w: list[float] | None, n: int) -> bool:
    """Aplica f(x, peso del año) a un supuesto proyectado. Si el supuesto es un escalar y hay pesos, se vuelve lista de n años."""
    v = asum.get(key)
    if v is None:
        return False
    if w is None or (not isinstance(v, list) and all(wk == 1.0 for wk in w)):
        asum[key] = [f(float(x), 1.0) for x in v] if isinstance(v, list) else f(float(v), 1.0)
        return True
    xs = [float(x) for x in v] if isinstance(v, list) else [float(v)] * n
    asum[key] = [f(x, w[k] if k < len(w) else 1.0) for k, x in enumerate(xs)]
    return True


def _aplicar_commodities(d: dict, coms: list[dict], comunes: dict, p: dict, z: dict) -> None:
    """Choque de commodities sobre el NIVEL de ingresos y EBITDA de los años proyectados (ver docstring del módulo).

    F_i = Π f_c^e_ingresos y F_e = Π f_c^e_ebitda. Exposición por año w_y: 1 en los años posteriores al de la fecha del
    precio, la fracción restante del año en el año de esa fecha, 0 antes. Nivel de ingresos L_y = 1 + w_y (F_i − 1):
    el crecimiento del año y pasa a (1 + g_y) L_y / L_{y−1} − 1 (con w = 1 en todos los años, solo cambia el primero y
    los demás conservan su tasa). EBITDA M_y = 1 + w_y (F_e − 1), vía el margen: margen_y × M_y / L_y, con tope [0, 0.95].
    """
    meta, asum = d.get("meta") or {}, d.setdefault("assumptions", {})
    n = int(meta.get("projection_years", MIN_PROJECTION_YEARS))
    w = _exposicion(d, n)
    if w is None:
        return
    # Centrado por emisora (decisión del Head 2026-12-10): F_i y F_e tienen media 1 para cualquier elasticidad, también
    # negativa (energía como costo). Con f_c de media 1 elevado a e, E[f^e] = exp(σ²e(e−1)/2) ≠ 1 y el choque sesgaba el
    # nivel esperado de ingresos/EBITDA. log F = Σ e_c σ_c z_c − ½ Σ (e_c σ_c)² (z_c independientes).
    log_fi = log_fe = 0.0
    for c in coms:
        clave = PREFIJO_COMMODITY + c["nombre"]
        sig, zc = sigma_commodity(p, c["nombre"]), comunes[clave]
        ei, ee = c["elasticidad_ingresos"], c["elasticidad_ebitda"]
        log_fi += ei * sig * zc - (ei * sig) ** 2 / 2
        log_fe += ee * sig * zc - (ee * sig) ** 2 / 2
        z[clave] = zc
    fi, fe = math.exp(log_fi), math.exp(log_fe)
    lvl = [1 + wy * (fi - 1) for wy in w]
    ebd = [1 + wy * (fe - 1) for wy in w]
    g = _como_lista(asum, "revenue_growth", n)
    if g is not None and len(g) == n:
        prev = [1.0] + lvl[:-1]
        asum["revenue_growth"] = [(1 + gk) * lk / pk - 1 for gk, lk, pk in zip(g, lvl, prev)]
    m = _como_lista(asum, "ebitda_margin", n)
    if m is not None and len(m) == n:
        asum["ebitda_margin"] = [_clip(mk * ek / lk, 0.0, 0.95) for mk, ek, lk in zip(m, ebd, lvl)]


def aplicar_choques(data: dict, rng: random.Random | None, p: dict, comunes: dict[str, float] | None = None,
                    bloque: dict | None = None) -> tuple[dict, dict[str, float]]:
    """Copia del modelo con un juego de choques. Devuelve (modelo, {choque: z normal estándar}).

    `comunes`: z de los choques comunes de la simulación (`sorteo_comun`); si no se da, salen de `rng`.
    `rng`: generador de los idiosincráticos; con `rng=None` solo se aplican los comunes (idiosincráticos en cero).
    `bloque`: bloque `montecarlo` ya validado (`bloque_modelo`); si no se da, se valida aquí.
    """
    if comunes is None:
        if rng is None:
            raise ValueError("aplicar_choques necesita `comunes` o `rng`")
        comunes = _sorteo_comun_desde(rng, p) | {f"fx:{m}": rng.gauss(0.0, 1.0) for m in monedas_fx(data)}
    bloque = bloque if bloque is not None else bloque_modelo(data, p)
    d = copy.deepcopy(data)
    meta, asum = d.get("meta") or {}, d.setdefault("assumptions", {})
    val, market = d.setdefault("valuation", {}), d.get("market") or {}
    tipo = meta.get("model_type")
    z: dict[str, float] = {}

    # ---------------------------------------------------------------- comunes
    # costo de capital: choque aditivo a la prima específica del Ke (en USD; el motor lo lleva a MXN y al WACC)
    z["ke"] = comunes["ke"]
    val["specific_risk_premium"] = float(val.get("specific_risk_premium", 0.0) or 0.0) + z["ke"] * p["costo_capital_pb"] / 1e4
    if val.get("terminal_growth") is not None:
        z["g"] = comunes["g"]
        val["terminal_growth"] = float(val["terminal_growth"]) + z["g"] * p["crecimiento_terminal_pb"] / 1e4
    mult = val.get("multiples") or {}
    excluidos = {METODO_OBJETIVO[m] for m in bloque["sin_rerating"]}   # vehículos de escenarios ponderados
    objetivos = [(mult, k) for k in ("ev_ebitda_target", "pe_target", "dividend_yield_target")
                 if mult.get(k) is not None and k not in excluidos]
    if val.get("affo_yield_target") is not None and "affo_yield_target" not in excluidos:
        objetivos.append((val, "affo_yield_target"))
    if objetivos:   # un solo choque de "mercado" para todos los múltiplos (re-rating común)
        z["multiplos"] = comunes["multiplos"]
        f = _factor(p["multiplos_rel"], z["multiplos"])
        for blk, k in objetivos:
            # rendimientos objetivo (dividendo, AFFO) se mueven al revés del múltiplo
            blk[k] = float(blk[k]) * (f if k in ("ev_ebitda_target", "pe_target") else 1 / f)
    if val.get("cap_rate") is not None:
        z["cap_rate"] = comunes["cap_rate"]
        val["cap_rate"] = _clip(float(val["cap_rate"]) + z["cap_rate"] * p["cap_rate_pb"] / 1e4, 0.03)
    par = (meta.get("currency", "MXN"), market.get("price_currency", "MXN"))
    if par[0] != par[1]:
        # un choque por moneda contra el dólar, el mismo para todas las emisoras; el cruce combina los dos
        zm = lambda m: 0.0 if m == "USD" else comunes["fx"] if m == "MXN" else comunes[f"fx:{m}"]  # noqa: E731
        patas = sum(m != "USD" for m in par)
        zc = (zm(par[1]) - zm(par[0])) / math.sqrt(patas)
        z["fx" if set(par) == {"USD", "MXN"} else "fx_local"] = zc
        val["fx_12m"] = fx_rates(meta, market, val, [])[1] * _factor(p["fx_12m_rel"] * math.sqrt(patas), zc)

    # ---------------------------------------------------------------- idiosincráticos
    # Cada choque operativo pesa por año con la exposición w (0 antes del año en curso, la fracción restante del año en
    # curso y 1 después; decisión del Head 2026-12-11): aditivos x + w·δ; relativos x·(1 + w·(f − 1)).
    n_p = int(meta.get("projection_years", MIN_PROJECTION_YEARS))
    w = _exposicion(d, n_p) if rng is not None else None
    rel = lambda f: (lambda x, wk: x * (1 + wk * (f - 1)))
    if rng is not None and tipo == "corporativo":
        q = p["corporativo"]
        sa = sigma_crecimiento_anual(p, meta.get("sector"))
        if sa is not None:
            # un choque independiente por año (caminata aleatoria del nivel); z resumen = Σε / √n (normal estándar)
            eps = [rng.gauss(0.0, 1.0) for _ in range(n_p)]
            cont = {"k": 0}
            def _g(x, wk):
                k = cont["k"]; cont["k"] += 1
                return x + wk * sa * (eps[k] if k < n_p else 0.0)
            if asum.get("revenue_growth") is not None and not isinstance(asum["revenue_growth"], list):
                asum["revenue_growth"] = [float(asum["revenue_growth"])] * n_p   # escalar: un valor por año
            if _mapear_exp(asum, "revenue_growth", _g, w, n_p):
                z["ingresos"] = sum(eps) / math.sqrt(n_p)
        else:
            e = rng.gauss(0.0, 1.0)
            sg = q["crecimiento_ingresos_pb"] / 1e4
            if _mapear_exp(asum, "revenue_growth", lambda x, wk: x + wk * e * sg, w, n_p):
                z["ingresos"] = e
        f, e = _lognormal(rng, sigma_margen(p, meta.get("sector")))
        if _mapear_exp(asum, "ebitda_margin", lambda x, wk, r=rel(f): _clip(r(x, wk), 0.0, 0.95), w, n_p):
            z["margen"] = e
        f, e = _lognormal(rng, q["capex_rel"])
        if _mapear_exp(asum, "capex_pct_revenue", lambda x, wk, r=rel(f): _clip(r(x, wk), 0.0), w, n_p):
            z["capex"] = e
    elif rng is not None and tipo == "banco":
        q = p["banco"]
        e = rng.gauss(0.0, 1.0)
        sh = e * q["crecimiento_cartera_pb"] / 1e4
        if _mapear_exp(asum, "loan_growth", lambda x, wk: x + wk * sh, w, n_p):
            z["cartera"] = e
            _mapear_exp(asum, "deposit_growth", lambda x, wk: x + wk * sh, w, n_p)   # el fondeo acompaña a la cartera
            _mapear_exp(asum, "fee_growth", lambda x, wk: x + wk * sh, w, n_p)
        f, e = _lognormal(rng, q["min_rel"])
        if _mapear_exp(asum, "nim", lambda x, wk, r=rel(f): _clip(r(x, wk), 0.0), w, n_p):
            z["min"] = e
        # relativo al nivel, con tope absoluto: en una aseguradora modelada como banco el "costo de riesgo" es el
        # índice de adquisición + siniestralidad (~90% de la prima) y un choque relativo sería desproporcionado
        e = rng.gauss(0.0, 1.0)
        if _mapear_exp(asum, "cost_of_risk",
                       lambda x, wk: _clip(x + wk * e * min(q["costo_riesgo_rel"] * abs(x), q["costo_riesgo_max_pb"] / 1e4), 0.0),
                       w, n_p):
            z["riesgo"] = e
        f, e = _lognormal(rng, q["eficiencia_rel"])
        if _mapear_exp(asum, "cost_to_income", lambda x, wk, r=rel(f): _clip(r(x, wk), 0.05, 0.95), w, n_p):
            z["eficiencia"] = e
    elif rng is not None and tipo == "fibra":
        q = p["fibra"]
        e = rng.gauss(0.0, 1.0)
        if _mapear_exp(asum, "occupancy", lambda x, wk: _clip(x + wk * e * q["ocupacion_pb"] / 1e4, 0.5, 0.995), w, n_p):
            z["ocupacion"] = e
        e = rng.gauss(0.0, 1.0)
        if _mapear_exp(asum, "rent_growth", lambda x, wk: x + wk * e * q["crecimiento_renta_pb"] / 1e4, w, n_p):
            z["renta"] = e
        f, e = _lognormal(rng, q["margen_noi_rel"])
        if _mapear_exp(asum, "noi_margin", lambda x, wk, r=rel(f): _clip(r(x, wk), 0.0, 0.99), w, n_p):
            z["noi"] = e

    # ---------------------------------------------------------------- commodities (común; después del margen
    # idiosincrático, que sigue aplicando)
    if tipo == "corporativo" and bloque["commodities"]:
        _aplicar_commodities(d, bloque["commodities"], comunes, p, z)
    return d, z


# --------------------------------------------------------------------------- simulación
def _percentil(orden: list[float], q: float) -> float:
    if not orden:
        return float("nan")
    k = (len(orden) - 1) * q / 100
    f, c = math.floor(k), math.ceil(k)
    return orden[f] + (orden[c] - orden[f]) * (k - f)


def _corr(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sab = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    sa = math.sqrt(sum((x - ma) ** 2 for x in a))
    sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return sab / (sa * sb) if sa and sb else 0.0


def _correr(d: dict) -> dict | None:
    """Resumen del modelo chocado, o None si el motor lo rechaza."""
    res = _correr_res(d)
    return None if res is None else res.summary


def _correr_res(d: dict):
    """Resultado completo del modelo chocado (para las proyecciones), o None si el motor lo rechaza."""
    try:
        res = run_model(d)
    except (ModelError, ZeroDivisionError, OverflowError, ValueError):
        return None
    tp = res.summary["target_price"]
    if tp is None or not math.isfinite(tp):
        return None
    return res


# Hojas cuyas filas proyectadas se resumen por percentiles (bandas de estimados en el dashboard)
HOJAS_PROYECCION = ("Resultados", "Ratios")
PERCENTILES_PROYECCION = (10, 25, 50, 75, 90)


def _filas_proyectadas(res) -> dict[str, dict[str, list]]:
    """{hoja: {fila: [valores de los años proyectados]}} de un resultado del motor."""
    n_h = len(res.hist_years)
    out: dict[str, dict[str, list]] = {}
    for hoja in HOJAS_PROYECCION:
        filas = {}
        for it in res.sheets.get(hoja, []):
            vals = getattr(it, "values", None)
            if isinstance(vals, list) and hasattr(it, "label") and len(vals) == len(res.years):
                filas[it.label.strip()] = vals[n_h:]
        out[hoja] = filas
    return out


def _resumir_proyecciones(base_res, sims: list[dict]) -> dict:
    """Percentiles por año de cada fila proyectada sobre las simulaciones válidas.

    Las bandas reflejan solo los choques que mueven la operación (crecimiento de ingresos, margen, capex,
    commodities; en bancos cartera, MIN, costo de riesgo y eficiencia; en FIBRAs ocupación, renta y margen NOI). El
    costo de capital, el crecimiento terminal y los múltiplos no cambian las proyecciones. Los choques son
    persistentes (un sorteo por simulación aplicado a todos los años), por lo que la banda se abre con el horizonte.
    """
    periodos = [f"{y}E" for y in base_res.proj_years]
    base = _filas_proyectadas(base_res)
    hojas: dict[str, dict] = {}
    for hoja, filas in base.items():
        out_h = {}
        for fila in filas:
            por_anio = []
            for k in range(len(periodos)):
                xs = sorted(v for s in sims
                            if (v := s.get(hoja, {}).get(fila, [None] * len(periodos))[k]) is not None
                            and isinstance(v, (int, float)) and math.isfinite(v))
                por_anio.append(xs)
            if not any(por_anio):
                continue
            out_h[fila] = {f"p{q}": [None if not xs else round(_percentil(xs, q), 6) for xs in por_anio]
                           for q in PERCENTILES_PROYECCION}
        hojas[hoja] = out_h
    return {"periodos": periodos, "percentiles": list(PERCENTILES_PROYECCION), "hojas": hojas,
            "nota": "Percentiles por año sobre las simulaciones válidas; solo los choques operativos mueven las "
                    "proyecciones (el costo de capital, g y los múltiplos no). Choques persistentes: la banda se "
                    "abre con el horizonte."}


def simular(data: dict, n: int | None = None, semilla: int | None = None, cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    p = parametros(cfg)
    bloque = bloque_modelo(data, p)
    n = int(n or p["simulaciones"])
    base_res = run_model(data)
    base = base_res.summary
    tk = base["ticker"]
    semilla_comun = int(semilla if semilla is not None else p["semilla"])
    seed = semilla_comun + zlib.crc32(tk.encode())
    rng = random.Random(seed)                       # idiosincráticos de la emisora
    intentos = max(1, int(p["intentos_idiosincraticos"]))
    coms, otras = nombres_commodities(p), monedas_fx(data)
    po_sim: list[float | None] = []
    pos, rte, ratings, zs, proy = [], [], [], [], []
    descartadas = nulas = nulas_por_comunes = 0
    for i in range(n):
        comunes = sorteo_comun(semilla_comun, i, coms) | {
            f"fx:{m}": random.Random(f"{semilla_comun}:{i}:fx:{m}").gauss(0.0, 1.0) for m in otras}
        s = z = None
        for intento in range(intentos):
            d, z = aplicar_choques(data, rng, p, comunes, bloque)
            res = _correr_res(d)
            s = None if res is None else res.summary
            if s is not None:
                break
            descartadas += 1
            # ¿lo rechazan los comunes por sí solos? (p. ej. WACC − g bajo el mínimo): re-sortear no ayuda
            if intento == 0 and _correr(aplicar_choques(data, None, p, comunes, bloque)[0]) is None:
                nulas_por_comunes += 1
                break
        if s is None:
            nulas += 1
            po_sim.append(None)
            continue
        po_sim.append(s["target_price"])
        pos.append(s["target_price"])
        rte.append(s["expected_total_return"])
        ratings.append(s["rating"])
        zs.append(z)
        proy.append(_filas_proyectadas(res))
    m = len(pos)
    if m < 2:
        raise ModelError(f"{tk}: Montecarlo sin simulaciones válidas suficientes ({m} de {n}; {nulas} rechazadas)")
    orden = sorted(pos)
    media = sum(pos) / m
    desv = math.sqrt(sum((x - media) ** 2 for x in pos) / (m - 1))

    # histograma entre P0.5 y P99.5 (las colas van al primer/último intervalo)
    lo, hi = _percentil(orden, 0.5), _percentil(orden, 99.5)
    if hi <= lo:
        hi = lo + max(abs(lo) * 0.01, 0.01)
    nb = int(p["bins"])
    ancho = (hi - lo) / nb
    frec = [0] * nb
    for x in pos:
        frec[min(nb - 1, max(0, int((x - lo) / ancho)))] += 1

    # qué mueve el PO: participación de cada choque en la varianza explicada (correlación al cuadrado, normalizada)
    claves = sorted({k for z in zs for k in z}, key=_orden_choque)
    r = {k: _corr([z.get(k, 0.0) for z in zs], pos) for k in claves}
    r2 = {k: v * v for k, v in r.items()}
    tot = sum(r2.values()) or 1.0
    motores = sorted(({"choque": k, "etiqueta": etiqueta(k), "correlacion": round(r[k], 4),
                       "participacion": round(r2[k] / tot, 4)} for k in claves),
                     key=lambda x: -x["participacion"])

    cal = cfg["calificaciones"]
    return {
        "ticker": tk, "generado": dt.datetime.now().isoformat(timespec="seconds"),
        "simulaciones": m, "descartadas": descartadas, "semilla": seed,
        "conjunta": True, "semilla_comun": semilla_comun, "simulaciones_indice": n,
        "descartadas_conjuntas": nulas, "descartadas_por_comunes": nulas_por_comunes,
        "intentos_idiosincraticos": intentos,
        "choques_comunes": list(CHOQUES_COMUNES) + [PREFIJO_COMMODITY + c for c in coms],
        "bloque_modelo": bloque,
        "moneda": base["price_currency"], "precio": base["price"], "po_base": base["target_price"],
        "rendimiento_dividendo_ntm": base.get("dividend_yield_ntm"),
        "umbrales": {"compra_min_rendimiento": cal["compra_min_rendimiento"],
                     "venta_max_rendimiento": cal["venta_max_rendimiento"]},
        "media": media, "desviacion": desv,
        "percentiles": {f"p{q}": _percentil(orden, q) for q in PERCENTILES},
        "prob_recomendacion": {k: ratings.count(k) / m for k in ("COMPRA", "MANTENER", "VENTA")},
        "prob_po_sobre_precio": sum(1 for x in pos if x > base["price"]) / m,
        "rte_percentiles": {f"p{q}": _percentil(sorted(rte), q) for q in (10, 50, 90)},
        "histograma": {"desde": lo, "ancho": ancho, "frecuencias": frec},
        "motores": motores,
        "choques": {k: v for k, v in p.items() if k not in ("simulaciones", "semilla", "bins")},
        # vector de PO por índice de simulación (null = rechazada con los choques comunes de esa simulación); lo usa
        # `python -m tools.modelo montecarlo-portafolio`
        "po_simulados": [None if x is None else round(x, 2) for x in po_sim],
        # percentiles por año de las proyecciones (bandas de estimados del dashboard)
        "proyecciones": _resumir_proyecciones(base_res, proy),
    }


def escribir(resultado: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "montecarlo.json"
    path.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- calibración: σ de margen por sector
def sigma_margen_emisora(data: dict) -> dict:
    """Desviación estándar (muestral) de ln(margen_t / margen promedio) en los años históricos del modelo.

    Margen = historical.ebitda / historical.revenue. Se omiten años sin dato o con EBITDA o ingresos <= 0 (el logaritmo
    no existe); con menos de 3 años válidos no hay σ.
    """
    h = data.get("historical") or {}
    years, rev, ebitda = h.get("years") or [], h.get("revenue") or [], h.get("ebitda") or []
    margenes, omitidos = [], []
    for y, r, e in zip(years, rev, ebitda):
        if r is None or e is None or r <= 0 or e <= 0:
            omitidos.append(int(y))
            continue
        margenes.append((int(y), e / r))
    out = {"anios": [y for y, _ in margenes], "margenes": [m for _, m in margenes], "omitidos": omitidos,
           "sigma": None}
    if len(margenes) >= 3:
        prom = sum(m for _, m in margenes) / len(margenes)
        out["promedio"] = prom
        out["sigma"] = statistics.stdev([math.log(m / prom) for _, m in margenes])
    return out


def sigma_margenes(archivos: list[Path], piso: float = SIGMA_MARGEN_PISO, tope: float = SIGMA_MARGEN_TOPE) -> dict:
    """σ de margen por emisora (corporativos) y por sector: mediana de sus emisoras, con piso y tope."""
    filas = []
    for path in archivos:
        data = load_yaml(path)
        meta = data.get("meta") or {}
        if meta.get("model_type") != "corporativo":
            continue
        sector = meta.get("sector") or path.parent.parent.name
        filas.append({"ticker": meta.get("ticker") or path.parent.name, "sector": sector, **sigma_margen_emisora(data)})
    por_sector = {}
    for sector in sorted({f["sector"] for f in filas}):
        sig = [f["sigma"] for f in filas if f["sector"] == sector and f["sigma"] is not None]
        if not sig:
            continue
        med = statistics.median(sig)
        por_sector[sector] = {"emisoras": len(sig), "mediana": med, "sigma": round(_clip(med, piso, tope), 4)}
    return {"emisoras": filas, "sectores": por_sector, "piso": piso, "tope": tope}


# --------------------------------------------------------------------------- calibración: σ del crecimiento de ingresos
def sigma_ingresos_emisora(data: dict) -> dict:
    """Desviación estándar (muestral) del crecimiento anual de ingresos, ln(ingresos_t / ingresos_t−1), en los años
    históricos del modelo (historical.revenue). Se omiten pares con ingresos <= 0 o sin dato; con menos de 3
    crecimientos válidos no hay σ."""
    h = data.get("historical") or {}
    years, rev = h.get("years") or [], h.get("revenue") or []
    crec, omitidos = [], []
    for y, a, b in zip(years[1:], rev[:-1], rev[1:]):
        if a is None or b is None or a <= 0 or b <= 0:
            omitidos.append(int(y))
            continue
        crec.append((int(y), math.log(b / a)))
    out = {"anios": [y for y, _ in crec], "crecimientos": [c for _, c in crec], "omitidos": omitidos, "sigma": None}
    if len(crec) >= 3:
        out["promedio"] = sum(c for _, c in crec) / len(crec)
        out["sigma"] = statistics.stdev([c for _, c in crec])
    return out


def sigma_ingresos(archivos: list[Path], piso: float = SIGMA_INGRESOS_PISO, tope: float = SIGMA_INGRESOS_TOPE) -> dict:
    """σ anual del crecimiento de ingresos por emisora (corporativos) y por sector: mediana, con piso y tope."""
    filas = []
    for path in archivos:
        data = load_yaml(path)
        meta = data.get("meta") or {}
        if meta.get("model_type") != "corporativo":
            continue
        sector = meta.get("sector") or path.parent.parent.name
        filas.append({"ticker": meta.get("ticker") or path.parent.name, "sector": sector, **sigma_ingresos_emisora(data)})
    por_sector = {}
    for sector in sorted({f["sector"] for f in filas}):
        sig = [f["sigma"] for f in filas if f["sector"] == sector and f["sigma"] is not None]
        if not sig:
            continue
        med = statistics.median(sig)
        por_sector[sector] = {"emisoras": len(sig), "mediana": med, "sigma": round(_clip(med, piso, tope), 4)}
    return {"emisoras": filas, "sectores": por_sector, "piso": piso, "tope": tope}
