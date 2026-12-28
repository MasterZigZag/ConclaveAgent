"""Beta de regresión de la casa (regla aprobada por el usuario el 2026-11-29; índice ajustado el mismo día).

    python -m tools.beta WALMEX.MX [--guardar research/cobertura/consumo/WALMEX/fuentes]
    python -m tools.beta SAP.DE --pais DE        # otro mercado: índice de `mercados.DE.indice` en el macro, o --indice ^GDAXI

Método (replica el de Damodaran para sus betas por empresa):
- Regresiones MCO de rendimientos semanales (Yahoo Finance, precios ajustados) contra el **índice local (IPC, ^MXX)**,
  en MXN, a 2 y 5 años; beta de la casa = 2/3 × β(2 años) + 1/3 × β(5 años) (solo 2 años si no hay 5).
- En el marco de Damodaran la beta mide el riesgo relativo a la empresa promedio del mercado local y la prima país
  (CRP × λ) captura el riesgo de México; por eso el índice es el local. La beta contra MSCI Emerging Markets (EEM,
  en USD) se reporta solo como referencia: el IPC tiene β ≈ 0.4 y R² ≈ 0.2 contra EEM (nov-2026), lo que hace esas
  regresiones poco informativas para emisoras mexicanas.
- Se reportan error estándar, R² y la beta ajustada de Blume (0.67β + 0.33) como cruce.
- **Prueba contra 1 (regla de la casa, 2026-12-09, decisión del usuario):** si la beta de la casa es
  significativamente distinta de 1 (prueba t bilateral al 95%, |t| > 1.96) se usa la beta de la casa; si no, β = 1.
  Error estándar de la beta combinada con la covarianza de las ventanas anidadas (la de 2 años está dentro de la de 5:
  Cov(β2, β5) ≈ Var(β5)): Var = 4/9·EE2² + 5/9·EE5². Las excepciones de beta que existían (bottom-up, Dimson, proxy)
  pasan a β = 1 por decisión del usuario.
- **Excepciones del usuario** (`beta_excepciones` en `research/config.yaml`): se reporta la beta de la
  regla y se aplica la de la excepción (`beta_regla` queda con la de la excepción; la de la regla va en
  `beta_regla_sin_excepcion`).
- **Otros mercados:** mismo método contra el índice local de la acción, en la moneda en que ambos cotizan. La referencia contra EEM solo se
  calcula para México.
La beta de regresión se compara siempre con la beta sectorial de Damodaran (betaemerg/betaGlobal); diferencias
grandes se explican en `notas.md` (liquidez, R² bajo, cambios de negocio).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo



def _agente_de_la_casa() -> str:
    """User-Agent que identifica a la casa (manual de research, 3.5: acceso honesto; nunca se imita un navegador)."""
    equipo = "casa"
    try:
        import yaml
        ruta = Path(__file__).resolve().parents[1] / "research" / "equipo.yaml"
        equipo = str((yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}).get("id") or equipo)
    except Exception:  # sin equipo.yaml o sin PyYAML: identificador genérico, igual de honesto
        pass
    return f"{equipo}-research/0.1 (python-urllib)"


UA = {"User-Agent": _agente_de_la_casa()}


MONEDAS: dict[str, str | None] = {}     # símbolo -> moneda en que cotiza, según Yahoo


def serie_semanal(simbolo: str, anos: int) -> dict[tuple[int, int], float]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(simbolo)}"
           f"?range={anos}y&interval=1wk")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        d = json.load(r)["chart"]["result"][0]
    MONEDAS[simbolo] = (d.get("meta") or {}).get("currency")
    try:        # la semana se cuenta con la hora de su bolsa: el lunes de Fráncfort todavía es domingo en UTC
        zona = ZoneInfo(d["meta"]["exchangeTimezoneName"])
    except Exception:
        zona = dt.timezone.utc
    ind = d["indicators"]
    precios = (ind.get("adjclose") or [{}])[0].get("adjclose") or ind["quote"][0]["close"]
    out = {}
    for ts, p in zip(d["timestamp"], precios):
        if p is not None:
            out[dt.datetime.fromtimestamp(ts, zona).isocalendar()[:2]] = float(p)
    return out


def rendimientos(precios: dict) -> dict:
    ks = sorted(precios)
    return {b: precios[b] / precios[a] - 1 for a, b in zip(ks, ks[1:]) if b[1] - a[1] in (1, -51, -52)}


def regresion(y: dict, x: dict) -> dict:
    ks = sorted(set(y) & set(x))
    n = len(ks)
    if n < 30:
        raise SystemExit(f"Solo {n} semanas en común; se requieren al menos 30")
    ys, xs = [y[k] for k in ks], [x[k] for k in ks]
    my, mx = sum(ys) / n, sum(xs) / n
    sxx = sum((a - mx) ** 2 for a in xs)
    sxy = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    beta = sxy / sxx
    alfa = my - beta * mx
    res = [b - alfa - beta * a for a, b in zip(xs, ys)]
    sse = sum(e * e for e in res)
    syy = sum((b - my) ** 2 for b in ys)
    se = math.sqrt(sse / (n - 2) / sxx)
    return {"beta": beta, "beta_blume": 0.67 * beta + 0.33, "error_estandar": se, "r2": 1 - sse / syy, "semanas": n,
            "desde": f"{ks[0][0]}-S{ks[0][1]:02d}", "hasta": f"{ks[-1][0]}-S{ks[-1][1]:02d}"}


T_CRITICO = 1.96


def prueba_vs_uno(beta_casa: float, ee_2y: float, ee_5y: float | None) -> dict:
    """Regla de la casa (2026-12-09): β de la casa si |t| > 1.96 contra H0: β = 1; si no, β = 1."""
    ee = math.sqrt(4 / 9 * ee_2y ** 2 + 5 / 9 * ee_5y ** 2) if ee_5y is not None else ee_2y
    t = (beta_casa - 1) / ee
    significativa = abs(t) > T_CRITICO
    return {"error_estandar_casa": ee, "t_vs_1": t, "significativa_vs_1": significativa,
            "beta_regla": beta_casa if significativa else 1.0}


CONFIG = Path(__file__).resolve().parents[1] / "research" / "config.yaml"
MACRO = CONFIG.parent / "macro" / "supuestos_macro.yaml"


def aplicar_excepcion(out: dict, simbolo: str, excepciones: dict | None) -> dict:
    """Si el usuario fijó una excepción para el símbolo, la aplica y conserva la beta de la regla para la evidencia."""
    exc = (excepciones or {}).get(simbolo)
    if not exc:
        return out
    out = dict(out)
    out["beta_regla_sin_excepcion"] = out["beta_regla"]
    out["beta_regla"] = float(exc["beta"])
    out["beta_excepcion"] = {k: str(v) if k == "fecha" else v for k, v in exc.items()}
    return out


def excepciones_de_la_casa() -> dict:
    import yaml
    try:
        return (yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("beta_excepciones") or {}
    except FileNotFoundError:
        return {}


def indice_local(simbolo: str, pais: str | None, indice: str | None) -> str:
    """Símbolo de Yahoo del índice contra el que se mide la beta. Fuera de México nunca se supone: se pide o sale del macro de la casa."""
    if indice:
        return indice
    if simbolo.endswith(".MX") and pais in (None, "MX"):
        return "^MXX"
    if not pais or pais == "MX":
        raise SystemExit(f"{simbolo} no cotiza en la BMV: indica --pais (con `mercados.<país>.indice` en el macro) o --indice")
    import yaml
    from tools.modelo.core import claves_de_pais
    macro = yaml.safe_load(MACRO.read_text(encoding="utf-8")) or {}
    v = (claves_de_pais(macro.get("mercados")).get(pais) or {}).get("indice")
    if not v:
        raise SystemExit(f"Falta `mercados.{pais}.indice` en research/macro/supuestos_macro.yaml (símbolo de Yahoo), o usa --indice")
    return str(v)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.beta")
    ap.add_argument("simbolo", help="símbolo de Yahoo, p. ej. WALMEX.MX, GFNORTEO.MX, FUNO11.MX")
    ap.add_argument("--guardar", type=Path, help="carpeta donde guardar beta_<simbolo>.json como evidencia")
    ap.add_argument("--pais", help="país de la acción, ISO de dos letras (por omisión, México para símbolos .MX)")
    ap.add_argument("--indice", help="símbolo de Yahoo del índice local, en la misma moneda que la acción (p. ej. ^GSPC)")
    a = ap.parse_args(argv)
    ind = indice_local(a.simbolo, a.pais, a.indice)
    mx = ind == "^MXX"
    ipc5 = serie_semanal(ind, 5)
    acc5 = serie_semanal(a.simbolo, 5)
    m_acc, m_ind = MONEDAS.get(a.simbolo), MONEDAS.get(ind)
    if m_acc and m_ind and m_acc.upper()[:2] != m_ind.upper()[:2]:      # GBp y GBP son la misma
        raise SystemExit(f"{a.simbolo} cotiza en {m_acc} y {ind} en {m_ind}: usa la acción en su bolsa local, o un índice en {m_acc} con --indice")
    corte = sorted(acc5)[-105] if len(acc5) > 105 else sorted(acc5)[0]
    acc2 = {k: v for k, v in acc5.items() if k >= corte}
    r2y = regresion(rendimientos(acc2), rendimientos(ipc5))
    try:
        r5y = regresion(rendimientos(acc5), rendimientos(ipc5)) if r2y["semanas"] + 52 < len(acc5) else None
    except SystemExit:
        r5y = None
    beta = (2 / 3) * r2y["beta"] + (1 / 3) * r5y["beta"] if r5y else r2y["beta"]
    em = None
    if mx:
        fx = serie_semanal("MXN=X", 2)
        usd = {k: p / fx[k] for k, p in acc2.items() if k in fx}
        em = regresion(rendimientos(usd), rendimientos(serie_semanal("EEM", 2)))
    out = {"simbolo": a.simbolo, "fecha_calculo": dt.date.today().isoformat(), "fuente": "Yahoo Finance (query1 chart API)",
           "metodo": "Damodaran: 2/3 β 2 años + 1/3 β 5 años, semanales vs " + ("IPC (^MXX) en MXN" if mx else f"{ind} en moneda local"),
           "beta_casa": beta, "beta_blume": 0.67 * beta + 0.33,
           **({"ipc_2y": r2y, "ipc_5y": r5y, "referencia_eem_usd_2y": em} if mx else {"indice": ind, "indice_2y": r2y, "indice_5y": r5y})}
    out.update(prueba_vs_uno(beta, r2y["error_estandar"], r5y["error_estandar"] if r5y else None))
    out = aplicar_excepcion(out, a.simbolo, excepciones_de_la_casa())
    print(f"{a.simbolo}: β casa {beta:.2f}  (2a {r2y['beta']:.2f} R² {r2y['r2']:.2f}"
          + (f"; 5a {r5y['beta']:.2f} R² {r5y['r2']:.2f}" if r5y else "; sin 5 años") + f")  Blume {out['beta_blume']:.2f}"
          + (f"  | ref. vs EEM (USD) {em['beta']:.2f} R² {em['r2']:.2f}" if em else f"  | índice {ind}"))
    print(f"  prueba vs 1: EE {out['error_estandar_casa']:.3f}, t {out['t_vs_1']:.2f} -> β regla {out['beta_regla']:.4f}"
          + ("" if out["significativa_vs_1"] else " (no significativa: β = 1)"))
    if "beta_excepcion" in out:
        print(f"  EXCEPCIÓN de la casa: β {out['beta_regla']:.4f} (regla: {out['beta_regla_sin_excepcion']:.4f}; "
              f"{out['beta_excepcion'].get('motivo', '')})")
    if a.guardar:
        a.guardar.mkdir(parents=True, exist_ok=True)
        p = a.guardar / f"beta_{a.simbolo.replace('.', '_').replace('^', '')}.json"
        p.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"  -> {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
