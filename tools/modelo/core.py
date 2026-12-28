"""Utilidades compartidas del motor de modelos financieros.

Convenciones:
- Año fiscal: por omisión, el calendario (cierre en diciembre). Otro cierre se declara en `meta.fiscal_year_end_month`; el año fiscal
  lleva el número del año calendario en que CIERRA (el que termina en septiembre de 2026 es 2026), aunque la empresa lo llame distinto.
- País: por omisión México. Otro se declara en `meta.country` (ISO de dos letras) y sus datos salen de `mercados` y `divisas` en el
  macro de la casa. Ver «Otros mercados» en docs/metodologia_valuacion.md.
- Todas las cifras de un modelo están en la moneda de reporte (`meta.currency`) y en las
  unidades declaradas en `meta.units` (normalmente millones). Las cifras por acción están en
  la misma moneda. La conversión a la moneda de cotización solo ocurre al final (precio objetivo).
- Los supuestos de proyección aceptan un escalar (se repite cada año) o una lista con exactamente
  un valor por año proyectado.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
MACRO_PATH = REPO_ROOT / "research" / "macro" / "supuestos_macro.yaml"
CONFIG_PATH = REPO_ROOT / "research" / "config.yaml"
MIN_PROJECTION_YEARS = 5

DEFAULT_CONFIG = {
    "calificaciones": {"compra_min_rendimiento": 0.15, "venta_max_rendimiento": 0.0},
    "alertas": {"peso_valor_terminal_max": 0.75, "spread_minimo_wacc_g": 0.02, "dias_max_precio": 10},
    # Regla de la casa (2026-12-16): Ke nominal en MXN igual para todas las emisoras. None => CAPM de Damodaran.
    "costo_capital": {"ke_mxn_fijo": None, "ke_usd_por_pais": {}},
}


class ModelError(Exception):
    """Error de captura o de consistencia que impide correr el modelo."""


# --------------------------------------------------------------------------- filas de salida
@dataclass
class Row:
    """Fila alineada a todos los años del modelo (históricos + proyectados)."""

    label: str
    values: list
    fmt: str = "num"  # num | pct | x | ps | int
    bold: bool = False


@dataclass
class KV:
    """Par etiqueta-valor (escalar)."""

    label: str
    value: Any
    fmt: str = "num"
    bold: bool = False


@dataclass
class Section:
    title: str


@dataclass
class Result:
    meta: dict
    hist_years: list[int]
    proj_years: list[int]
    sheets: dict[str, list]
    summary: dict
    sensitivity: dict | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def years(self) -> list[int]:
        return self.hist_years + self.proj_years


# --------------------------------------------------------------------------- lectura y validación
def load_yaml(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def claves_de_pais(d) -> dict:
    """Mapa por país con claves de texto: YAML lee NO (Noruega) sin comillas como falso."""
    return {"NO" if k is False else str(k): v for k, v in d.items()} if isinstance(d, dict) else {}


def load_config() -> dict:
    cfg = {k: dict(v) for k, v in DEFAULT_CONFIG.items()}
    if CONFIG_PATH.exists():
        user = load_yaml(CONFIG_PATH)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


def as_date(v, name: str) -> dt.date:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        try:
            return dt.date.fromisoformat(v)
        except ValueError:
            pass
    raise ModelError(f"'{name}' debe ser una fecha AAAA-MM-DD (recibido: {v!r})")


def num(v, name: str, allow_none: bool = False) -> float | None:
    if v is None:
        if allow_none:
            return None
        raise ModelError(f"Falta el dato '{name}'")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ModelError(f"'{name}' debe ser numérico (recibido: {v!r})")
    return float(v)


def section(data: dict, key: str) -> dict:
    v = data.get(key)
    if not isinstance(v, dict):
        raise ModelError(f"Falta la sección '{key}' en el modelo")
    return v


def hist_series(hist: dict, key: str, n: int, required: bool = True) -> list:
    """Serie histórica de longitud n. Se permiten nulos salvo en el último año si es requerida."""
    name = f"historical.{key}"
    v = hist.get(key)
    if v is None:
        if required:
            raise ModelError(f"Falta la serie histórica '{name}'")
        return [None] * n
    if not isinstance(v, list) or len(v) != n:
        raise ModelError(f"'{name}' debe ser una lista de {n} valores (uno por año histórico)")
    out = [num(x, f"{name}[{i}]", allow_none=True) for i, x in enumerate(v)]
    if required and out[-1] is None:
        raise ModelError(f"'{name}' necesita valor en el último año histórico")
    return out


def proj_series(asum: dict, key: str, n: int, default=None, warnings: list | None = None,
                default_note: str | None = None) -> list[float]:
    name = f"assumptions.{key}"
    v = asum.get(key)
    if v is None:
        if default is None:
            raise ModelError(f"Falta el supuesto '{name}'")
        if warnings is not None and default_note:
            warnings.append(f"'{name}' no capturado: se usa {default_note}")
        v = default
    if isinstance(v, list):
        if len(v) != n:
            raise ModelError(f"'{name}' tiene {len(v)} valores; se esperan {n} (uno por año proyectado) o un escalar")
        return [num(x, f"{name}[{i}]") for i, x in enumerate(v)]
    return [num(v, name)] * n


def projection_setup(meta: dict, hist: dict) -> tuple[list[int], list[int]]:
    years = hist.get("years")
    if not isinstance(years, list) or len(years) < 2:
        raise ModelError("'historical.years' debe listar al menos 2 años históricos")
    hy = [int(y) for y in years]
    if any(b - a != 1 for a, b in zip(hy, hy[1:])):
        raise ModelError("'historical.years' debe ser consecutivo y ascendente")
    if meta.get("projection_years", MIN_PROJECTION_YEARS) is None:
        raise ModelError("Falta el dato 'meta.projection_years' (años de proyección)")
    n = int(meta.get("projection_years", MIN_PROJECTION_YEARS))
    if n < MIN_PROJECTION_YEARS:
        raise ModelError(f"El estándar de la casa exige al menos {MIN_PROJECTION_YEARS} años de proyección (meta.projection_years={n})")
    if not str(hist.get("source") or "").strip():
        raise ModelError("'historical.source' es obligatorio: cita los reportes de donde salen los históricos")
    return hy, [hy[-1] + i + 1 for i in range(n)]


# --------------------------------------------------------------------------- aritmética
def div(a, b):
    if a is None or b is None or b == 0:
        return None
    return a / b


def growth(values: list) -> list:
    return [None] + [div(b, a) - 1 if div(b, a) is not None else None for a, b in zip(values, values[1:])]


def avg(a, b):
    if a is None or b is None:
        return None
    return (a + b) / 2


def last_value(values: list):
    for v in reversed(values):
        if v is not None:
            return v
    return None


def cagr(start, end, years: int):
    if start is None or end is None or start <= 0 or end <= 0 or years <= 0:
        return None
    return (end / start) ** (1 / years) - 1


# --------------------------------------------------------------------------- fechas y descuento
def mes_cierre(meta: dict) -> int:
    """Mes en que cierra el año fiscal (`meta.fiscal_year_end_month`); 12 si no se declara."""
    m = meta.get("fiscal_year_end_month")
    if m is None:
        return 12
    if isinstance(m, bool) or not isinstance(m, int) or not 1 <= m <= 12:
        raise ModelError(f"'meta.fiscal_year_end_month' debe ser un mes de 1 a 12 (recibido: {m!r})")
    return m


def fy_end(year: int, mes: int = 12) -> dt.date:
    return dt.date(year, mes, calendar.monthrange(year, mes)[1])


def fy_de(d: dt.date, mes: int = 12) -> int:
    """Año fiscal al que pertenece `d` (se nombra por el año en que cierra)."""
    return d.year if d <= fy_end(d.year, mes) else d.year + 1


def remaining_fraction(d: dt.date, mes: int = 12) -> float:
    """Fracción del año fiscal de `d` que falta por transcurrir."""
    return max(0.0, min(1.0, (fy_end(fy_de(d, mes), mes) - d).days / 365.0))


def ntm(values: dict[int, float], d: dt.date, label: str = "", mes: int = 12) -> float:
    """Próximos 12 meses a partir de `d`, ponderando años fiscales por tiempo."""
    f, y = remaining_fraction(d, mes), fy_de(d, mes)
    a, b = values.get(y), values.get(y + 1)
    if a is None or b is None:
        raise ModelError(f"No hay datos de {label or 'la serie'} para calcular NTM al {d} (años {y} y {y + 1})")
    return f * a + (1 - f) * b


def ntm_dividend(market: dict, values: dict[int, float], d: dt.date, label: str, mes: int = 12) -> float:
    """Dividendo por acción de los próximos 12 meses (moneda del modelo).

    Por defecto prorratea los DPA anuales por tiempo. Si hay dividendos decretados con pago en las próximas semanas
    (p. ej. extraordinarios), el prorrateo los subestima: captura `market.dividends_ntm_per_share` (decretados +
    esperados en los 12 meses), y no los restes además de la deuda neta (el precio es con derecho).
    """
    v = market.get("dividends_ntm_per_share")
    if v is not None:
        return num(v, "market.dividends_ntm_per_share")
    return ntm(values, d, label, mes)


def point_in_time(values_ye: dict[int, float], d: dt.date, label: str = "", mes: int = 12) -> float:
    """Interpolación lineal de un saldo de balance entre cierres de año."""
    y = fy_de(d, mes)
    prev, cur = values_ye.get(y - 1), values_ye.get(y)
    if prev is None or cur is None:
        raise ModelError(f"No hay saldos de {label or 'balance'} para interpolar al {d}")
    elapsed = 1 - remaining_fraction(d, mes)
    return prev + elapsed * (cur - prev)


def discount_schedule(d0: dt.date, years: list[int], mid_year: bool, mes: int = 12) -> list[tuple[float, float]]:
    """Para cada año proyectado: (fracción del flujo que corresponde después de d0, periodo de descuento en años)."""
    out = []
    for y in years:
        start = max(d0, fy_end(y - 1, mes))
        end = fy_end(y, mes)
        frac = max(0.0, min(1.0, (end - start).days / 365.0))
        t_end = max(0.0, (end - d0).days / 365.0)
        out.append((frac, t_end - frac / 2 if mid_year else t_end))
    return out


# --------------------------------------------------------------------------- macro y costo de capital
_MACRO_CACHE: dict | None = None


def load_macro() -> dict:
    global _MACRO_CACHE
    if _MACRO_CACHE is None:
        _MACRO_CACHE = load_yaml(MACRO_PATH) if MACRO_PATH.exists() else {}
    return _MACRO_CACHE


def macro_value(path: str, warnings: list) -> float:
    m = load_macro()
    node: Any = m | {"mercados": claves_de_pais(m.get("mercados"))} if path.startswith("mercados.") else m
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    if node is None:
        raise ModelError(
            f"El supuesto macro '{path}' no está capturado en research/macro/supuestos_macro.yaml. "
            "Pide al macro-economist que lo actualice, o captura el valor explícito en 'valuation' con justificación."
        )
    estado = m.get("estado")
    if estado != "vigente":
        msg = f"Supuestos macro en estado '{estado}' (no 'vigente'); revisar con el macro-economist"
        if msg not in warnings:
            warnings.append(msg)
    if path.startswith(("mercados.", "divisas.")):
        node = num(node, f"supuestos_macro.yaml: {path}")
        if not path.rsplit(".", 1)[1].startswith("por_usd") and not -0.5 < node < 1:
            raise ModelError(f"supuestos_macro.yaml: {path} = {node}: captúralo en decimales (4% es 0.04)")
    return float(node)


def resolve(val: dict, key: str, macro_path: str, warnings: list, default="macro") -> tuple[float, str]:
    v = val.get(key, default)
    if v == "macro":
        return macro_value(macro_path, warnings), f"macro:{macro_path}"
    return num(v, f"valuation.{key}"), "modelo"


# --------------------------------------------------------------------------- país y moneda
def pais_de(meta: dict, market: dict) -> str:
    """País de riesgo del modelo (`meta.country`, ISO de dos letras); MX si no se declara y el modelo es de los de siempre.

    Sin MXN de por medio no se supone México: un modelo en USD con precio en USD cargaría riesgo país mexicano en silencio."""
    p = meta.get("country")
    ccy, pccy = meta.get("currency", "MXN"), market.get("price_currency", "MXN")
    for m in (ccy, pccy):
        if not isinstance(m, str) or not re.fullmatch(r"[A-Z]{3}", m) or m == "GBX":
            raise ModelError(f"Moneda no válida: {m!r} (código ISO de tres letras, p. ej. MXN, USD, EUR; los precios en peniques van en GBP)")
    if p is None:
        if (ccy, pccy) not in (("MXN", "MXN"), ("USD", "MXN")):
            raise ModelError(f"Falta 'meta.country' (código ISO del país de riesgo, p. ej. US): el modelo está en {ccy} con precio en {pccy}")
        return "MX"
    if p is False:   # YAML lee NO (Noruega) sin comillas como falso
        p = "NO"
    if not isinstance(p, str) or not re.fullmatch(r"[A-Z]{2}", p):
        raise ModelError(f"'meta.country' debe ser un código ISO de dos letras mayúsculas (recibido: {p!r})")
    return p


def _por_usd(ccy: str, plazo: str, warnings: list) -> float:
    """Unidades de `ccy` por dólar; `plazo` = spot | 12m."""
    if ccy == "USD":
        return 1.0
    v = macro_value(f"mercado.usdmxn_{plazo}" if ccy == "MXN" else f"divisas.{ccy}.por_usd_{plazo}", warnings)
    if v <= 0:
        raise ModelError(f"El tipo de cambio de {ccy} ({plazo}) debe ser mayor que cero")
    return v


def _inflacion_lp(val: dict, ccy: str, warnings: list) -> float:
    clave, ruta = {"MXN": ("inflation_mx", "largo_plazo.inflacion"), "USD": ("inflation_us", "largo_plazo.inflacion_eua")}.get(
        ccy, ("inflation_local", f"divisas.{ccy}.inflacion"))
    return resolve(val, clave, ruta, warnings)[0]


def ke_usd_de_la_casa(pais: str) -> float | None:
    """Ke nominal en USD que la casa fijó para un país distinto de México (`costo_capital.ke_usd_por_pais`), o None."""
    v = claves_de_pais((load_config().get("costo_capital") or {}).get("ke_usd_por_pais")).get(pais)
    if v is None:
        return None
    v = num(v, f"config.costo_capital.ke_usd_por_pais.{pais}")
    if not 0 < v < 1:
        raise ModelError(f"config.costo_capital.ke_usd_por_pais.{pais} fuera de rango: {v} (se espera una tasa, p. ej. 0.09)")
    return v


_KE_FIJO_CACHE: tuple | None = None


def ke_mxn_fijo_de_la_casa() -> float | None:
    """Ke nominal en MXN de la casa (`costo_capital.ke_mxn_fijo` en research/config.yaml), o None si no hay regla.

    Regla de la casa (decisión del usuario, 2026-12-16): el Ke es el mismo para todas las emisoras; la beta ya no entra
    en la valuación. Se relee solo cuando cambia el archivo de configuración (el Montecarlo llama miles de veces).
    """
    global _KE_FIJO_CACHE
    llave = (str(CONFIG_PATH), CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else None)
    if _KE_FIJO_CACHE is None or _KE_FIJO_CACHE[0] != llave:
        v = (load_config().get("costo_capital") or {}).get("ke_mxn_fijo")
        if v is not None:
            v = num(v, "config.costo_capital.ke_mxn_fijo")
            if not 0 < v < 1:
                raise ModelError(f"config.costo_capital.ke_mxn_fijo fuera de rango: {v} (se espera una tasa, p. ej. 0.15)")
        _KE_FIJO_CACHE = (llave, v)
    return _KE_FIJO_CACHE[1]


def cost_of_equity(val: dict, currency: str, warnings: list, pais: str = "MX") -> dict:
    """Costo de capital. Regla de la casa (2026-12-16): Ke fijo en MXN para todas las emisoras, si está configurado.

    Con `costo_capital.ke_mxn_fijo` en research/config.yaml:
       Ke_MXN = Ke de la casa; en modelos en USD, Ke_USD = (1 + Ke_MXN) x (1 + inflación EUA) / (1 + inflación MX) - 1.
       La prima específica (`specific_risk_premium`, en USD) se suma al Ke equivalente en USD: por regla es 0 en los
       modelos y solo la usa el Montecarlo para el choque de costo de capital. El marco de Damodaran de abajo se sigue
       calculando y se reporta como referencia (`ke_capm`), pero no entra en la valuación.

    Sin regla (None): marco de Damodaran, aplicado de forma consistente.

    1) En USD:  Ke_USD = rf USD ajustada (T-bond - diferencial de EUA, misma fecha que la ERP) + beta x ERP madura + lambda x prima país (CRP)
       - ERP madura: ERP implícita del S&P 500 (Damodaran, actualización mensual).
       - CRP México: diferencial de incumplimiento soberano x (sigma acciones / sigma bonos), tabla de Damodaran.
       - lambda: exposición de la emisora al riesgo país. Por defecto = beta ("enfoque beta" de Damodaran);
         se puede capturar `country_risk_lambda` (p. ej. < 1 para emisoras con ingresos mayormente fuera de México).
    2) En MXN: Ke_MXN = (1 + Ke_USD) x (1 + inflación MX) / (1 + inflación EUA) - 1, con inflaciones de largo plazo.
       No se usa el M Bono como tasa libre de riesgo (incluye primas por plazo/inflación que no son riesgo de capital).

    Otro país: la prima país es la suya (`mercados.<país>.prima_riesgo_pais`) y el Ke fijo en MXN NO se aplica, porque ya trae el
    riesgo de México; la casa puede fijar un Ke en USD por país (`costo_capital.ke_usd_por_pais`). Otra moneda: el Ke en USD se
    lleva a ella con su inflación de largo plazo (`divisas.<moneda>.inflacion`), igual que a MXN.
    """
    for legacy in ("equity_risk_premium",):
        if legacy in val:
            raise ModelError(f"'valuation.{legacy}' ya no se usa: la casa aplica Damodaran (mature_erp + country_risk_premium)")
    rf, rf_src = resolve(val, "risk_free_usd", "damodaran.rf_usd_ajustada", warnings)
    erp_m, erp_src = resolve(val, "mature_erp", "damodaran.erp_madura", warnings)
    crp, crp_src = resolve(val, "country_risk_premium", "damodaran.prima_riesgo_pais_mexico" if pais == "MX"
                           else f"mercados.{pais}.prima_riesgo_pais", warnings)
    beta = num(val.get("beta"), "valuation.beta")
    lam_v = val.get("country_risk_lambda", "beta")
    lam = beta if lam_v == "beta" else num(lam_v, "valuation.country_risk_lambda")
    srp = num(val.get("specific_risk_premium", 0.0), "valuation.specific_risk_premium")
    ke_capm_usd = rf + beta * erp_m + lam * crp + srp
    fijo = ke_mxn_fijo_de_la_casa() if pais == "MX" else None
    fijo_usd = ke_usd_de_la_casa(pais) if pais != "MX" else None
    pi_mx = pi_us = None
    if currency == "MXN" or fijo is not None:
        pi_mx = _inflacion_lp(val, "MXN", warnings)
    if currency != "USD" or fijo is not None:
        pi_us = _inflacion_lp(val, "USD", warnings)
    ke_usd = ke_capm_usd if fijo is None else (1 + fijo) * (1 + pi_us) / (1 + pi_mx) - 1 + srp
    if fijo_usd is not None:
        ke_usd = fijo_usd + srp
    out = {"rf": rf, "rf_src": rf_src, "erp_mature": erp_m, "erp_src": erp_src, "crp": crp, "crp_src": crp_src,
           "lambda": lam, "beta": beta, "srp": srp, "ke_usd": ke_usd, "erp": erp_m + crp, "ke_fijo_mxn": fijo,
           "ke_fijo_usd": fijo_usd, "pais": pais, "moneda": currency}
    if currency == "USD":
        out.update(ke=ke_usd, ke_capm=ke_capm_usd, infl_mx=pi_mx if fijo is not None else None,
                   infl_us=pi_us if fijo is not None else None)
    elif currency != "MXN":
        pi_x = _inflacion_lp(val, currency, warnings)
        a_x = (1 + pi_x) / (1 + pi_us)
        out.update(ke=(1 + ke_usd) * a_x - 1, ke_capm=(1 + ke_capm_usd) * a_x - 1, infl_mx=pi_mx, infl_us=pi_us, infl_local=pi_x)
    else:
        a_mxn = (1 + pi_mx) / (1 + pi_us)
        out.update(ke=(1 + ke_usd) * a_mxn - 1, ke_capm=(1 + ke_capm_usd) * a_mxn - 1, infl_mx=pi_mx, infl_us=pi_us)
    return out


def coe_rows(coe: dict) -> list:
    """Filas de la hoja de valuación con el desglose del costo de capital."""
    pais = "México" if coe.get("pais", "MX") == "MX" else coe["pais"]
    local = [KV(f"Inflación LP {coe['moneda']}", coe["infl_local"], "pct")] if coe.get("infl_local") is not None else []
    if coe.get("ke_fijo_usd") is not None:
        return [Section(f"Costo de capital (Ke directo de la casa para {pais}, en USD)"),
                KV("Ke de la casa en USD", coe["ke_fijo_usd"], "pct"),
                KV("Prima específica (se suma al Ke)", coe["srp"], "pct"),
                *([KV("Inflación LP EUA", coe["infl_us"], "pct")] if local else []), *local,
                KV("Ke usado en la valuación", coe["ke"], "pct", True), KV("Ke CAPM (referencia)", coe["ke_capm"], "pct")]
    if coe.get("ke_fijo_mxn") is not None:
        return [Section("Costo de capital (Ke directo de la casa, en MXN)"),
                KV("Ke de la casa en MXN", coe["ke_fijo_mxn"], "pct"),
                KV("Inflación LP México", coe["infl_mx"], "pct"), KV("Inflación LP EUA", coe["infl_us"], "pct"), *local,
                KV("Prima específica (se suma al Ke)", coe["srp"], "pct"),
                KV("Ke en USD (equivalente por diferencial de inflación)", coe["ke_usd"], "pct"),
                KV("Ke usado en la valuación", coe["ke"], "pct", True),
                Section("Referencia: CAPM de Damodaran (no entra en la valuación)"),
                KV("Tasa libre de riesgo USD ajustada (Damodaran)", coe["rf"], "pct"),
                KV("ERP madura (implícita S&P 500)", coe["erp_mature"], "pct"),
                KV(f"Prima de riesgo país {pais} (CRP)", coe["crp"], "pct"),
                KV("Beta", coe["beta"], "x"), KV("Lambda (exposición a riesgo país)", coe["lambda"], "x"),
                KV("Ke CAPM (referencia)", coe["ke_capm"], "pct")]
    rows = [Section("Costo de capital (Damodaran)"),
            KV("Tasa libre de riesgo USD ajustada (Damodaran)", coe["rf"], "pct"), KV("  Fuente", coe["rf_src"], "text"),
            KV("ERP madura (implícita S&P 500)", coe["erp_mature"], "pct"), KV("  Fuente", coe["erp_src"], "text"),
            KV(f"Prima de riesgo país {pais} (CRP)", coe["crp"], "pct"), KV("  Fuente", coe["crp_src"], "text"),
            KV("Beta", coe["beta"], "x"), KV("Lambda (exposición a riesgo país)", coe["lambda"], "x"),
            KV("Prima específica", coe["srp"], "pct"), KV("Ke en USD", coe["ke_usd"], "pct", True)]
    if local:
        rows += [KV("Inflación LP EUA", coe["infl_us"], "pct"), *local,
                 KV(f"Ke en {coe['moneda']} (diferencial de inflación)", coe["ke"], "pct", True)]
    elif coe.get("infl_mx") is not None:
        rows += [KV("Inflación LP México", coe["infl_mx"], "pct"), KV("Inflación LP EUA", coe["infl_us"], "pct"),
                 KV("Ke en MXN (diferencial de inflación)", coe["ke"], "pct", True)]
    return rows


def fx_rates(meta: dict, market: dict, val: dict, warnings: list) -> tuple[float, float]:
    """(fx spot, fx a 12 meses) para convertir de moneda de modelo a moneda de cotización.

    `valuation.fx_spot` y `fx_12m` son unidades de la moneda del precio por una de la del modelo; por omisión, el cruce por el dólar."""
    ccy, pccy = meta.get("currency", "MXN"), market.get("price_currency", "MXN")
    if ccy == pccy:
        return 1.0, 1.0
    def fx(clave: str, plazo: str) -> float:
        v = val.get(clave, "macro")
        return num(v, f"valuation.{clave}") if v != "macro" else _por_usd(pccy, plazo, warnings) / _por_usd(ccy, plazo, warnings)
    return fx("fx_spot", "spot"), fx("fx_12m", "12m")


def rating(total_return: float, cfg: dict) -> str:
    c = cfg["calificaciones"]
    if total_return >= c["compra_min_rendimiento"]:
        return "COMPRA"
    if total_return < c["venta_max_rendimiento"]:
        return "VENTA"
    return "MANTENER"


def blend_target(tps: dict[str, float], weights: dict) -> tuple[float, dict]:
    w = {k: num(v, f"valuation.weights.{k}") for k, v in (weights or {}).items() if v}
    unknown = set(w) - set(tps)
    if unknown:
        raise ModelError(f"Pesos para métodos inexistentes: {sorted(unknown)} (disponibles: {sorted(tps)})")
    if not w:
        raise ModelError("Define 'valuation.weights' (un peso por método; deben sumar 1)")
    total = sum(w.values())
    if abs(total - 1) > 1e-6:
        raise ModelError(f"Los pesos de valuación deben sumar 1.0 (suman {total:.3f})")
    return sum(tps[k] * wk for k, wk in w.items()), w


def market_block(market: dict, cfg: dict, warnings: list) -> tuple[float, dt.date]:
    price = num(market.get("price"), "market.price")
    d0 = as_date(market.get("price_date"), "market.price_date")
    age = (dt.date.today() - d0).days
    if age > cfg["alertas"]["dias_max_precio"]:
        warnings.append(f"Precio con {age} días de antigüedad ({d0}); actualizar antes de publicar")
    return price, d0


def gordon_checks(rate: float, g: float, cfg: dict, warnings: list, label: str, pais: str = "MX",
                  ccy: str = "MXN", val: dict | None = None) -> None:
    if rate - g < cfg["alertas"]["spread_minimo_wacc_g"] - 1e-12:
        raise ModelError(f"{label} ({rate:.2%}) menos g ({g:.2%}) es menor al spread mínimo de la casa")
    m = load_macro()
    if pais == "MX":
        lp = (m.get("largo_plazo") or {}).get("crecimiento_nominal")
    else:
        b, lp = claves_de_pais(m.get("mercados")).get(pais) or {}, None
        if b.get("crecimiento_nominal") is None or not b.get("moneda"):
            warnings.append(f"Sin tope para g terminal: captura mercados.{pais}.crecimiento_nominal y mercados.{pais}.moneda en el macro de la casa")
        else:   # el tope es nominal en la moneda del país; g, en la del modelo
            lp = macro_value(f"mercados.{pais}.crecimiento_nominal", warnings)
            if b["moneda"] != ccy:
                lp = (1 + lp) * (1 + _inflacion_lp(val or {}, ccy, warnings)) / (1 + _inflacion_lp({}, b["moneda"], warnings)) - 1
    if lp is not None and g > float(lp):
        warnings.append(f"g terminal ({g:.2%}) supera el crecimiento nominal de largo plazo del macro ({float(lp):.2%})")


def finalize_summary(*, meta, market, price, d0, tp, fv, dps_ntm_price, ke, methods, weights, cfg,
                     extra: dict) -> dict:
    dy = dps_ntm_price / price if price else None
    upside = tp / price - 1
    total = upside + (dy or 0)
    return {
        "ticker": meta.get("ticker"),
        "name": meta.get("name"),
        "sector": meta.get("sector"),
        "model_type": meta.get("model_type"),
        "analyst": meta.get("analyst"),
        "currency": meta.get("currency", "MXN"),
        "price_currency": market.get("price_currency", "MXN"),
        "units": meta.get("units", "millones"),
        "last_update": str(meta.get("last_update") or ""),
        "price": price,
        "price_date": d0.isoformat(),
        "fair_value_today": fv,
        "target_price": round(tp, 2),
        "target_date": (d0 + dt.timedelta(days=365)).isoformat(),
        "upside": upside,
        "dividend_yield_ntm": dy,
        "expected_total_return": total,
        "rating": rating(total, cfg),
        "cost_of_equity": ke,
        "target_by_method": methods,
        "weights": weights,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        **({"country": pais_de(meta, market)} if meta.get("country") not in (None, "MX") else {}),
        **({"fiscal_year_end_month": mes_cierre(meta)} if mes_cierre(meta) != 12 else {}),
        **extra,
    }
