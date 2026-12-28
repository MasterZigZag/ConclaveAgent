"""Modelo corporativo (empresas no financieras): tres estados integrados + DCF (FCFF) + múltiplos.

Balance simplificado: Caja + Capital de trabajo + Activo fijo neto + Otros activos netos
= Deuda total + Interés minoritario + Capital contable controladora.
"Otros activos netos" se calcula como cuadre en el último histórico y se mantiene constante.
El gasto financiero usa saldos iniciales (sin circularidad).
"""
from __future__ import annotations

import datetime as dt

from .core import (KV, as_date, coe_rows, ntm_dividend, ModelError, Result, Row, Section, avg, blend_target, cagr, cost_of_equity, discount_schedule,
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
    rev, ebitda, da = H("revenue"), H("ebitda"), H("d_and_a")
    interest_h, other_h = H("net_interest_expense", False), H("other_income", False)
    tax_h, mino_h, ni_h = H("tax", False), H("minority_net_income", False), H("net_income")
    dps_h, capex_h = H("dps", False), H("capex")
    cash, debt, nwc, ppe = H("cash"), H("total_debt"), H("net_working_capital"), H("net_ppe")
    mino_eq, equity, shares = H("minority_equity", False), H("equity"), H("shares")
    mino_eq = [m if m is not None else 0.0 for m in mino_eq]
    other_net = equity[-1] + mino_eq[-1] + debt[-1] - cash[-1] - nwc[-1] - ppe[-1]

    last = lambda s: s[-1]  # noqa: E731
    A = lambda k, d=None, note=None: proj_series(asum, k, n, d, warnings, note)  # noqa: E731
    g_rev, m_ebitda, tax_rate, payout = A("revenue_growth"), A("ebitda_margin"), A("tax_rate"), A("payout_ratio")
    da_pct = A("d_and_a_pct_revenue", div(last(da), last(rev)), "D&A/ingresos del último histórico")
    capex_pct = A("capex_pct_revenue", div(last(capex_h), last(rev)), "capex/ingresos del último histórico")
    nwc_pct = A("nwc_pct_revenue", div(last(nwc), last(rev)), "capital de trabajo/ingresos del último histórico")
    kd, cash_y = A("cost_of_debt"), A("cash_yield")
    mino_pct = A("minority_pct_net_income", 0.0)
    mino_payout = A("minority_payout", 0.0)  # dividendos pagados a minoritarios / su utilidad (salen de la caja y del minoritario)
    other_inc, debt_chg = A("other_income", 0.0), A("debt_change", 0.0)
    buyback, sh_chg = A("buybacks", 0.0), A("share_change", 0.0)
    acq = A("acquisitions", 0.0)  # adquisiciones: entran al balance y a la caja, no al FCFF descontado
    pref = A("hybrid_coupons", 0.0)  # cupones de perpetuas/híbridos en capital: después de impuestos, salen de la utilidad al común y de la caja

    # ------------------------------------------------------------------ proyección
    P = {k: [] for k in ["rev", "ebitda", "da", "ebit", "int", "oth", "ebt", "tax", "ni_tot", "mino", "ni", "sh", "eps",
                         "dps", "div", "capex", "nwc", "dnwc", "ppe", "debt", "cash", "mino_eq", "eq", "cfo", "fcff",
                         "check", "nopat"]}
    pr = dict(rev=rev[-1], nwc=nwc[-1], ppe=ppe[-1], debt=debt[-1], cash=cash[-1], mino_eq=mino_eq[-1],
              eq=equity[-1], sh=shares[-1])
    for i in range(n):
        r = pr["rev"] * (1 + g_rev[i])
        e = r * m_ebitda[i]
        d_a = r * da_pct[i]
        ebit = e - d_a
        intr = kd[i] * pr["debt"] - cash_y[i] * pr["cash"]
        ebt = ebit - intr + other_inc[i]
        tx = max(ebt, 0.0) * tax_rate[i]
        ni_tot = ebt - tx
        mino = ni_tot * mino_pct[i]
        ni = ni_tot - mino - pref[i]   # utilidad al accionista común
        sh = pr["sh"] + sh_chg[i]
        eps = ni / avg(pr["sh"], sh)
        dv = max(ni, 0.0) * payout[i]
        cx = r * capex_pct[i]
        w = r * nwc_pct[i]
        dw = w - pr["nwc"]
        p_e = pr["ppe"] + cx - d_a + acq[i]
        dbt = pr["debt"] + debt_chg[i]
        cfo = ni_tot + d_a - dw
        dv_m = max(mino, 0.0) * mino_payout[i]
        c = pr["cash"] + cfo - cx - acq[i] - dv - dv_m - pref[i] + debt_chg[i] - buyback[i]
        me = pr["mino_eq"] + mino - dv_m
        eq = pr["eq"] + ni - dv - buyback[i]
        check = (c + w + p_e + other_net) - (dbt + me + eq)
        nopat = ebit * (1 - tax_rate[i])
        for k, v in dict(rev=r, ebitda=e, da=d_a, ebit=ebit, int=intr, oth=other_inc[i], ebt=ebt, tax=tx, ni_tot=ni_tot,
                         mino=mino, ni=ni, sh=sh, eps=eps, dps=dv / avg(pr["sh"], sh), div=dv, capex=cx, nwc=w, dnwc=dw,
                         ppe=p_e, debt=dbt, cash=c, mino_eq=me, eq=eq, cfo=cfo, fcff=nopat + d_a - cx - dw,
                         check=check, nopat=nopat).items():
            P[k].append(v)
        pr = dict(rev=r, nwc=w, ppe=p_e, debt=dbt, cash=c, mino_eq=me, eq=eq, sh=sh)
        if abs(check) > 1e-6 * max(1.0, abs(eq)):
            raise ModelError(f"El balance no cuadra en {py[i]} (diferencia {check:,.4f})")
        if c < 0:
            warnings.append(f"Caja negativa en {py[i]} ({c:,.0f}): falta financiamiento (ajusta debt_change/payout)")

    # ------------------------------------------------------------------ series completas (hist + proy)
    ebit_h = [div_sub(a, b) for a, b in zip(ebitda, da)]
    ebt_h = [None if None in (a, b, c) else a + b + c for a, b, c in zip(ni_h, mino_h, tax_h)]
    eps_h = [div(a, b) for a, b in zip(ni_h, shares)]
    nwc_h_delta = [None] + [None if None in (a, b) else b - a for a, b in zip(nwc, nwc[1:])]
    full = {
        "rev": rev + P["rev"], "ebitda": ebitda + P["ebitda"], "da": da + P["da"], "ebit": ebit_h + P["ebit"],
        "int": interest_h + P["int"], "oth": other_h + P["oth"], "ebt": ebt_h + P["ebt"], "tax": tax_h + P["tax"],
        "mino": mino_h + P["mino"], "ni": ni_h + P["ni"], "sh": shares + P["sh"], "eps": eps_h + P["eps"],
        "dps": dps_h + P["dps"], "capex": capex_h + P["capex"], "nwc": nwc + P["nwc"], "dnwc": nwc_h_delta + P["dnwc"],
        "ppe": ppe + P["ppe"], "debt": debt + P["debt"], "cash": cash + P["cash"], "mino_eq": mino_eq + P["mino_eq"],
        "eq": equity + P["eq"],
    }
    years = hy + py
    nd = [None if None in (a, b) else a - b for a, b in zip(full["debt"], full["cash"])]
    by_year = lambda k: {y: v for y, v in zip(years, full[k]) if v is not None}  # noqa: E731

    # ------------------------------------------------------------------ valuación
    price, d0 = market_block(market, cfg, warnings)
    target_date = d0 + dt.timedelta(days=365)
    fx_spot, fx_12m = fx_rates(meta, market, val, warnings)
    coe = cost_of_equity(val, ccy, warnings, pais)
    ke = coe["ke"]
    kd_pre = num(val.get("cost_of_debt_pre_tax"), "valuation.cost_of_debt_pre_tax")
    if pais != "MX" and val.get("marginal_tax_rate") is None:
        raise ModelError("Falta 'valuation.marginal_tax_rate': fuera de México no se supone (es la tasa marginal del país, para el escudo fiscal)")
    t_marg = num(val.get("marginal_tax_rate", 0.30), "valuation.marginal_tax_rate")
    dv_ratio = num(val.get("target_debt_to_capital"), "valuation.target_debt_to_capital")
    wacc = (1 - dv_ratio) * ke + dv_ratio * kd_pre * (1 - t_marg)
    g = num(val.get("terminal_growth"), "valuation.terminal_growth")
    gordon_checks(wacc, g, cfg, warnings, "WACC", pais, ccy, val)
    mid = bool(val.get("mid_year", True))

    net_debt_0 = num(market.get("net_debt", nd[nh - 1]), "market.net_debt")
    minority_0 = num(market.get("minority_interest", mino_eq[-1]), "market.minority_interest")
    assoc = num(market.get("investments_associates", 0.0), "market.investments_associates")
    hybrid = num(market.get("hybrid_capital", 0.0), "market.hybrid_capital")  # principal de perpetuas/híbridos en capital
    sh0 = num(market.get("shares_outstanding", shares[-1]), "market.shares_outstanding")
    # juicio de la casa: pasivos que considera deuda y no están en market.net_debt (+ resta valor; - suma)
    nd_adj = num(val.get("net_debt_adjustment", 0.0), "valuation.net_debt_adjustment")
    if "net_debt" not in market:
        warnings.append("market.net_debt no capturado: se usa la deuda neta del último cierre anual (usa el último trimestre)")

    sched = discount_schedule(d0, py, mid, mes=cierre)

    def dcf(w: float, gg: float) -> dict:
        pv = [P["fcff"][i] * fr / (1 + w) ** t for i, (fr, t) in enumerate(sched)]
        tv = P["fcff"][-1] * (1 + gg) / (w - gg)
        pv_tv = tv / (1 + w) ** sched[-1][1]
        ev = sum(pv) + pv_tv
        eqv = ev - net_debt_0 - nd_adj - minority_0 + assoc - hybrid
        return dict(pv=pv, tv=tv, pv_tv=pv_tv, ev=ev, equity=eqv, per_share=eqv / sh0)

    base = dcf(wacc, g)
    if base["pv_tv"] / base["ev"] > cfg["alertas"]["peso_valor_terminal_max"]:
        warnings.append(f"El valor terminal pesa {base['pv_tv'] / base['ev']:.0%} del EV: revisar horizonte/normalización")
    if base["equity"] <= 0:
        warnings.append("Valor del capital DCF negativo o nulo")

    dps_ntm = ntm_dividend(market, by_year("dps"), d0, "DPA", mes=cierre)
    # caja excedente (regla de la casa, 2026-12-09): la parte del valor que es caja excedente crece a su rendimiento
    # (cash_yield del primer año proyectado), no al Ke, en el paso al PO a 12 meses. Opcional: valuation.excess_cash.
    xc = num(val.get("excess_cash", 0.0), "valuation.excess_cash")
    if xc < 0:
        raise ModelError("valuation.excess_cash debe ser >= 0 (monto de caja excedente incluido en market.net_debt)")
    # rendimiento de los próximos 12 meses; por omisión el del primer año proyectado (si ese año ya trae trimestres
    # reportados o efectos de una sola vez, el analista da valuation.excess_cash_yield)
    xc_y = num(val.get("excess_cash_yield", cash_y[0]), "valuation.excess_cash_yield")
    xc_ps = xc / sh0
    tps = {"dcf": ((base["per_share"] - xc_ps) * (1 + ke) + xc_ps * (1 + xc_y) - dps_ntm) * fx_12m}
    mult = val.get("multiples") or {}
    ebitda_t = ntm(by_year("ebitda"), target_date, "EBITDA", mes=cierre)
    eps_t = ntm(by_year("eps"), target_date, "UPA", mes=cierre)
    nd_t = point_in_time({y: v for y, v in zip(years, nd) if v is not None}, target_date, "deuda neta", mes=cierre)
    mi_t = point_in_time(by_year("mino_eq"), target_date, "minoritario", mes=cierre)
    if "minority_interest" in market and mino_eq[-1]:
        # minoritario a mercado: se proyecta con el crecimiento del valor en libros desde la fecha del balance usado
        base_mi = mino_eq[-1]
        if market.get("balance_date"):
            bd = as_date(market["balance_date"], "market.balance_date")
            try:
                base_mi = point_in_time(by_year("mino_eq"), bd, "minoritario", mes=cierre) or base_mi
            except ModelError:
                pass
        mi_t = minority_0 * mi_t / base_mi
    sh_t = point_in_time(by_year("sh"), target_date, "acciones", mes=cierre)
    if mult.get("ev_ebitda_target") is not None:
        m = num(mult["ev_ebitda_target"], "valuation.multiples.ev_ebitda_target")
        tps["ev_ebitda"] = (m * ebitda_t - nd_t - nd_adj - mi_t + assoc - hybrid) / sh_t * fx_12m
    if mult.get("pe_target") is not None:
        tps["pe"] = num(mult["pe_target"], "valuation.multiples.pe_target") * eps_t * fx_12m
    if mult.get("dividend_yield_target") is not None:   # vehículos de distribución (FIBRA E, holdings de flujo)
        dps_t = ntm(by_year("dps"), target_date, "DPA", mes=cierre)
        tps["dividend_yield"] = dps_t / num(mult["dividend_yield_target"], "valuation.multiples.dividend_yield_target") * fx_12m
    tp, weights = blend_target(tps, val.get("weights"))

    # múltiplos a precio actual (en moneda de modelo)
    price_m = price / fx_spot
    mcap_m = price_m * sh0
    ev_m = mcap_m + net_debt_0 + minority_0 - assoc + hybrid
    ebitda_ntm, eps_ntm = ntm(by_year("ebitda"), d0, "EBITDA", mes=cierre), ntm(by_year("eps"), d0, "UPA", mes=cierre)

    # sensibilidad WACC x g (valor por acción hoy, moneda de cotización)
    steps = [-0.01, -0.005, 0.0, 0.005, 0.01]
    sens = {"row_label": "WACC", "col_label": "g", "rows": [wacc + s for s in steps], "cols": [g + s for s in steps],
            "values": [[(dcf(wacc + a, g + b)["per_share"] * fx_spot if wacc + a - g - b > 0.005 else None)
                        for b in steps] for a in steps], "fmt": "ps"}

    # ------------------------------------------------------------------ tablas
    ny = len(years)
    blank = [None] * nh
    pct = lambda a, b: [div(x, y) for x, y in zip(a, b)]  # noqa: E731
    roe = [None] + [div(full["ni"][i], avg(full["eq"][i - 1], full["eq"][i])) for i in range(1, ny)]
    ic = [None if None in (a, b) else a + b + other_net for a, b in zip(full["nwc"], full["ppe"])]
    # NOPAT histórico: EBIT x (1 - tasa efectiva del año) cuando la utilidad antes de impuestos es positiva
    nopat_h = [None if None in (e, t, b) or b <= 0 else e * (1 - min(max(t / b, 0.0), 0.5))
               for e, t, b in zip(ebit_h, tax_h, ebt_h)]
    nopat_full = nopat_h + P["nopat"]
    roic = [None] + [div(nopat_full[i], avg(ic[i - 1], ic[i])) for i in range(1, ny)]
    # ROA sobre activos netos (caja + capital de trabajo neto + activo fijo + otros netos = deuda + minoritario +
    # capital): el modelo no lleva el activo total bruto
    an = [None if None in (a, b, c) else a + b + c + other_net for a, b, c in zip(full["cash"], full["nwc"], full["ppe"])]
    roa = [None] + [div(full["ni"][i], avg(an[i - 1], an[i])) for i in range(1, ny)]
    fcf = [None if None in (a, b, c, d) else a + b - c - d
           for a, b, c, d in zip(full["ni"], full["da"], full["capex"], full["dnwc"])]

    resultados = [
        Section("Estado de resultados"),
        Row("Ingresos", full["rev"], bold=True), Row("  Crecimiento", growth(full["rev"]), "pct"),
        Row("EBITDA", full["ebitda"], bold=True), Row("  Margen EBITDA", pct(full["ebitda"], full["rev"]), "pct"),
        Row("D&A", full["da"]), Row("EBIT", full["ebit"]), Row("  Margen EBIT", pct(full["ebit"], full["rev"]), "pct"),
        Row("Gasto financiero neto", full["int"]), Row("Otros ingresos (gastos)", full["oth"]),
        Row("Utilidad antes de impuestos", full["ebt"]), Row("Impuestos", full["tax"]),
        Row("  Tasa efectiva", pct(full["tax"], full["ebt"]), "pct"), Row("Participación minoritaria", full["mino"]),
        Row("Utilidad neta controladora", full["ni"], bold=True), Row("  Margen neto", pct(full["ni"], full["rev"]), "pct"),
        Section("Por acción"),
        Row("Acciones (cierre)", full["sh"]), Row("UPA", full["eps"], "ps", bold=True),
        Row("  Crecimiento UPA", growth(full["eps"]), "pct"), Row("DPA", full["dps"], "ps"),
        Row("  Payout", [div(a, b) for a, b in zip(full["dps"], full["eps"])], "pct"),
    ]
    balance = [
        Section("Balance simplificado (cierre de año)"),
        Row("Caja", full["cash"]), Row("Capital de trabajo neto", full["nwc"]), Row("Activo fijo neto", full["ppe"]),
        Row("Otros activos netos (cuadre)", [other_net] * ny),
        Row("Deuda total", full["debt"]), Row("Interés minoritario", full["mino_eq"]),
        Row("Capital contable controladora", full["eq"], bold=True),
        Row("Comprobación (debe ser 0)", blank + P["check"]),
        Section("Apalancamiento"),
        Row("Deuda neta", nd, bold=True), Row("Deuda neta / EBITDA", pct(nd, full["ebitda"]), "x"),
    ]
    flujo = [
        Section("Flujo de efectivo"),
        Row("Utilidad neta consolidada", blank + P["ni_tot"]), Row("D&A", full["da"]),
        Row("(Aumento) en capital de trabajo", [None if v is None else -v for v in full["dnwc"]]),
        Row("Flujo de operación", blank + P["cfo"], bold=True), Row("Capex", full["capex"]),
        Row("Flujo libre (operación - capex)", [None if None in (a, b) else a - b
                                                 for a, b in zip(blank + P["cfo"], full["capex"])], bold=True),
        Row("Dividendos pagados", blank + P["div"]), Row("Emisión (amortización) neta de deuda", blank + debt_chg),
        Row("Recompras", blank + buyback), Row("Adquisiciones", blank + acq),
        Row("Flujo libre a la firma (FCFF)", blank + P["fcff"], bold=True),
    ]
    ratios = [
        Section("Rentabilidad"),
        Row("ROE", roe, "pct"), Row("ROIC (NOPAT / capital invertido)", roic, "pct"),
        Row("ROA (utilidad neta / activos netos)", roa, "pct"),
        Row("Capex / D&A", pct(full["capex"], full["da"]), "x"),
        Section("Múltiplos a precio actual"),
        Row("P/U", [div(price_m, e) for e in full["eps"]], "x"),
        Row("VE/EBITDA", [div(ev_m, e) for e in full["ebitda"]], "x"),
        Row("Rendimiento por dividendo", [div(d, price_m) for d in full["dps"]], "pct"),
        Row("Rendimiento FCF (aprox. FCFE)", [div(f, mcap_m) for f in fcf], "pct"),
    ]
    dcf_rows = [
        Section("DCF - flujo libre a la firma"),
        Row("FCFF", blank + P["fcff"]), Row("Fracción del año posterior a la valuación", blank + [s[0] for s in sched], "pct"),
        Row("Periodo de descuento (años)", blank + [s[1] for s in sched], "x"),
        Row("Factor de descuento", blank + [1 / (1 + wacc) ** s[1] for s in sched], "x"),
        Row("Valor presente", blank + base["pv"]),
    ]
    valuacion = [
        *coe_rows(coe),
        KV("Costo de deuda antes de impuestos", kd_pre, "pct"), KV("Tasa marginal", t_marg, "pct"),
        KV("Deuda / capital objetivo", dv_ratio, "pct"), KV("WACC", wacc, "pct", True),
        KV("Crecimiento terminal (g)", g, "pct"),
        Section("DCF"),
        KV("Suma VP de flujos", sum(base["pv"])), KV("Valor terminal", base["tv"]),
        KV("VP valor terminal", base["pv_tv"]), KV("% del VE en valor terminal", base["pv_tv"] / base["ev"], "pct"),
        KV("Valor empresa", base["ev"], bold=True), KV("(-) Deuda neta", net_debt_0), KV("(-) Ajuste de la casa a la deuda neta", nd_adj), KV("(-) Minoritario", minority_0),
        KV("(+) Asociadas", assoc), KV("(-) Perpetuas / híbridos", hybrid), KV("Valor del capital", base["equity"], bold=True), KV("Acciones", sh0),
        KV("Valor por acción hoy (moneda de modelo)", base["per_share"], "ps", True),
        KV("VE/EBITDA implícito en terminal", base["tv"] / P["ebitda"][-1], "x"),
        Section("Precio objetivo a 12 meses"),
        KV("Fecha objetivo", target_date.isoformat(), "text"),
        KV("FX spot / FX 12m", f"{fx_spot:.4f} / {fx_12m:.4f}", "text"),
        *[KV(f"PO método {k}", v, "ps") for k, v in tps.items()],
        *[KV(f"Peso {k}", v, "pct") for k, v in weights.items()],
        KV("Precio objetivo ponderado", tp, "ps", True),
    ]
    rows_supuestos = [
        Section("Supuestos de proyección"),
        Row("Crecimiento ingresos", blank + g_rev, "pct"), Row("Margen EBITDA", blank + m_ebitda, "pct"),
        Row("D&A / ingresos", blank + da_pct, "pct"), Row("Capex / ingresos", blank + capex_pct, "pct"),
        Row("Capital de trabajo / ingresos", blank + nwc_pct, "pct"), Row("Tasa de impuestos", blank + tax_rate, "pct"),
        Row("Costo de la deuda", blank + kd, "pct"), Row("Rendimiento de caja", blank + cash_y, "pct"),
        Row("Minoritario / UN", blank + mino_pct, "pct"), Row("Payout", blank + payout, "pct"),
        Row("Cambio neto en deuda", blank + debt_chg), Row("Recompras", blank + buyback),
        Row("Adquisiciones", blank + acq),
    ]

    proj_tbl = {str(y): {"revenue": P["rev"][i], "ebitda": P["ebitda"][i], "net_income": P["ni"][i],
                         "eps": P["eps"][i], "dps": P["dps"][i], "net_debt": nd[nh + i]} for i, y in enumerate(py)}
    summary = finalize_summary(
        meta=meta, market=market, price=price, d0=d0, tp=tp, fv=base["per_share"] * fx_spot,
        dps_ntm_price=dps_ntm * fx_spot, ke=ke, methods=tps, weights=weights, cfg=cfg,
        extra={
            "wacc": wacc, "terminal_growth": g, "terminal_value_weight": div(base["pv_tv"], base["ev"]), "market_cap": price * sh0,
            "pe_ntm": div(price_m, eps_ntm), "ev_ebitda_ntm": div(ev_m, ebitda_ntm),
            "pe_at_target": div(tp / fx_12m, eps_t),
            "net_debt_ebitda_last": div(nd[nh - 1], ebitda[-1]),
            "roe_next": roe[nh], "eps_cagr_5y": cagr(eps_h[-1], P["eps"][min(4, n - 1)], min(5, n)),
            "revenue_cagr_5y": cagr(rev[-1], P["rev"][min(4, n - 1)], min(5, n)),
            "estimates": proj_tbl,
        })
    return Result(meta=meta, hist_years=hy, proj_years=py,
                  sheets={"Supuestos": rows_supuestos, "Resultados": resultados, "Balance": balance, "Flujo": flujo,
                          "Ratios": ratios, "DCF": dcf_rows, "Valuacion": valuacion},
                  summary=summary, sensitivity=sens, warnings=warnings)


def div_sub(a, b):
    return None if a is None or b is None else a - b
