"""Modelo de FIBRAs / inmobiliarias de renta: ABR x ocupación x renta -> NOI -> FFO/AFFO -> distribuciones.

Valuación: descuento de distribuciones (DDM), NAV (NOI forward / cap rate) y rendimiento AFFO objetivo.
Balance: Propiedades de inversión + Caja + Otros activos netos (cuadre, constante) = Deuda + Patrimonio.
El capex de mantenimiento se capitaliza en propiedades; FFO = EBITDA - interés neto (FIBRAs no pagan ISR).
"""
from __future__ import annotations

import datetime as dt

from .core import (KV, coe_rows, ntm_dividend, ModelError, Result, Row, Section, avg, blend_target, cagr, cost_of_equity, discount_schedule,
                   div, finalize_summary, fx_rates, gordon_checks, growth, hist_series, load_config, market_block, mes_cierre, pais_de,
                   ntm, num, point_in_time, proj_series, projection_setup, section)


def run(data: dict) -> Result:
    cfg = load_config()
    meta, market, hist = section(data, "meta"), section(data, "market"), section(data, "historical")
    asum, val = section(data, "assumptions"), section(data, "valuation")
    warnings: list[str] = []
    hy, py = projection_setup(meta, hist)
    nh, n = len(hy), len(py)
    ccy, pais, cierre = meta.get("currency", "MXN"), pais_de(meta, market), mes_cierre(meta)

    H = lambda k, req=True: hist_series(hist, k, nh, req)  # noqa: E731
    gla, occ, rev = H("gla_m2"), H("occupancy"), H("total_revenue")
    noi, ebitda, intr_h = H("noi"), H("ebitda"), H("net_interest_expense")
    mcap_h = H("maintenance_capex", False)
    ip, cash, debt, equity, cbfis = H("investment_properties"), H("cash"), H("total_debt"), H("equity"), H("cbfis")
    dpu_h = H("distribution_per_cbfi", False)
    mino_eq = [m if m is not None else 0.0 for m in H("minority_equity", False)]
    mino_ffo_h = [m if m is not None else 0.0 for m in H("minority_ffo", False)]
    other_net = equity[-1] + mino_eq[-1] + debt[-1] - ip[-1] - cash[-1]
    rev_per_occ = div(rev[-1], avg(gla[-2], gla[-1]) * avg(occ[-2], occ[-1]))
    if rev_per_occ is None:
        raise ModelError("No se puede calcular el ingreso por m² ocupado del último año (revisa gla_m2/occupancy)")

    A = lambda k, d=None, note=None: proj_series(asum, k, n, d, warnings, note)  # noqa: E731
    g_gla, occ_p, g_rent = A("gla_growth"), A("occupancy"), A("rent_growth")
    noi_m = A("noi_margin", div(noi[-1], rev[-1]), "margen NOI del último histórico")
    admin = A("admin_pct_revenue", div(noi[-1] - ebitda[-1], rev[-1]), "gasto administrativo/ingresos del último histórico")
    kd, cash_y = A("cost_of_debt"), A("cash_yield")
    mcapex_pct = A("maintenance_capex_pct_noi")
    dev_capex, reval = A("development_capex", 0.0), A("property_revaluation", 0.0)
    payout, debt_chg = A("payout_affo"), A("debt_change", 0.0)
    eq_iss, cbfi_chg = A("equity_issuance", 0.0), A("cbfi_change", 0.0)
    mino_pct = A("minority_pct_ffo", 0.0)   # participación de minoritarios en FFO/AFFO y revaluación (vehículos consolidados)

    P = {k: [] for k in ["gla", "occ", "rpo", "rev", "noi", "ebitda", "int", "ffo", "mcapex", "affo", "dist", "cbfis",
                         "ffo_u", "affo_u", "dpu", "ip", "cash", "debt", "eq", "nav_u", "ltv", "check",
                         "ffo_tot", "mino_eq", "dist_m"]}
    pr = dict(gla=gla[-1], occ=occ[-1], rpo=rev_per_occ, ip=ip[-1], cash=cash[-1], debt=debt[-1], eq=equity[-1],
              cb=cbfis[-1], me=mino_eq[-1])
    for i in range(n):
        gl = pr["gla"] * (1 + g_gla[i])
        rpo = pr["rpo"] * (1 + g_rent[i])
        rv = rpo * avg(pr["gla"], gl) * avg(pr["occ"], occ_p[i])
        no = rv * noi_m[i]
        eb = no - rv * admin[i]
        it = kd[i] * pr["debt"] - cash_y[i] * pr["cash"]
        ffo_tot = eb - it
        m = mino_pct[i]
        ffo = ffo_tot * (1 - m)
        mc = no * mcapex_pct[i]
        affo_tot = ffo_tot - mc
        affo = affo_tot * (1 - m)
        dist = max(affo, 0.0) * payout[i]
        dist_m = max(affo_tot * m, 0.0) * payout[i]
        cb = pr["cb"] + cbfi_chg[i]
        rv_amt = pr["ip"] * reval[i]
        ipv = pr["ip"] + rv_amt + dev_capex[i] + mc
        c = pr["cash"] + ffo_tot - mc - dev_capex[i] - dist - dist_m + debt_chg[i] + eq_iss[i]
        dbt = pr["debt"] + debt_chg[i]
        eq = pr["eq"] + ffo + rv_amt * (1 - m) - dist + eq_iss[i]
        me = pr["me"] + ffo_tot * m + rv_amt * m - dist_m
        check = (ipv + c + other_net) - (dbt + eq + me)
        if abs(check) > 1e-6 * max(1.0, abs(eq)):
            raise ModelError(f"El balance no cuadra en {py[i]} (diferencia {check:,.4f})")
        if c < 0:
            warnings.append(f"Caja negativa en {py[i]} ({c:,.0f}): falta financiamiento")
        cb_avg = avg(pr["cb"], cb)
        for k, v in dict(gla=gl, occ=occ_p[i], rpo=rpo, rev=rv, noi=no, ebitda=eb, int=it, ffo=ffo, mcapex=mc,
                         affo=affo, dist=dist, cbfis=cb, ffo_u=ffo / cb_avg, affo_u=affo / cb_avg, dpu=dist / cb_avg,
                         ip=ipv, cash=c, debt=dbt, eq=eq, nav_u=eq / cb, ltv=dbt / (ipv + c + other_net), ffo_tot=ffo_tot, mino_eq=me, dist_m=dist_m,
                         check=check).items():
            P[k].append(v)
        pr = dict(gla=gl, occ=occ_p[i], rpo=rpo, ip=ipv, cash=c, debt=dbt, eq=eq, cb=cb, me=me)

    years = hy + py
    ffo_tot_h = [None if None in (a, b) else a - b for a, b in zip(ebitda, intr_h)]
    ffo_h = [None if f is None else f - mf for f, mf in zip(ffo_tot_h, mino_ffo_h)]
    affo_h = [None if None in (a, b) else a - b for a, b in zip(ffo_h, mcap_h)]
    full = {"gla": gla + P["gla"], "occ": occ + P["occ"], "rev": rev + P["rev"], "noi": noi + P["noi"],
            "ebitda": ebitda + P["ebitda"], "int": intr_h + P["int"], "ffo": ffo_h + P["ffo"],
            "mcapex": mcap_h + P["mcapex"], "affo": affo_h + P["affo"], "cbfis": cbfis + P["cbfis"],
            "ffo_u": [div(a, b) for a, b in zip(ffo_h, cbfis)] + P["ffo_u"],
            "affo_u": [div(a, b) for a, b in zip(affo_h, cbfis)] + P["affo_u"], "dpu": dpu_h + P["dpu"],
            "ip": ip + P["ip"], "mino_eq": mino_eq + P["mino_eq"], "ffo_tot": ffo_tot_h + P["ffo_tot"], "cash": cash + P["cash"], "debt": debt + P["debt"], "eq": equity + P["eq"],
            "nav_u": [div(a, b) for a, b in zip(equity, cbfis)] + P["nav_u"]}
    by_year = lambda k: {y: v for y, v in zip(years, full[k]) if v is not None}  # noqa: E731
    nd = [None if None in (a, b) else a - b for a, b in zip(full["debt"], full["cash"])]

    # ------------------------------------------------------------------ valuación
    price, d0 = market_block(market, cfg, warnings)
    target_date = d0 + dt.timedelta(days=365)
    fx_spot, fx_12m = fx_rates(meta, market, val, warnings)
    coe = cost_of_equity(val, ccy, warnings, pais)
    ke = coe["ke"]
    g = num(val.get("terminal_growth"), "valuation.terminal_growth")
    gordon_checks(ke, g, cfg, warnings, "Ke", pais, ccy, val)
    sh0 = num(market.get("shares_outstanding", cbfis[-1]), "market.shares_outstanding")
    sched = discount_schedule(d0, py, mid_year=bool(val.get("mid_year", True)), mes=cierre)

    def ddm(k: float, gg: float) -> dict:
        pv = [P["dpu"][i] * fr / (1 + k) ** t for i, (fr, t) in enumerate(sched)]
        tv = P["dpu"][-1] * (1 + gg) / (k - gg)
        pv_tv = tv / (1 + k) ** sched[-1][1]
        return dict(pv=pv, tv=tv, pv_tv=pv_tv, per_share=sum(pv) + pv_tv)

    base = ddm(ke, g)
    dpu_ntm = ntm_dividend(market, by_year("dpu"), d0, "distribución", mes=cierre)
    tps = {"ddm": (base["per_share"] * (1 + ke) - dpu_ntm) * fx_12m}
    if val.get("cap_rate") is not None:
        cap = num(val["cap_rate"], "valuation.cap_rate")
        noi_fwd = ntm(by_year("noi"), target_date, "NOI", mes=cierre)
        nd_t = point_in_time({y: v for y, v in zip(years, nd) if v is not None}, target_date, "deuda neta", mes=cierre)
        cb_t = point_in_time(by_year("cbfis"), target_date, "CBFIs", mes=cierre)
        mi_t = point_in_time(by_year("mino_eq"), target_date, "minoritario", mes=cierre)
        nd_adj = num(val.get("net_debt_adjustment", 0.0), "valuation.net_debt_adjustment")   # juicio de la casa
        nav_t = (noi_fwd / cap - nd_t - nd_adj + other_net - mi_t) / cb_t
        tps["nav"] = nav_t * fx_12m
    else:
        cap = nav_t = None
    affo_t = ntm(by_year("affo_u"), target_date, "AFFO por CBFI", mes=cierre)
    if val.get("affo_yield_target") is not None:
        tps["affo_yield"] = affo_t / num(val["affo_yield_target"], "valuation.affo_yield_target") * fx_12m
    tp, weights = blend_target(tps, val.get("weights"))

    price_m = price / fx_spot
    noi_ntm = ntm(by_year("noi"), d0, "NOI", mes=cierre)
    nd0 = num(market.get("net_debt", nd[nh - 1]), "market.net_debt")
    mi0 = num(market.get("minority_interest", mino_eq[-1]), "market.minority_interest")
    implied_cap = noi_ntm / (price_m * sh0 + nd0 + mi0)
    steps = [-0.01, -0.005, 0.0, 0.005, 0.01]
    sens = {"row_label": "Ke", "col_label": "g", "rows": [ke + s for s in steps], "cols": [g + s for s in steps],
            "values": [[(ddm(ke + a, g + b)["per_share"] * fx_spot if ke + a - g - b > 0.005 else None)
                        for b in steps] for a in steps], "fmt": "ps"}

    blank = [None] * nh
    pct = lambda a, b: [div(x, y) for x, y in zip(a, b)]  # noqa: E731
    sheets = {
        "Supuestos": [
            Section("Supuestos de proyección"),
            Row("Crecimiento ABR", blank + g_gla, "pct"), Row("Ocupación (cierre)", blank + occ_p, "pct"),
            Row("Crecimiento ingreso por m² ocupado", blank + g_rent, "pct"), Row("Margen NOI", blank + noi_m, "pct"),
            Row("Gasto admin / ingresos", blank + admin, "pct"), Row("Costo de la deuda", blank + kd, "pct"),
            Row("Capex mantenimiento / NOI", blank + mcapex_pct, "pct"), Row("Capex de desarrollo", blank + dev_capex),
            Row("Revaluación de propiedades", blank + reval, "pct"), Row("Payout de AFFO", blank + payout, "pct"), Row("Minoritario / FFO", blank + mino_pct, "pct"),
            Row("Cambio neto en deuda", blank + debt_chg), Row("Emisión de capital", blank + eq_iss),
        ],
        "Operacion": [
            Section("Operación"),
            Row("ABR (m²)", full["gla"], bold=True), Row("  Crecimiento", growth(full["gla"]), "pct"),
            Row("Ocupación", full["occ"], "pct"),
            Row("Ingreso por m² ocupado", [None] * (nh - 1) + [rev_per_occ] + P["rpo"], "ps"),
        ],
        "Resultados": [
            Section("Resultados"),
            Row("Ingresos totales", full["rev"], bold=True), Row("  Crecimiento", growth(full["rev"]), "pct"),
            Row("NOI", full["noi"], bold=True), Row("  Margen NOI", pct(full["noi"], full["rev"]), "pct"),
            Row("EBITDA", full["ebitda"]), Row("  Margen EBITDA", pct(full["ebitda"], full["rev"]), "pct"),
            Row("Interés neto", full["int"]), Row("FFO consolidado", full["ffo_tot"]),
            Row("FFO atribuible", full["ffo"], bold=True),
            Row("Capex de mantenimiento", full["mcapex"]), Row("AFFO", full["affo"], bold=True),
            Section("Por CBFI"),
            Row("CBFIs (cierre)", full["cbfis"]), Row("FFO por CBFI", full["ffo_u"], "ps"),
            Row("AFFO por CBFI", full["affo_u"], "ps", True), Row("Distribución por CBFI", full["dpu"], "ps", True),
            Row("  Crecimiento distribución", growth(full["dpu"]), "pct"),
        ],
        "Balance": [
            Section("Balance (cierre de año)"),
            Row("Propiedades de inversión", full["ip"], bold=True), Row("Caja", full["cash"]),
            Row("Otros activos netos (cuadre)", [other_net] * len(years)), Row("Deuda total", full["debt"]),
            Row("Patrimonio controladora", full["eq"], bold=True),
            Row("Participación no controladora", full["mino_eq"]), Row("Comprobación (debe ser 0)", blank + P["check"]),
            Row("LTV (deuda / activos)", [div(d, (a + c + other_net)) if None not in (d, a, c) else None
                                          for d, a, c in zip(full["debt"], full["ip"], full["cash"])], "pct"),
            Row("Deuda neta / EBITDA", pct(nd, full["ebitda"]), "x"), Row("NAV contable por CBFI", full["nav_u"], "ps"),
        ],
        "Ratios": [
            Section("Rentabilidad"),
            # AFFO por CBFI sobre el NAV contable por CBFI promedio del año (rendimiento del patrimonio en efectivo)
            Row("AFFO / NAV contable", [None] + [div(full["affo_u"][i], avg(full["nav_u"][i - 1], full["nav_u"][i]))
                                                 for i in range(1, len(years))], "pct"),
            Section("Múltiplos a precio actual"),
            Row("P/FFO", [div(price_m, f) for f in full["ffo_u"]], "x"),
            Row("Rendimiento AFFO", [div(a, price_m) for a in full["affo_u"]], "pct"),
            Row("Rendimiento por distribución", [div(d, price_m) for d in full["dpu"]], "pct"),
            Row("Precio / NAV contable", [div(price_m, v) for v in full["nav_u"]], "x"),
        ],
        "Valuacion": [
            *coe_rows(coe), KV("g terminal de distribuciones", g, "pct"),
            Section("DDM"),
            KV("VP distribuciones", sum(base["pv"]), "ps"), KV("VP valor terminal", base["pv_tv"], "ps"),
            KV("Valor por CBFI hoy (moneda de modelo)", base["per_share"], "ps", True),
            Section("NAV"),
            KV("Cap rate objetivo", cap, "pct"), KV("NAV por CBFI a fecha objetivo", nav_t, "ps"),
            KV("Cap rate implícito a precio actual", implied_cap, "pct"),
            Section("Precio objetivo a 12 meses"),
            KV("Fecha objetivo", target_date.isoformat(), "text"),
            *[KV(f"PO método {k}", v, "ps") for k, v in tps.items()],
            *[KV(f"Peso {k}", v, "pct") for k, v in weights.items()],
            KV("Precio objetivo ponderado", tp, "ps", True),
        ],
    }
    proj_tbl = {str(y): {"revenue": P["rev"][i], "noi": P["noi"][i], "ffo_per_cbfi": P["ffo_u"][i],
                         "affo_per_cbfi": P["affo_u"][i], "dpu": P["dpu"][i], "ltv": P["ltv"][i]}
                for i, y in enumerate(py)}
    summary = finalize_summary(
        meta=meta, market=market, price=price, d0=d0, tp=tp, fv=base["per_share"] * fx_spot,
        dps_ntm_price=dpu_ntm * fx_spot, ke=ke, methods=tps, weights=weights, cfg=cfg,
        extra={"terminal_growth": g, "terminal_value_weight": div(base["pv_tv"], base["per_share"]), "market_cap": price * sh0,
               "p_ffo_ntm": div(price_m, ntm(by_year("ffo_u"), d0, "FFO", mes=cierre)),
               "affo_yield_ntm": div(ntm(by_year("affo_u"), d0, "AFFO", mes=cierre), price_m),
               "implied_cap_rate": implied_cap, "ltv_last": div(debt[-1], ip[-1] + cash[-1] + other_net),
               "dpu_cagr_5y": cagr(dpu_h[-1], P["dpu"][min(4, n - 1)], min(5, n)), "estimates": proj_tbl})
    return Result(meta=meta, hist_years=hy, proj_years=py, sheets=sheets, summary=summary, sensitivity=sens,
                  warnings=warnings)
