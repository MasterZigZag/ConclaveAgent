"""Pruebas del motor con emisoras FICTICIAS (los números no representan ninguna empresa real)."""
from __future__ import annotations

import copy
import datetime as dt
import json
import math

import pytest

from tools.modelo import ModelError, run_model
from tools.modelo.salidas import write_outputs

TODAY = dt.date.today()
HY = [TODAY.year - 5 + i for i in range(5)]  # 5 años históricos que terminan el año pasado

CORP = {
    "meta": {"ticker": "DEMO", "name": "Demo Corp (ficticia)", "sector": "consumo", "model_type": "corporativo",
             "currency": "MXN", "units": "millones", "analyst": "test", "projection_years": 5},
    "market": {"price": 50.0, "price_currency": "MXN", "price_date": TODAY.isoformat(), "shares_outstanding": 1000,
               "net_debt": 9000, "minority_interest": 500},
    "historical": {
        "source": "Datos ficticios para pruebas", "years": HY,
        "revenue": [80000, 86000, 92000, 99000, 105000], "ebitda": [12000, 13000, 14000, 15200, 16300],
        "d_and_a": [3000, 3200, 3400, 3600, 3800], "net_interest_expense": [900, 950, 1000, 1000, 980],
        "tax": [2300, 2550, 2800, 3200, 3500], "minority_net_income": [100, 110, 120, 130, 140],
        "net_income": [5700, 6200, 6700, 7300, 7900], "dps": [2.5, 2.8, 3.0, 3.3, 3.6],
        "capex": [4000, 4300, 4600, 5000, 5200], "cash": [6000, 6500, 7000, 7500, 8000],
        "total_debt": [16000, 16500, 17000, 17000, 17000], "net_working_capital": [4000, 4300, 4600, 4950, 5250],
        "net_ppe": [40000, 41100, 42300, 43700, 45100], "minority_equity": [480, 490, 500, 510, 520],
        "equity": [30000, 31500, 33000, 35000, 37000], "shares": [1000, 1000, 1000, 1000, 1000]},
    "assumptions": {"revenue_growth": [0.06, 0.06, 0.055, 0.05, 0.05], "ebitda_margin": 0.156, "tax_rate": 0.30,
                    "payout_ratio": 0.45, "cost_of_debt": 0.095, "cash_yield": 0.065,
                    "minority_pct_net_income": 0.017, "debt_change": [0, 0, -1000, -1000, 0]},
    "valuation": {"risk_free_usd": 0.045, "mature_erp": 0.043, "country_risk_premium": 0.027, "inflation_mx": 0.035, "inflation_us": 0.025, "beta": 0.8, "cost_of_debt_pre_tax": 0.095,
                  "target_debt_to_capital": 0.25, "terminal_growth": 0.04,
                  "multiples": {"ev_ebitda_target": 8.0, "pe_target": 15.0},
                  "weights": {"dcf": 0.6, "ev_ebitda": 0.3, "pe": 0.1}},
}

BANK = {
    "meta": {"ticker": "BANCODEMO", "name": "Banco Demo (ficticio)", "sector": "financiero", "model_type": "banco",
             "currency": "MXN", "units": "millones", "projection_years": 5},
    "market": {"price": 120.0, "price_date": TODAY.isoformat(), "shares_outstanding": 2800, "book_equity": 230000},
    "historical": {
        "source": "Datos ficticios para pruebas", "years": HY,
        "loans": [700000, 760000, 830000, 900000, 970000], "deposits": [750000, 800000, 860000, 930000, 1000000],
        "total_assets": [1500000, 1600000, 1720000, 1850000, 1980000],
        "earning_assets": [1380000, 1470000, 1580000, 1700000, 1820000],
        "equity": [170000, 180000, 195000, 210000, 225000],
        "net_interest_income": [75000, 90000, 100000, 108000, 113000], "fee_income": [15000, 16000, 17200, 18400, 19500],
        "other_income": [8000, 8500, 9000, 9500, 10000], "operating_expenses": [38000, 41000, 44000, 47000, 50000],
        "provisions": [12000, 14000, 16000, 17500, 19000], "net_income": [35000, 43000, 48000, 51000, 53000],
        "dps": [8, 10, 12, 13, 14], "shares": [2880, 2880, 2880, 2880, 2880]},
    "assumptions": {"loan_growth": 0.08, "deposit_growth": 0.07, "nim": [0.062, 0.060, 0.059, 0.058, 0.058],
                    "fee_growth": 0.07, "other_income_growth": 0.04, "cost_to_income": 0.36, "cost_of_risk": 0.02,
                    "tax_rate": 0.27, "payout_ratio": 0.5, "rwa_density": 0.6},
    "valuation": {"risk_free_usd": 0.045, "mature_erp": 0.043, "country_risk_premium": 0.027, "inflation_mx": 0.035, "inflation_us": 0.025, "beta": 1.0, "terminal_growth": 0.05,
                  "multiples": {"pe_target": 9.0}, "weights": {"residual_income": 0.5, "pbv": 0.3, "pe": 0.2}},
}

FIBRA = {
    "meta": {"ticker": "FIBRADEMO", "name": "Fibra Demo (ficticia)", "sector": "fibras", "model_type": "fibra",
             "currency": "USD", "units": "millones", "projection_years": 6},
    "market": {"price": 60.0, "price_currency": "MXN", "price_date": TODAY.isoformat(), "shares_outstanding": 1000,
               "net_debt": 1400},
    "historical": {
        "source": "Datos ficticios para pruebas", "years": HY,
        "gla_m2": [3.5, 3.7, 3.9, 4.1, 4.3], "occupancy": [0.95, 0.96, 0.97, 0.97, 0.96],
        "total_revenue": [200, 225, 255, 285, 310], "noi": [170, 192, 218, 244, 266], "ebitda": [155, 176, 200, 225, 245],
        "net_interest_expense": [35, 38, 42, 46, 50], "maintenance_capex": [10, 11, 12, 13, 14],
        "distribution_per_cbfi": [0.10, 0.11, 0.13, 0.15, 0.16], "investment_properties": [2800, 3100, 3400, 3700, 4000],
        "cash": [80, 90, 100, 100, 120], "total_debt": [1100, 1200, 1300, 1450, 1550],
        "equity": [1850, 2050, 2280, 2420, 2650], "cbfis": [1000, 1000, 1000, 1000, 1000]},
    "assumptions": {"gla_growth": 0.04, "occupancy": 0.96, "rent_growth": [0.05, 0.045, 0.04, 0.035, 0.03, 0.03],
                    "noi_margin": 0.86, "admin_pct_revenue": 0.07, "cost_of_debt": 0.05, "cash_yield": 0.03,
                    "maintenance_capex_pct_noi": 0.05, "development_capex": 120, "payout_affo": 0.9,
                    "debt_change": 60},
    "valuation": {"risk_free_usd": 0.045, "mature_erp": 0.043, "country_risk_premium": 0.027, "beta": 0.9, "terminal_growth": 0.025,
                  "fx_spot": 18.5, "fx_12m": 19.0, "cap_rate": 0.075, "affo_yield_target": 0.07,
                  "weights": {"ddm": 0.4, "nav": 0.4, "affo_yield": 0.2}},
}


@pytest.mark.parametrize("data", [CORP, BANK, FIBRA], ids=["corporativo", "banco", "fibra"])
def test_runs_and_produces_sane_summary(data, tmp_path):
    res = run_model(copy.deepcopy(data))
    s = res.summary
    assert len(res.proj_years) >= 5
    assert res.proj_years[0] == res.hist_years[-1] + 1
    assert math.isfinite(s["target_price"]) and s["target_price"] > 0
    assert s["rating"] in {"COMPRA", "MANTENER", "VENTA"}
    assert set(s["weights"]) <= set(s["target_by_method"])
    assert len(s["estimates"]) == len(res.proj_years)
    paths = write_outputs(res, tmp_path)
    assert paths["xlsx"].stat().st_size > 0
    assert json.loads(paths["json"].read_text())["ticker"] == data["meta"]["ticker"]
    assert "Precio objetivo" in paths["md"].read_text()


def test_corporate_balance_sheet_balances():
    res = run_model(copy.deepcopy(CORP))
    check = next(r for r in res.sheets["Balance"] if getattr(r, "label", "").startswith("Comprobación"))
    assert all(abs(v) < 1e-6 for v in check.values if v is not None)


def test_minimum_projection_years_enforced():
    d = copy.deepcopy(CORP)
    d["meta"]["projection_years"] = 4
    d["assumptions"]["revenue_growth"] = 0.05
    d["assumptions"]["debt_change"] = 0
    with pytest.raises(ModelError, match="al menos 5"):
        run_model(d)


def test_list_length_mismatch_is_error():
    d = copy.deepcopy(CORP)
    d["assumptions"]["revenue_growth"] = [0.05, 0.05]
    with pytest.raises(ModelError, match="se esperan 5"):
        run_model(d)


def test_wacc_must_exceed_growth():
    d = copy.deepcopy(CORP)
    d["valuation"]["terminal_growth"] = 0.10
    with pytest.raises(ModelError, match="spread mínimo"):
        run_model(d)


def test_source_is_mandatory():
    d = copy.deepcopy(CORP)
    d["historical"]["source"] = ""
    with pytest.raises(ModelError, match="source"):
        run_model(d)


def test_weights_must_sum_to_one():
    d = copy.deepcopy(CORP)
    d["valuation"]["weights"] = {"dcf": 0.5, "pe": 0.3}
    with pytest.raises(ModelError, match="sumar 1"):
        run_model(d)


def test_higher_growth_raises_target():
    lo = run_model(copy.deepcopy(CORP)).summary["target_price"]
    d = copy.deepcopy(CORP)
    d["assumptions"]["revenue_growth"] = 0.09
    assert run_model(d).summary["target_price"] > lo


def test_usd_model_converts_with_fx():
    d = copy.deepcopy(FIBRA)
    base = run_model(copy.deepcopy(d)).summary["target_price"]
    d["valuation"]["fx_12m"] = 20.0
    assert run_model(d).summary["target_price"] == pytest.approx(base * 20.0 / 19.0, rel=1e-3)


def test_stale_price_warns():
    d = copy.deepcopy(CORP)
    d["market"]["price_date"] = (TODAY - dt.timedelta(days=40)).isoformat()
    res = run_model(d)
    assert any("antigüedad" in w for w in res.warnings)


def test_damodaran_cost_of_equity_mxn_and_usd():
    from tools.modelo.core import cost_of_equity
    val = {"risk_free_usd": 0.045, "mature_erp": 0.043, "country_risk_premium": 0.027, "beta": 0.8,
           "inflation_mx": 0.035, "inflation_us": 0.025}
    usd = cost_of_equity(dict(val), "USD", [])
    assert usd["ke"] == pytest.approx(0.045 + 0.8 * 0.043 + 0.8 * 0.027)
    mxn = cost_of_equity(dict(val), "MXN", [])
    assert mxn["ke"] == pytest.approx((1 + usd["ke"]) * 1.035 / 1.025 - 1)
    lam = cost_of_equity(dict(val, country_risk_lambda=0.5), "USD", [])
    assert lam["ke"] == pytest.approx(0.045 + 0.8 * 0.043 + 0.5 * 0.027)


def test_ke_fijo_de_la_casa_mxn_y_usd(monkeypatch):
    """Regla de la casa (2026-12-16): Ke fijo en MXN para todas; la beta no entra; en USD, equivalente por inflación."""
    from tools.modelo import core
    monkeypatch.setattr(core, "ke_mxn_fijo_de_la_casa", lambda: 0.15)
    val = {"risk_free_usd": 0.045, "mature_erp": 0.043, "country_risk_premium": 0.027, "beta": 0.8,
           "inflation_mx": 0.035, "inflation_us": 0.025}
    mxn = core.cost_of_equity(dict(val), "MXN", [])
    assert mxn["ke"] == pytest.approx(0.15)
    assert core.cost_of_equity(dict(val, beta=1.9, country_risk_lambda=0.3), "MXN", [])["ke"] == pytest.approx(0.15)
    usd = core.cost_of_equity(dict(val), "USD", [])
    assert usd["ke"] == pytest.approx(1.15 * 1.025 / 1.035 - 1)
    # el CAPM queda como referencia y la prima específica (choque del Montecarlo) sí mueve el Ke
    assert mxn["ke_capm"] == pytest.approx((1 + 0.045 + 0.8 * 0.043 + 0.8 * 0.027) * 1.035 / 1.025 - 1)
    assert core.cost_of_equity(dict(val, specific_risk_premium=0.01), "USD", [])["ke"] == pytest.approx(usd["ke"] + 0.01)
    assert any("Ke directo de la casa" in getattr(r, "title", "") for r in core.coe_rows(mxn))


def test_ke_fijo_cambia_el_po_del_modelo_demo(monkeypatch):
    from tools.modelo import core
    base = run_model(copy.deepcopy(CORP))
    monkeypatch.setattr(core, "ke_mxn_fijo_de_la_casa", lambda: 0.15)
    fijo = run_model(copy.deepcopy(CORP))
    assert fijo.summary["cost_of_equity"] == pytest.approx(0.15)
    assert fijo.summary["cost_of_equity"] > base.summary["cost_of_equity"]
    assert fijo.summary["target_price"] < base.summary["target_price"]


def test_legacy_erp_key_rejected():
    d = copy.deepcopy(CORP)
    d["valuation"]["equity_risk_premium"] = 0.055
    with pytest.raises(ModelError, match="Damodaran"):
        run_model(d)


def test_fibra_minority_balances_and_lowers_attributable():
    base = run_model(copy.deepcopy(FIBRA)).summary
    d = copy.deepcopy(FIBRA)
    d["historical"]["minority_equity"] = [300, 320, 340, 360, 380]
    d["historical"]["equity"] = [e - m for e, m in zip(d["historical"]["equity"], d["historical"]["minority_equity"])]
    d["assumptions"]["minority_pct_ffo"] = 0.2
    res = run_model(d)
    check = next(r for r in res.sheets["Balance"] if getattr(r, "label", "").startswith("Comprobación"))
    assert all(abs(v) < 1e-6 for v in check.values if v is not None)
    assert res.summary["target_price"] < base["target_price"]


def test_corporate_tolerates_missing_early_history():
    d = copy.deepcopy(CORP)
    for k in ("net_working_capital", "net_ppe", "cash", "total_debt", "equity"):
        d["historical"][k] = [None, None] + d["historical"][k][2:]
    assert run_model(d).summary["target_price"] > 0


def test_dividend_ntm_override_raises_yield_and_lowers_intrinsic_tp():
    base = run_model(copy.deepcopy(CORP)).summary
    d = copy.deepcopy(CORP)
    d["market"]["dividends_ntm_per_share"] = 10.0
    s = run_model(d).summary
    assert s["dividend_yield_ntm"] == pytest.approx(10.0 / 50.0)
    assert s["target_by_method"]["dcf"] < base["target_by_method"]["dcf"]


def test_acquisitions_hit_balance_not_fcff():
    base = run_model(copy.deepcopy(CORP))
    d = copy.deepcopy(CORP)
    d["assumptions"]["acquisitions"] = [5000, 0, 0, 0, 0]
    res = run_model(d)
    check = next(r for r in res.sheets["Balance"] if getattr(r, "label", "").startswith("Comprobación"))
    assert all(abs(v) < 1e-6 for v in check.values if v is not None)
    fcff = lambda r: next(x for x in r.sheets["Flujo"] if getattr(x, "label", "").startswith("Flujo libre a la firma")).values
    assert fcff(res) == fcff(base)


def test_multiples_use_market_minority_when_given():
    d = copy.deepcopy(CORP)
    lo = run_model(d).summary["target_by_method"]["ev_ebitda"]
    d["market"]["minority_interest"] = 5000   # a mercado, muy por encima de libros (520)
    hi_mi = run_model(d).summary["target_by_method"]["ev_ebitda"]
    assert hi_mi < lo


def test_hybrid_coupons_and_capital():
    base = run_model(copy.deepcopy(CORP))
    d = copy.deepcopy(CORP)
    d["assumptions"]["hybrid_coupons"] = 300
    d["market"]["hybrid_capital"] = 4000
    res = run_model(d)
    check = next(r for r in res.sheets["Balance"] if getattr(r, "label", "").startswith("Comprobación"))
    assert all(abs(v) < 1e-6 for v in check.values if v is not None)
    assert res.summary["estimates"][str(res.proj_years[0])]["eps"] < base.summary["estimates"][str(base.proj_years[0])]["eps"]
    assert res.summary["target_by_method"]["dcf"] < base.summary["target_by_method"]["dcf"]


def test_dividend_yield_method():
    d = copy.deepcopy(CORP)
    d["valuation"]["multiples"]["dividend_yield_target"] = 0.05
    d["valuation"]["weights"] = {"dcf": 0.5, "dividend_yield": 0.5}
    s = run_model(d).summary
    assert s["target_by_method"]["dividend_yield"] > 0


def test_minority_payout_reduces_minority_growth_and_balances():
    d = copy.deepcopy(CORP)
    d["assumptions"]["minority_pct_net_income"] = 0.2
    d["market"]["minority_interest"] = 5000
    base = run_model(copy.deepcopy(d))
    d["assumptions"]["minority_payout"] = 0.8
    res = run_model(d)
    check = next(r for r in res.sheets["Balance"] if getattr(r, "label", "").startswith("Comprobación"))
    assert all(abs(v) < 1e-6 for v in check.values if v is not None)
    assert res.summary["target_by_method"]["ev_ebitda"] > base.summary["target_by_method"]["ev_ebitda"]


def test_excess_cash_rolls_at_cash_yield_not_ke():
    d = copy.deepcopy(CORP)
    base = run_model(copy.deepcopy(d)).summary["target_by_method"]["dcf"]
    d["valuation"]["excess_cash"] = 1000
    lo = run_model(d).summary["target_by_method"]["dcf"]
    assert lo < base   # cash_yield (6.5%) < Ke: la caja excedente aporta menos al PO a 12 meses
    d["valuation"]["excess_cash_yield"] = 0.0
    assert run_model(copy.deepcopy(d)).summary["target_by_method"]["dcf"] < lo
    d["valuation"]["excess_cash"] = -1
    with pytest.raises(ModelError):
        run_model(d)


def test_ajuste_de_deuda_neta_es_juicio_de_la_casa():
    """valuation.net_debt_adjustment resta valor en los métodos que llegan al capital restando deuda neta."""
    for d in (CORP, FIBRA):
        base = run_model(copy.deepcopy(d))
        d2 = copy.deepcopy(d)
        d2["valuation"]["net_debt_adjustment"] = 0.05 * abs(base.summary["market_cap"])
        aj = run_model(d2)
        assert aj.summary["target_price"] < base.summary["target_price"]
        d2["valuation"]["net_debt_adjustment"] = 0.0
        assert abs(run_model(d2).summary["target_price"] - base.summary["target_price"]) < 1e-9
