"""Modelo de bancos / grupos financieros: proyección por drivers + ingreso residual + P/VL justificado + P/U.

Ingresos = Margen financiero (MIN x activos productivos promedio) + comisiones + otros ingresos.
Utilidad antes de impuestos = ingresos - estimaciones preventivas (costo de riesgo x cartera promedio) - gastos.
Los gastos se modelan con el índice de eficiencia (gastos / ingresos totales).
"""
from __future__ import annotations

import datetime as dt

from .core import (KV, coe_rows, ntm_dividend, Result, Row, Section, avg, blend_target, cagr, cost_of_equity, discount_schedule, div,
                   finalize_summary, fx_rates, gordon_checks, growth, hist_series, load_config, market_block, mes_cierre, pais_de, ntm,
                   num, point_in_time, proj_series, projection_setup, section)


def run(data: dict) -> Result:
    cfg = load_config()
    meta, market, hist = section(data, "meta"), section(data, "market"), section(data, "historical")
    asum, val = section(data, "assumptions"), section(data, "valuation")
    warnings: list[str] = []
    hy, py = projection_setup(meta, hist)
    nh, n = len(hy), len(py)
    ccy, pais, cierre = meta.get("currency", "MXN"), pais_de(meta, market), mes_cierre(meta)

    H = lambda k, req=True: hist_series(hist, k, nh, req)  # noqa: E731
    loans, deposits, assets, ea = H("loans"), H("deposits"), H("total_assets"), H("earning_assets")
    equity, shares = H("equity"), H("shares")
    nii, fees, oth = H("net_interest_income"), H("fee_income"), H("other_income")
    opex, prov, ni_h = H("operating_expenses"), H("provisions"), H("net_income")
    tax_h, mino_h, dps_h = H("tax", False), H("minority_net_income", False), H("dps", False)

    A = lambda k, d=None, note=None: proj_series(asum, k, n, d, warnings, note)  # noqa: E731
    g_loans, g_dep, nim = A("loan_growth"), A("deposit_growth"), A("nim")
    l2a = A("loans_to_assets", div(loans[-1], assets[-1]), "cartera/activos del último histórico")
    ea2a = A("earning_assets_to_assets", div(ea[-1], assets[-1]), "activos productivos/activos del último histórico")
    g_fees, g_oth = A("fee_growth"), A("other_income_growth", 0.0)
    cti, cor, tax_rate = A("cost_to_income"), A("cost_of_risk"), A("tax_rate")
    mino_pct, payout = A("minority_pct_net_income", 0.0), A("payout_ratio")
    buyback, sh_chg = A("buybacks", 0.0), A("share_change", 0.0)
    rwa_density = asum.get("rwa_density")

    P = {k: [] for k in ["loans", "dep", "assets", "ea", "nii", "fees", "oth", "rev", "prov", "opex", "pbt", "tax",
                         "mino", "ni", "sh", "eps", "dps", "div", "eq", "bvps", "roe", "cet1"]}
    pr = dict(loans=loans[-1], dep=deposits[-1], assets=assets[-1], ea=ea[-1], fees=fees[-1], oth=oth[-1],
              eq=equity[-1], sh=shares[-1])
    for i in range(n):
        ln = pr["loans"] * (1 + g_loans[i])
        dp = pr["dep"] * (1 + g_dep[i])
        at = ln / l2a[i]
        e_a = at * ea2a[i]
        ii = nim[i] * avg(pr["ea"], e_a)
        fe = pr["fees"] * (1 + g_fees[i])
        ot = pr["oth"] * (1 + g_oth[i])
        rv = ii + fe + ot
        pv = cor[i] * avg(pr["loans"], ln)
        ox = cti[i] * rv
        pbt = rv - pv - ox
        tx = max(pbt, 0.0) * tax_rate[i]
        mn = (pbt - tx) * mino_pct[i]
        ni = pbt - tx - mn
        sh = pr["sh"] + sh_chg[i]
        dv = max(ni, 0.0) * payout[i]
        eq = pr["eq"] + ni - dv - buyback[i]
        cet1 = div(eq, at * float(rwa_density)) if rwa_density else None
        for k, v in dict(loans=ln, dep=dp, assets=at, ea=e_a, nii=ii, fees=fe, oth=ot, rev=rv, prov=pv, opex=ox,
                         pbt=pbt, tax=tx, mino=mn, ni=ni, sh=sh, eps=ni / avg(pr["sh"], sh),
                         dps=dv / avg(pr["sh"], sh), div=dv, eq=eq, bvps=eq / sh, roe=ni / avg(pr["eq"], eq),
                         cet1=cet1).items():
            P[k].append(v)
        if cet1 is not None and cet1 < 0.11:
            warnings.append(f"Capital/APR aproximado de {cet1:.1%} en {py[i]}: revisar payout vs requerimientos")
        pr = dict(loans=ln, dep=dp, assets=at, ea=e_a, fees=fe, oth=ot, eq=eq, sh=sh)

    years = hy + py
    rev_h = [None if None in (a, b, c) else a + b + c for a, b, c in zip(nii, fees, oth)]
    pbt_h = [None if None in (a, b, c) else a - b - c for a, b, c in zip(rev_h, prov, opex)]
    full = {"loans": loans + P["loans"], "dep": deposits + P["dep"], "assets": assets + P["assets"], "ea": ea + P["ea"],
            "nii": nii + P["nii"], "fees": fees + P["fees"], "oth": oth + P["oth"], "rev": rev_h + P["rev"],
            "prov": prov + P["prov"], "opex": opex + P["opex"], "pbt": pbt_h + P["pbt"], "tax": tax_h + P["tax"],
            "mino": mino_h + P["mino"], "ni": ni_h + P["ni"], "sh": shares + P["sh"],
            "eps": [div(a, b) for a, b in zip(ni_h, shares)] + P["eps"], "dps": dps_h + P["dps"],
            "eq": equity + P["eq"], "bvps": [div(a, b) for a, b in zip(equity, shares)] + P["bvps"]}
    ny = len(years)
    by_year = lambda k: {y: v for y, v in zip(years, full[k]) if v is not None}  # noqa: E731
    roe = [None] + [div(full["ni"][i], avg(full["eq"][i - 1], full["eq"][i])) for i in range(1, ny)]
    roa = [None] + [div(full["ni"][i], avg(full["assets"][i - 1], full["assets"][i])) for i in range(1, ny)]
    nim_full = [None] + [div(full["nii"][i], avg(full["ea"][i - 1], full["ea"][i])) for i in range(1, ny)]
    cor_full = [None] + [div(full["prov"][i], avg(full["loans"][i - 1], full["loans"][i])) for i in range(1, ny)]

    # ------------------------------------------------------------------ valuación
    price, d0 = market_block(market, cfg, warnings)
    target_date = d0 + dt.timedelta(days=365)
    fx_spot, fx_12m = fx_rates(meta, market, val, warnings)
    coe = cost_of_equity(val, ccy, warnings, pais)
    ke = coe["ke"]
    g = num(val.get("terminal_growth"), "valuation.terminal_growth")
    gordon_checks(ke, g, cfg, warnings, "Ke", pais, ccy, val)
    bv0 = num(market.get("book_equity", equity[-1]), "market.book_equity")
    if "book_equity" not in market:
        warnings.append("market.book_equity no capturado: se usa el capital del último cierre anual (usa el último trimestre)")
    sh0 = num(market.get("shares_outstanding", shares[-1]), "market.shares_outstanding")

    sched = discount_schedule(d0, py, mid_year=False, mes=cierre)
    eq_prev = [equity[-1]] + P["eq"][:-1]

    def ri_value(k: float, gg: float) -> dict:
        ri = [P["ni"][i] - k * eq_prev[i] for i in range(n)]
        pv = [ri[i] * fr / (1 + k) ** t for i, (fr, t) in enumerate(sched)]
        roe_n = P["ni"][-1] / eq_prev[-1]
        # RI del año N+1 = (ROE del último año proyectado - Ke) x capital al cierre de N; crece a g a perpetuidad
        # (valuation.sustainable_roe solo entra al P/VL justificado)
        tv = (roe_n - k) * P["eq"][-1] / (k - gg)
        pv_tv = tv / (1 + k) ** sched[-1][1]
        value = bv0 + sum(pv) + pv_tv
        return dict(ri=ri, pv=pv, tv=tv, pv_tv=pv_tv, value=value, per_share=value / sh0, roe_n=roe_n)

    base = ri_value(ke, g)
    dps_ntm = ntm_dividend(market, by_year("dps"), d0, "DPA", mes=cierre)
    tps = {"residual_income": (base["per_share"] * (1 + ke) - dps_ntm) * fx_12m}
    sust_roe = num(val.get("sustainable_roe", base["roe_n"]), "valuation.sustainable_roe")
    pbv_just = (sust_roe - g) / (ke - g)
    bvps_t = point_in_time(by_year("bvps"), target_date, "VL por acción", mes=cierre)
    tps["pbv"] = pbv_just * bvps_t * fx_12m
    mult = val.get("multiples") or {}
    eps_t = ntm(by_year("eps"), target_date, "UPA", mes=cierre)
    if mult.get("pe_target") is not None:
        tps["pe"] = num(mult["pe_target"], "valuation.multiples.pe_target") * eps_t * fx_12m
    tp, weights = blend_target(tps, val.get("weights"))

    price_m = price / fx_spot
    eps_ntm = ntm(by_year("eps"), d0, "UPA", mes=cierre)
    bvps0 = bv0 / sh0
    steps = [-0.01, -0.005, 0.0, 0.005, 0.01]
    sens = {"row_label": "Ke", "col_label": "g", "rows": [ke + s for s in steps], "cols": [g + s for s in steps],
            "values": [[(ri_value(ke + a, g + b)["per_share"] * fx_spot if ke + a - g - b > 0.005 else None)
                        for b in steps] for a in steps], "fmt": "ps"}

    blank = [None] * nh
    pct = lambda a, b: [div(x, y) for x, y in zip(a, b)]  # noqa: E731
    sheets = {
        "Supuestos": [
            Section("Supuestos de proyección"),
            Row("Crecimiento cartera", blank + g_loans, "pct"), Row("Crecimiento captación", blank + g_dep, "pct"),
            Row("Cartera / activos", blank + l2a, "pct"), Row("Activos productivos / activos", blank + ea2a, "pct"),
            Row("MIN (s/activos productivos prom.)", blank + nim, "pct"), Row("Crecimiento comisiones", blank + g_fees, "pct"),
            Row("Crecimiento otros ingresos", blank + g_oth, "pct"), Row("Índice de eficiencia", blank + cti, "pct"),
            Row("Costo de riesgo", blank + cor, "pct"), Row("Tasa de impuestos", blank + tax_rate, "pct"),
            Row("Payout", blank + payout, "pct"),
        ],
        "Resultados": [
            Section("Estado de resultados"),
            Row("Margen financiero", full["nii"], bold=True), Row("  Crecimiento margen financiero", growth(full["nii"]), "pct"),
            Row("Comisiones netas", full["fees"]), Row("Otros ingresos", full["oth"]),
            Row("Ingresos totales", full["rev"], bold=True), Row("Estimaciones preventivas", full["prov"]),
            Row("Gastos de operación", full["opex"]),
            Row("Utilidad antes de impuestos", full["pbt"]), Row("Impuestos", full["tax"]),
            Row("Minoritario", full["mino"]), Row("Utilidad neta controladora", full["ni"], bold=True),
            Row("  Crecimiento UN", growth(full["ni"]), "pct"),
            Section("Por acción"),
            Row("Acciones", full["sh"]), Row("UPA", full["eps"], "ps", bold=True), Row("DPA", full["dps"], "ps"),
            Row("Valor en libros por acción", full["bvps"], "ps"),
        ],
        "Balance": [
            Section("Balance (cierre de año)"),
            Row("Cartera de crédito", full["loans"], bold=True), Row("  Crecimiento", growth(full["loans"]), "pct"),
            Row("Captación", full["dep"]), Row("  Cartera / captación", pct(full["loans"], full["dep"]), "pct"),
            Row("Activos productivos", full["ea"]), Row("Activos totales", full["assets"]),
            Row("Capital contable", full["eq"], bold=True), Row("  Capital / activos", pct(full["eq"], full["assets"]), "pct"),
            Row("Capital / APR aproximado", blank + P["cet1"], "pct"),
        ],
        "Ratios": [
            Section("Rentabilidad y calidad"),
            Row("ROE", roe, "pct"), Row("ROA", roa, "pct"), Row("MIN", nim_full, "pct"),
            Row("Índice de eficiencia", pct(full["opex"], full["rev"]), "pct"), Row("Costo de riesgo", cor_full, "pct"),
            Section("Múltiplos a precio actual"),
            Row("P/U", [div(price_m, e) for e in full["eps"]], "x"),
            Row("P/VL", [div(price_m, b) for b in full["bvps"]], "x"),
            Row("Rendimiento por dividendo", [div(d, price_m) for d in full["dps"]], "pct"),
        ],
        "Valuacion": [
            *coe_rows(coe), KV("g terminal", g, "pct"),
            Section("Ingreso residual"),
            KV("Capital contable actual", bv0), KV("VP ingreso residual", sum(base["pv"])),
            KV("VP valor terminal", base["pv_tv"]), KV("Valor del capital", base["value"], bold=True),
            KV("Valor por acción hoy (moneda de modelo)", base["per_share"], "ps", True),
            KV("P/VL implícito hoy", base["per_share"] / bvps0, "x"),
            Section("P/VL justificado"),
            KV("ROE sostenible", sust_roe, "pct"), KV("P/VL justificado (ROE-g)/(Ke-g)", pbv_just, "x"),
            KV("VL por acción a fecha objetivo", bvps_t, "ps"),
            Section("Precio objetivo a 12 meses"),
            KV("Fecha objetivo", target_date.isoformat(), "text"),
            *[KV(f"PO método {k}", v, "ps") for k, v in tps.items()],
            *[KV(f"Peso {k}", v, "pct") for k, v in weights.items()],
            KV("Precio objetivo ponderado", tp, "ps", True),
        ],
        "IngresoResidual": [
            Section("Ingreso residual por año"),
            Row("Utilidad neta", blank + P["ni"]), Row("Cargo de capital (Ke x capital inicial)",
                                                       blank + [ke * e for e in eq_prev]),
            Row("Ingreso residual", blank + base["ri"], bold=True), Row("Valor presente", blank + base["pv"]),
        ],
    }
    proj_tbl = {str(y): {"net_income": P["ni"][i], "eps": P["eps"][i], "dps": P["dps"][i], "bvps": P["bvps"][i],
                         "roe": P["roe"][i], "loans": P["loans"][i]} for i, y in enumerate(py)}
    summary = finalize_summary(
        meta=meta, market=market, price=price, d0=d0, tp=tp, fv=base["per_share"] * fx_spot,
        dps_ntm_price=dps_ntm * fx_spot, ke=ke, methods=tps, weights=weights, cfg=cfg,
        extra={"terminal_growth": g, "terminal_value_weight": div(base["pv_tv"], base["value"]), "market_cap": price * sh0, "pe_ntm": div(price_m, eps_ntm),
               "pbv_current": div(price_m, bvps0), "pbv_at_target": div(tp / fx_12m, bvps_t),
               "roe_next": roe[nh], "sustainable_roe": sust_roe,
               "eps_cagr_5y": cagr(full["eps"][nh - 1], P["eps"][min(4, n - 1)], min(5, n)),
               "estimates": proj_tbl})
    return Result(meta=meta, hist_years=hy, proj_years=py, sheets=sheets, summary=summary, sensitivity=sens,
                  warnings=warnings)
