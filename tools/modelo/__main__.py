"""CLI del motor de modelos.

    python -m tools.modelo correr  research/cobertura/<sector>/<TICKER>/modelo.yaml
    python -m tools.modelo validar research/cobertura/<sector>/<TICKER>/modelo.yaml
    python -m tools.modelo correr-todo [--sin-montecarlo]
    python -m tools.modelo montecarlo research/cobertura/<sector>/<TICKER>/modelo.yaml [--simulaciones N]
    python -m tools.modelo montecarlo-portafolio [--pesos research/estrategia/vistas_sectoriales.yaml]
    python -m tools.modelo sigma-margenes
    python -m tools.modelo sigma-ingresos
    python -m tools.modelo tablero
    python -m tools.modelo nuevo <TICKER> --sector <sector> --tipo corporativo|banco|fibra
    python -m tools.modelo exportar [--fecha-corte AAAA-MM-DD]
    python -m tools.modelo fotos --reconstruir
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

from .formato import fmt_pct
from . import run_model
from .core import REPO_ROOT, ModelError, load_yaml
from .salidas import write_outputs

COVERAGE = REPO_ROOT / "research" / "cobertura"
TEMPLATES = Path(__file__).parent / "plantillas"
SECTORES = ["consumo", "financiero", "telecom_medios", "materiales", "industriales", "fibras",
            "tecnologia", "salud", "energia", "servicios_publicos"]   # los cuatro últimos los cubre analyst-general


def cmd_correr(path: Path, quiet: bool = False, montecarlo: bool = True) -> int:
    try:
        data = load_yaml(path)
        res = run_model(data)
    except ModelError as e:
        print(f"ERROR en {path}: {e}", file=sys.stderr)
        return 1
    paths = write_outputs(res, path.parent / "output")
    if montecarlo:   # distribución del PO (output/montecarlo.json); siempre al día con el modelo que se acaba de correr
        try:
            from .montecarlo import escribir, simular
            mc = simular(data)
            paths["montecarlo"] = escribir(mc, path.parent / "output")
        except ModelError as e:
            print(f"ERROR en el Montecarlo de {path}: {e}", file=sys.stderr)
            return 1
    s = res.summary
    if not quiet:
        print(f"{s['ticker']}: {s['rating']} | precio {s['price']:,.2f} | PO {s['target_price']:,.2f} "
              f"| potencial {s['upside']:.1%} | rend. total {s['expected_total_return']:.1%}")
        for k, v in s["target_by_method"].items():
            print(f"  PO {k:<16} {v:>10,.2f}  (peso {s['weights'].get(k, 0):.0%})")
        for w in res.warnings:
            print(f"  ALERTA: {w}")
        if montecarlo:
            pc = mc["percentiles"]
            print(f"  Montecarlo ({mc['simulaciones']:,} sim.): PO P10 {pc['p10']:,.2f} | P50 {pc['p50']:,.2f} | "
                  f"P90 {pc['p90']:,.2f} | prob. COMPRA {mc['prob_recomendacion']['COMPRA']:.0%} / VENTA "
                  f"{mc['prob_recomendacion']['VENTA']:.0%}")
        for p in paths.values():
            print(f"  -> {p.relative_to(REPO_ROOT) if p.is_relative_to(REPO_ROOT) else p}")
    return 0


def cmd_validar(path: Path) -> int:
    from .montecarlo import bloque_modelo
    try:
        data = load_yaml(path)
        res = run_model(data)
        bloque_modelo(data)   # bloque opcional `montecarlo` (sin_rerating, commodities): claves y σ en la config
    except ModelError as e:
        print(f"NO VÁLIDO: {e}")
        return 1
    print(f"VÁLIDO: {res.summary['ticker']} ({len(res.proj_years)} años proyectados, {len(res.warnings)} alertas)")
    for w in res.warnings:
        print(f"  ALERTA: {w}")
    return 0


def model_files() -> list[Path]:
    return sorted(p for p in COVERAGE.glob("*/*/modelo.yaml"))


def cmd_montecarlo(path: Path, n: int | None) -> int:
    from .montecarlo import escribir, simular
    try:
        mc = simular(load_yaml(path), n=n)
    except ModelError as e:
        print(f"ERROR en {path}: {e}", file=sys.stderr)
        return 1
    out = escribir(mc, path.parent / "output")
    pc = mc["percentiles"]
    print(f"{mc['ticker']}: {mc['simulaciones']:,} simulaciones válidas de {mc['simulaciones_indice']:,} "
          f"({mc['descartadas']} re-sorteos idiosincráticos, {mc['descartadas_conjuntas']} nulas) | precio "
          f"{mc['precio']:,.2f} | PO base {mc['po_base']:,.2f}")
    print("  PO " + " | ".join(f"{k.upper()} {v:,.2f}" for k, v in pc.items()))
    print("  " + " | ".join(f"{k} {v:.0%}" for k, v in mc["prob_recomendacion"].items())
          + f" | PO > precio {mc['prob_po_sobre_precio']:.0%}")
    print("  Qué mueve el PO: " + ", ".join(f"{m['etiqueta']} {m['participacion']:.0%}" for m in mc["motores"][:4]))
    print(f"  -> {out.relative_to(REPO_ROOT) if out.is_relative_to(REPO_ROOT) else out}")
    return 0


def cmd_correr_todo(montecarlo: bool = True) -> int:
    t0 = time.perf_counter()
    files = model_files()
    errors = sum(cmd_correr(p, quiet=False, montecarlo=montecarlo) for p in files)
    print(f"{len(files)} modelos, {errors} con error ({time.perf_counter() - t0:,.0f} s)")
    return 1 if errors else 0


def cmd_montecarlo_portafolio(pesos: Path | None) -> int:
    from .montecarlo_portafolio import PESOS_DEFAULT, calcular, escribir, resumen_texto
    try:
        res = calcular(pesos or PESOS_DEFAULT)
    except ModelError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    out = escribir(res)
    print(resumen_texto(res))
    print(f"  -> {out.relative_to(REPO_ROOT) if out.is_relative_to(REPO_ROOT) else out}")
    return 0


def cmd_sigma_margenes() -> int:
    """σ de margen EBITDA por emisora y sector desde la historia de los modelos (propuesta para research/config.yaml)."""
    from .montecarlo import sigma_margenes
    r = sigma_margenes(model_files())
    print("σ de ln(margen_t / margen promedio) por emisora (corporativos; historical.ebitda / historical.revenue)")
    print(f"{'Sector':<16}{'Emisora':<10}{'Años':>5}{'Margen prom.':>14}{'σ':>9}  Omitidos")
    for f in sorted(r["emisoras"], key=lambda f: (f["sector"], f["ticker"])):
        sig = "-" if f["sigma"] is None else f"{f['sigma']:.2%}"
        prom = f"{f['promedio']:.1%}" if "promedio" in f else "-"
        print(f"{f['sector']:<16}{f['ticker']:<10}{len(f['anios']):>5}{prom:>14}{sig:>9}  "
              f"{', '.join(map(str, f['omitidos'])) or ''}")
    print(f"\nPor sector: mediana de sus emisoras, piso {r['piso']:.0%} y tope {r['tope']:.0%}")
    for sec, v in r["sectores"].items():
        print(f"  {sec:<16} {v['emisoras']:>2} emisoras | mediana {v['mediana']:.2%} -> σ {v['sigma']:.2%}")
    import datetime as _dt
    print(f"\nPropuesta (research/config.yaml, bloque montecarlo.corporativo; {_dt.date.today().isoformat()}):")
    print("  margen_ebitda_rel_por_sector: {" + ", ".join(f"{k}: {v['sigma']}" for k, v in r["sectores"].items()) + "}")
    return 0


def cmd_sigma_ingresos() -> int:
    """σ anual del crecimiento de ingresos por emisora y sector (propuesta para research/config.yaml)."""
    from .montecarlo import sigma_ingresos
    r = sigma_ingresos(model_files())
    print("σ de ln(ingresos_t / ingresos_t-1) por emisora (corporativos; historical.revenue)")
    print(f"{'Sector':<16}{'Emisora':<10}{'Años':>5}{'Crec. prom.':>13}{'σ':>9}  Omitidos")
    for f in sorted(r["emisoras"], key=lambda f: (f["sector"], f["ticker"])):
        sig = "-" if f["sigma"] is None else f"{f['sigma']:.2%}"
        prom = f"{f['promedio']:.1%}" if "promedio" in f else "-"
        print(f"{f['sector']:<16}{f['ticker']:<10}{len(f['anios']):>5}{prom:>13}{sig:>9}  "
              f"{', '.join(map(str, f['omitidos'])) or ''}")
    print(f"\nPor sector: mediana de sus emisoras, piso {r['piso']:.0%} y tope {r['tope']:.0%}")
    for sec, v in r["sectores"].items():
        print(f"  {sec:<16} {v['emisoras']:>2} emisoras | mediana {v['mediana']:.2%} -> σ {v['sigma']:.2%}")
    import datetime as _dt
    print(f"\nPropuesta (research/config.yaml, bloque montecarlo.corporativo; {_dt.date.today().isoformat()}):")
    print("  crecimiento_ingresos_anual_por_sector: {" + ", ".join(f"{k}: {v['sigma']}" for k, v in r["sectores"].items()) + "}")
    return 0


def cmd_tablero() -> int:
    from .envio import _universo_por_ticker
    uni_path = REPO_ROOT / "research" / "universo.yaml"
    universo = _universo_por_ticker(uni_path) if uni_path.exists() else {}
    rows = []
    for p in sorted(COVERAGE.glob("*/*/output/resumen.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        r["cobertura"] = (universo.get(r["ticker"]) or {}).get("estado", "sin_universo")
        rows.append(r)
    aprobadas = [r for r in rows if r["cobertura"] == "cubierta"]
    import datetime as _dt
    dias_max = (load_yaml(REPO_ROOT / "research" / "config.yaml").get("alertas") or {}).get("dias_max_precio", 10)
    out_md = REPO_ROOT / "research" / "tablero.md"
    out_json = REPO_ROOT / "research" / "tablero.json"
    out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    pct = fmt_pct  # noqa: E731
    mon = lambda r: "" if r.get("price_currency", "MXN") == "MXN" else r["price_currency"] + " "  # noqa: E731
    mx = lambda v: "-" if v is None else f"{v:.1f}x"  # noqa: E731
    lines = ["# Tablero de cobertura", "",
             "*Generado con `python -m tools.modelo tablero` a partir de `output/resumen.json` de cada emisora.*", "",
             f"Emisoras con modelo: **{len(rows)}** (aprobadas: **{len(aprobadas)}**). El resumen por sector solo cuenta la "
             "cobertura aprobada (`cubierta` en `research/universo.yaml`); las demás son propuestas en revisión.", ""]
    by_sector: dict[str, list] = {}
    for r in aprobadas:
        by_sector.setdefault(r.get("sector") or "sin_sector", []).append(r)
    lines += ["## Resumen por sector", "", "| Sector | Emisoras | Compra | Mantener | Venta | Rend. total mediano | Rend. total ponderado por valor de mercado |",
              "|---|---|---|---|---|---|---|"]
    for sec, rs in sorted(by_sector.items()):
        trs = sorted(r["expected_total_return"] for r in rs)
        med = trs[len(trs) // 2] if len(trs) % 2 else (trs[len(trs) // 2 - 1] + trs[len(trs) // 2]) / 2
        caps = [r.get("market_cap") or 0 for r in rs]
        una = len({r.get("price_currency", "MXN") for r in rs}) == 1   # valores de mercado en monedas distintas no se suman
        wavg = sum(r["expected_total_return"] * c for r, c in zip(rs, caps)) / sum(caps) if sum(caps) and una else None
        cnt = lambda k: sum(1 for r in rs if r["rating"] == k)  # noqa: E731
        lines.append(f"| {sec} | {len(rs)} | {cnt('COMPRA')} | {cnt('MANTENER')} | {cnt('VENTA')} | {pct(med)} | {pct(wavg)} |")
    lines += ["", "## Detalle por emisora", "",
              "| Sector | Emisora | Cobertura | Recom. | Precio | PO 12m | Potencial | Div. NTM | Rend. total | P/U NTM | VE/EBITDA NTM | Fecha precio | Alertas |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r.get("sector") or "", -r["expected_total_return"])):
        cob = {"cubierta": "aprobada", "en_proceso": "en revisión"}.get(r["cobertura"], f"sin cobertura ({r['cobertura']})")
        edad = (_dt.date.today() - _dt.date.fromisoformat(str(r["price_date"]))).days
        n_alertas = len(r.get("warnings", [])) + (1 if edad > dias_max else 0)
        alerta_txt = f"{n_alertas}" + (f" (precio de {edad} días)" if edad > dias_max else "")
        lines.append(f"| {r.get('sector')} | {r['ticker']} | {cob} | {r['rating']} | {mon(r)}{r['price']:,.2f} | {mon(r)}{r['target_price']:,.2f} | "
                     f"{pct(r['upside'])} | {pct(r.get('dividend_yield_ntm'))} | {pct(r['expected_total_return'])} | "
                     f"{mx(r.get('pe_ntm') or r.get('p_ffo_ntm'))} | {mx(r.get('ev_ebitda_ntm'))} | {r['price_date']} | "
                     f"{alerta_txt} |")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Tablero con {len(rows)} emisoras -> {out_md.relative_to(REPO_ROOT)}")
    return 0


def cmd_nuevo(ticker: str, sector: str, tipo: str, pais: str | None = None, moneda: str = "MXN", moneda_precio: str | None = None,
              cierre: int = 12) -> int:
    if sector not in SECTORES:
        print(f"Sector inválido '{sector}'. Opciones: {', '.join(SECTORES)}")
        return 1
    tpl = TEMPLATES / f"{tipo}.yaml"
    if not tpl.exists():
        print(f"Tipo inválido '{tipo}'. Opciones: corporativo, banco, fibra")
        return 1
    from .core import mes_cierre, pais_de
    try:
        pais = pais_de({"country": pais, "currency": moneda}, {"price_currency": moneda_precio or moneda})
        mes_cierre({"fiscal_year_end_month": cierre})
    except ModelError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    uni = REPO_ROOT / "research" / "universo.yaml"
    en = {s: [e.get("ticker") for e in (b or {}).get("emisoras") or []] for s, b in ((load_yaml(uni) if uni.exists() else {}).get("sectores") or {}).items()}
    choca = [s for s, ts in en.items() if s != sector and ticker.upper() in ts] + [
        p.parent.name for p in COVERAGE.glob(f"*/{ticker.upper()}") if p.parent.name != sector]
    if choca or (pais != "MX" and any(ticker.upper() in ts for ts in en.values()) and not ticker.upper().endswith("." + pais)):
        print(f"ERROR: la clave {ticker.upper()} ya existe en el universo o la cobertura ({', '.join(choca) or sector}). Si es otra empresa, "
              f"usa un sufijo: {ticker.upper()}.{pais}", file=sys.stderr)
        return 1
    d = COVERAGE / sector / ticker.upper()
    if (d / "modelo.yaml").exists():
        print(f"Ya existe {d.relative_to(REPO_ROOT)}/modelo.yaml; no se sobrescribe")
        return 1
    (d / "reportes").mkdir(parents=True, exist_ok=True)
    text = tpl.read_text(encoding="utf-8").replace("__TICKER__", ticker.upper()).replace("__SECTOR__", sector)
    if (pais, moneda, moneda_precio or moneda, cierre) != ("MX", "MXN", "MXN", 12):
        extra = f'  country: "{pais}"\n' + (f"  fiscal_year_end_month: {cierre}\n" if cierre != 12 else "")
        if pais != "MX":
            text = re.sub(r"(?m)^(  marginal_tax_rate:) 0\.30", r"\1 null", text)
        text = re.sub(r"(?m)^(  currency:) MXN\b", rf"\1 {moneda}", text, count=1)
        text = re.sub(r"(?m)^(  price_currency:) MXN\b", rf"\1 {moneda_precio or moneda}", text, count=1)
        text = re.sub(r"(?m)^(  units: )", lambda m: extra + m.group(1), text, count=1)
    (d / "modelo.yaml").write_text(text, encoding="utf-8")
    for name in ("notas.md", "fuentes.md"):
        src = REPO_ROOT / "templates" / f"emisora_{name}"
        if src.exists() and not (d / name).exists():
            (d / name).write_text(src.read_text(encoding="utf-8").replace("__TICKER__", ticker.upper()), encoding="utf-8")
    print(f"Creado {d.relative_to(REPO_ROOT)}/ (modelo.yaml, notas.md, fuentes.md, reportes/)")
    return 0


def cmd_exportar(fecha_corte: str | None) -> int:
    from .envio import EnvioError, exportar
    try:
        env, path, nuevo = exportar(fecha_corte)
    except EnvioError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"Envío {env['id']}: {len(env['emisoras'])} emisoras aprobadas, {len(env['excluidas'])} excluidas")
    for x in env["excluidas"]:
        print(f"  excluida {x['ticker']}: {x['motivo']}")
    if not env["equipo"].get("modelo_llm"):
        print("  AVISO: equipo.modelo_llm vacío en research/equipo.yaml (lo declara el operador)")
    print(f"  -> {path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path}"
          f" ({'nueva foto' if nuevo else 'sin cambios: ya existía'})")
    return 0


def cmd_fotos() -> int:
    from .envio import DB_PATH, reconstruir_fotos
    n = reconstruir_fotos()
    print(f"{n} envíos cargados -> {DB_PATH.relative_to(REPO_ROOT)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.modelo", description="Motor de modelos financieros")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("correr", "validar"):
        sp = sub.add_parser(name)
        sp.add_argument("ruta", type=Path)
        if name == "correr":
            sp.add_argument("--sin-montecarlo", action="store_true")
    sp = sub.add_parser("correr-todo")
    sp.add_argument("--sin-montecarlo", action="store_true")
    sp = sub.add_parser("montecarlo", help="Distribución del PO (output/montecarlo.json)")
    sp.add_argument("ruta", type=Path)
    sp.add_argument("--simulaciones", type=int, default=None)
    sp = sub.add_parser("montecarlo-portafolio", help="Simulación conjunta del portafolio modelo y del IPC")
    sp.add_argument("--pesos", type=Path, default=None, help="vistas_sectoriales.yaml (portafolio_modelo)")
    sub.add_parser("sigma-margenes", help="σ de margen EBITDA por sector desde la historia de los modelos")
    sub.add_parser("sigma-ingresos", help="σ anual del crecimiento de ingresos por sector desde la historia de los modelos")
    sub.add_parser("tablero")
    sp = sub.add_parser("nuevo")
    sp.add_argument("ticker")
    sp.add_argument("--sector", required=True, choices=SECTORES)
    sp.add_argument("--tipo", required=True, choices=["corporativo", "banco", "fibra"])
    sp.add_argument("--pais", default=None, help="país de riesgo, ISO de dos letras (US, BR, ES...); obligatorio si no es en pesos ni USD con precio en MXN")
    sp.add_argument("--moneda", default="MXN", help="moneda de los estados financieros")
    sp.add_argument("--moneda-precio", default=None, help="moneda del precio; por omisión, la de los estados financieros")
    sp.add_argument("--cierre-fiscal", type=int, default=12, help="mes en que cierra el año fiscal (1 a 12)")
    sp = sub.add_parser("exportar", help="Paquete de envío v1 con la cobertura aprobada + foto con fecha")
    sp.add_argument("--fecha-corte", default=None)
    sp = sub.add_parser("fotos", help="Reconstruye research/envios/fotos.sqlite desde los JSON")
    sp.add_argument("--reconstruir", action="store_true", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "correr":
        return cmd_correr(a.ruta, montecarlo=not a.sin_montecarlo)
    if a.cmd == "montecarlo":
        return cmd_montecarlo(a.ruta, a.simulaciones)
    if a.cmd == "montecarlo-portafolio":
        return cmd_montecarlo_portafolio(a.pesos)
    if a.cmd == "sigma-margenes":
        return cmd_sigma_margenes()
    if a.cmd == "sigma-ingresos":
        return cmd_sigma_ingresos()
    if a.cmd == "validar":
        return cmd_validar(a.ruta)
    if a.cmd == "correr-todo":
        return cmd_correr_todo(montecarlo=not a.sin_montecarlo)
    if a.cmd == "tablero":
        return cmd_tablero()
    if a.cmd == "exportar":
        return cmd_exportar(a.fecha_corte)
    if a.cmd == "fotos":
        return cmd_fotos()
    return cmd_nuevo(a.ticker, a.sector, a.tipo, a.pais, a.moneda, a.moneda_precio, a.cierre_fiscal)


if __name__ == "__main__":
    sys.exit(main())
