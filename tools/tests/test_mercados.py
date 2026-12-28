"""Empresas fuera de México: país, moneda, año fiscal e índice. Todo con cifras ficticias."""
import copy
import datetime as dt
import random

import pytest

from tools import beta
from tools.modelo import core, run_model
from tools.modelo.__main__ import SECTORES
from tools.modelo.montecarlo import aplicar_choques, parametros, simular

EJ = {t: core.load_yaml(core.REPO_ROOT / "ejemplos" / t / "modelo.yaml") for t in ("corporativo", "banco", "fibra")}


def modelo(tipo="corporativo", ccy="MXN", pccy=None, pais=None, mes=None, **val):
    d = copy.deepcopy(EJ[tipo])
    d["meta"]["currency"], d["market"]["price_currency"] = ccy, pccy or ccy
    if pais:
        d["meta"]["country"] = pais
    if mes:
        d["meta"]["fiscal_year_end_month"] = mes
    if tipo == "corporativo":
        d["valuation"]["marginal_tax_rate"] = 0.30
    d["valuation"].update(val)
    return d


@pytest.fixture
def macro(monkeypatch):
    m = copy.deepcopy(core.load_yaml(core.MACRO_PATH))
    m["mercados"] = {"US": {"prima_riesgo_pais": 0.0, "moneda": "USD", "crecimiento_nominal": 0.045}, "DE": {"prima_riesgo_pais": 0.0, "indice": "^GDAXI"},
                     "BR": {"prima_riesgo_pais": 0.03, "moneda": "BRL", "crecimiento_nominal": 0.075}}
    m["divisas"] = {"EUR": {"por_usd_spot": 0.8, "por_usd_12m": 0.8, "inflacion": 0.025}, "BRL": {"por_usd_spot": 5.0, "por_usd_12m": 5.5, "inflacion": 0.04}}
    monkeypatch.setattr(core, "_MACRO_CACHE", m)
    return m


@pytest.mark.parametrize("tipo", list(EJ))
def test_declarar_lo_de_siempre_no_cambia_nada(tipo):
    a, b = run_model(modelo(tipo)), run_model(modelo(tipo, pais="MX", mes=12))
    for r in (a, b):
        r.summary.pop("generated_at")
    assert a.summary == b.summary and a.sheets == b.sheets and "country" not in a.summary


def test_sin_pesos_hay_que_declarar_el_pais():
    for ccy, pccy in (("USD", "USD"), ("EUR", "EUR"), ("BRL", "MXN"), ("MXN", "USD")):
        with pytest.raises(core.ModelError, match="meta.country"):
            run_model(modelo(ccy=ccy, pccy=pccy))
    for malo in ("us", "USA", 1, ""):
        with pytest.raises(core.ModelError, match="meta.country"):
            core.pais_de({"country": malo, "currency": "USD"}, {"price_currency": "USD"})
    assert core.pais_de({"country": False, "currency": "NOK"}, {"price_currency": "NOK"}) == "NO"      # YAML lee NO como falso
    for malo in ("GBX", "GBp", "euro", None):
        with pytest.raises(core.ModelError, match="Moneda no válida"):
            core.pais_de({"country": "GB", "currency": "GBP"}, {"price_currency": malo})


def test_datos_del_pais_no_se_suponen(macro):
    sin = {"country_risk_premium": "macro"}
    with pytest.raises(core.ModelError, match="mercados.FR.prima_riesgo_pais"):
        run_model(modelo(ccy="EUR", pais="FR", **sin))
    with pytest.raises(core.ModelError, match="divisas.JPY.inflacion"):
        run_model(modelo(ccy="JPY", pais="US", **sin))
    r = run_model(modelo(ccy="EUR", pais="DE", **sin))
    assert any("mercados.DE.crecimiento_nominal" in w for w in r.warnings) and r.summary["country"] == "DE"


def test_costo_de_capital_por_pais_y_moneda(macro, monkeypatch):
    val = {"risk_free_usd": 0.045, "mature_erp": 0.045, "beta": 1.2, "inflation_us": 0.025}
    us = core.cost_of_equity(val, "USD", [], "US")
    assert us["ke"] == pytest.approx(0.045 + 1.2 * 0.045)
    br = core.cost_of_equity(val, "BRL", [], "BR")
    assert br["ke"] == pytest.approx((1 + 0.045 + 1.2 * 0.045 + 1.2 * 0.03) * 1.04 / 1.025 - 1)
    # el Ke fijo en MXN trae riesgo de México: no se aplica a otro país, que puede tener el suyo en USD
    monkeypatch.setattr(core, "ke_mxn_fijo_de_la_casa", lambda: 0.15)
    assert core.cost_of_equity(val, "USD", [], "US")["ke"] == us["ke"]
    monkeypatch.setattr(core, "load_config", lambda: {"costo_capital": {"ke_usd_por_pais": {"US": 0.09}}})
    fijo = core.cost_of_equity(dict(val, specific_risk_premium=0.01), "EUR", [], "US")
    assert fijo["ke_usd"] == pytest.approx(0.10) and fijo["ke"] == pytest.approx(0.10)      # misma inflación en EUR y USD
    for c in (us, br, fijo):
        assert not any("México" in str(getattr(x, "label", getattr(x, "title", ""))) for x in core.coe_rows(c))
    mx_eur = core.cost_of_equity(val | {"country_risk_premium": 0.027, "inflation_mx": 0.035}, "EUR", [])    # mexicana que reporta en euros
    assert mx_eur["ke"] == pytest.approx(1.15 * 1.025 / 1.035 - 1) and core.coe_rows(mx_eur)


def _escala(d, k):
    """La misma empresa en otra moneda: multiplica por k todos los importes, no las acciones."""
    d = copy.deepcopy(d)
    d["historical"] = {c: [x * k if x is not None else None for x in v] if c not in ("years", "source", "shares") else v
                       for c, v in d["historical"].items()}
    for c in ("net_debt", "minority_interest"):
        d["market"][c] *= k
    d["assumptions"]["debt_change"] = [x * k for x in d["assumptions"]["debt_change"]]
    return d


def test_la_moneda_de_los_estados_no_cambia_el_valor(macro):
    usd = run_model(modelo(ccy="USD", pais="US")).summary
    eur = run_model(_escala(modelo(ccy="EUR", pccy="USD", pais="US"), 0.8)).summary       # 0.8 EUR por USD, misma inflación
    assert eur["target_price"] == pytest.approx(usd["target_price"], abs=0.011)
    assert eur["expected_total_return"] == pytest.approx(usd["expected_total_return"]) and eur["pe_ntm"] == pytest.approx(usd["pe_ntm"])
    assert core.fx_rates({"currency": "EUR"}, {"price_currency": "BRL"}, {}, []) == pytest.approx((5 / 0.8, 5.5 / 0.8))


@pytest.mark.parametrize("tipo", list(EJ))
@pytest.mark.parametrize("mes,fecha", [(6, "2026-06-27"), (9, "2026-09-27")])
def test_el_ano_fiscal_solo_recorre_el_calendario(tipo, mes, fecha):
    """A tres días del cierre, el PO es el mismo cierre en junio, septiembre o diciembre."""
    dic, otro = modelo(tipo), modelo(tipo, mes=mes)
    dic["market"]["price_date"], otro["market"]["price_date"] = "2026-12-28", fecha
    a, b = run_model(dic).summary, run_model(otro).summary
    assert a["target_price"] == b["target_price"] and a["target_by_method"] == pytest.approx(b["target_by_method"])
    assert b["fiscal_year_end_month"] == mes


def test_fechas_fiscales():
    d = dt.date
    assert [core.fy_de(x, 9) for x in (d(2026, 9, 30), d(2026, 10, 1))] == [2026, 2027]
    assert core.fy_end(2028, 2) == d(2028, 2, 29) and core.fy_de(d(2026, 12, 31)) == 2026
    assert core.remaining_fraction(d(2026, 9, 30), 9) == 0 and core.remaining_fraction(d(2026, 10, 1), 9) == pytest.approx(364 / 365)
    assert core.ntm({2026: 10.0, 2027: 20.0, 2028: 30.0}, d(2026, 9, 30), mes=9) == 20.0
    assert core.point_in_time({2025: 1.0, 2026: 3.0}, d(2026, 9, 30), mes=9) == 3.0
    sched = core.discount_schedule(d(2026, 9, 30), [2026, 2027], False, mes=9)
    assert sched[0][0] == 0 and sched[1] == pytest.approx((1.0, 1.0))
    for malo in (0, 13, "9", True):
        with pytest.raises(core.ModelError):
            core.mes_cierre({"fiscal_year_end_month": malo})


def test_montecarlo_en_otra_moneda_usa_su_propio_choque(macro):
    d = modelo(ccy="EUR", pccy="USD", pais="DE")
    _, z = aplicar_choques(d, random.Random(1), parametros())
    assert "fx_local" in z and "fx" not in z
    mc = simular(d, n=30)
    assert mc["moneda"] == "USD" and mc["percentiles"]["p10"] < mc["percentiles"]["p90"]
    _, z = aplicar_choques(modelo(ccy="USD", pais="US"), random.Random(1), parametros())
    assert not {"fx", "fx_local"} & set(z)


def test_beta_contra_el_indice_de_su_mercado(tmp_path, monkeypatch):
    p = tmp_path / "macro.yaml"
    p.write_text("mercados: {DE: {indice: ^GDAXI}}\n", encoding="utf-8")
    monkeypatch.setattr(beta, "MACRO", p)
    assert beta.indice_local("WALMEX.MX", None, None) == "^MXX" and beta.indice_local("SAP.DE", "DE", None) == "^GDAXI"
    assert beta.indice_local("AAPL", None, "^GSPC") == "^GSPC"
    for simbolo, pais in (("AAPL", None), ("AAPL", "US"), ("AAPL", "MX")):
        with pytest.raises(SystemExit):
            beta.indice_local(simbolo, pais, None)


def test_nuevo_crea_el_modelo_de_otro_pais(tmp_path, monkeypatch, capsys):
    from tools.modelo import __main__ as cli
    monkeypatch.setattr(cli, "COVERAGE", tmp_path / "cob")
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    assert cli.main(["nuevo", "DEMO", "--sector", "tecnologia", "--tipo", "corporativo", "--pais", "NO", "--moneda", "NOK", "--moneda-precio", "USD",
                     "--cierre-fiscal", "9"]) == 0
    d = core.load_yaml(tmp_path / "cob/tecnologia/DEMO/modelo.yaml")
    assert (d["meta"]["country"], d["meta"]["currency"], d["market"]["price_currency"], d["meta"]["fiscal_year_end_month"]) == ("NO", "NOK", "USD", 9)
    assert cli.main(["nuevo", "OTRA", "--sector", "salud", "--tipo", "banco", "--pais", "usa"]) == 1
    assert cli.main(["nuevo", "MEXA", "--sector", "consumo", "--tipo", "fibra"]) == 0
    assert "country" not in core.load_yaml(tmp_path / "cob/consumo/MEXA/modelo.yaml")["meta"]
    assert len(SECTORES) == 10


def test_noruega_sin_comillas_en_los_mapas(macro, monkeypatch):
    macro["mercados"][False] = {"prima_riesgo_pais": 0.01}
    assert core.macro_value("mercados.NO.prima_riesgo_pais", []) == 0.01
    monkeypatch.setattr(core, "load_config", lambda: {"costo_capital": {"ke_usd_por_pais": {False: 0.09}}})
    assert core.ke_usd_de_la_casa("NO") == 0.09


def test_tope_de_g_en_la_moneda_del_modelo(macro):
    cfg = core.load_config()
    def alerta(g, pais, ccy):
        w = []
        core.gordon_checks(0.15, g, cfg, w, "Ke", pais, ccy)
        return any("supera" in x for x in w)
    assert alerta(0.061, "BR", "USD") and not alerta(0.059, "BR", "USD")        # 7.5% en BRL es 5.95% en USD
    assert not alerta(0.059, "US", "BRL") and alerta(0.061, "US", "BRL")


def test_tasas_del_mercado_en_decimales(macro):
    for malo in (4.2, "4%"):
        macro["mercados"]["US"]["prima_riesgo_pais"] = malo
        with pytest.raises(core.ModelError, match="mercados.US.prima_riesgo_pais"):
            core.macro_value("mercados.US.prima_riesgo_pais", [])


def test_impuesto_marginal_no_se_supone_fuera_de_mexico(macro):
    d = modelo(ccy="USD", pais="US")
    del d["valuation"]["marginal_tax_rate"]
    with pytest.raises(core.ModelError, match="marginal_tax_rate"):
        run_model(d)


def test_el_tipo_de_cambio_es_el_mismo_para_todas(macro):
    p = parametros()
    com = {"ke": 0.0, "g": 0.0, "multiplos": 0.0, "cap_rate": 0.0, "fx": 1.3, "fx:EUR": -0.7}
    fx = lambda **k: aplicar_choques(modelo(**k), None, p, com)[0]["valuation"]["fx_12m"]  # noqa: E731
    assert fx(ccy="USD", pccy="MXN") * fx(ccy="MXN", pccy="USD", pais="MX") == pytest.approx(1, abs=0.01)
    assert fx(ccy="EUR", pccy="USD", pais="DE") > 1 / 0.8                  # euro más fuerte: menos euros por dólar
    d = modelo(ccy="EUR", pccy="USD", pais="DE")
    otra = copy.deepcopy(d); otra["meta"]["ticker"] = "OTRA"
    a, b = simular(d, n=12), simular(otra, n=12)
    assert a["semilla"] != b["semilla"] and {m["choque"] for m in a["motores"]} >= {"fx_local"}


def test_ticker_texto_y_claves_repetidas(tmp_path, monkeypatch):
    from tools.modelo import __main__ as cli
    d = modelo(); d["meta"]["ticker"] = True
    with pytest.raises(core.ModelError, match="comillas"):
        run_model(d)
    monkeypatch.setattr(cli, "COVERAGE", tmp_path / "cob")
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    (tmp_path / "research").mkdir()
    (tmp_path / "research/universo.yaml").write_text("sectores: {industriales: {emisoras: [{ticker: GAP}]}}\n", encoding="utf-8")
    from tools.modelo.envio import _universo_por_ticker
    dup = tmp_path / "dup.yaml"
    dup.write_text("sectores: {a: {emisoras: [{ticker: GAP}]}, b: {emisoras: [{ticker: GAP}]}}\n", encoding="utf-8")
    with pytest.raises(core.ModelError, match="GAP.US"):
        _universo_por_ticker(dup)
    base = ["--tipo", "corporativo", "--moneda", "USD"]
    assert cli.main(["nuevo", "GAP", "--sector", "consumo", *base, "--pais", "US"]) == 1
    assert cli.main(["nuevo", "GAP.US", "--sector", "consumo", *base, "--pais", "US"]) == 0
    assert cli.main(["nuevo", "ON", "--sector", "tecnologia", *base]) == 1                      # en USD y sin país: no se supone México
    assert cli.main(["nuevo", "ON", "--sector", "tecnologia", *base, "--pais", "US"]) == 0
    m = core.load_yaml(tmp_path / "cob/tecnologia/ON/modelo.yaml")
    assert m["meta"]["ticker"] == "ON" and m["valuation"]["marginal_tax_rate"] is None


def test_envio_lleva_pais_y_cierre_solo_si_no_son_los_de_siempre(macro):
    from tools.modelo.envio import emisora_desde_resumen
    d = modelo(ccy="USD", pais="US", mes=9); d["meta"]["last_update"] = "2026-12-28"
    e = emisora_desde_resumen(run_model(d).summary)
    assert (e["country"], e["fiscal_year_end_month"]) == ("US", 9)
    assert not {"country", "fiscal_year_end_month"} & set(emisora_desde_resumen(run_model(modelo()).summary))


def test_fibra_de_otro_pais_no_habla_de_cbfis(macro):
    r = run_model(modelo("fibra", ccy="USD", pais="US"))
    assert not any("CBFI" in str(getattr(x, "label", "")) for f in r.sheets.values() for x in f)


def test_beta_usa_la_hora_de_la_bolsa_y_no_mezcla_monedas(monkeypatch):
    import io, json, zoneinfo
    def abrir(req, timeout=0):
        url = req.full_url
        tz, mon = ("Europe/Berlin", "EUR") if "GDAXI" in url or ".DE" in url else ("America/New_York", "USD")
        z = zoneinfo.ZoneInfo(tz)
        ts = [int(dt.datetime.combine(dt.date(2026, 1, 5) + dt.timedelta(weeks=k), dt.time(), z).timestamp()) for k in range(40)]
        return io.BytesIO(json.dumps({"chart": {"result": [{"meta": {"currency": mon, "exchangeTimezoneName": tz}, "timestamp": ts,
                          "indicators": {"quote": [{"close": [100 + k % (5 if ".DE" in url else 7) for k in range(40)]}]}}]}}).encode())
    monkeypatch.setattr(beta.urllib.request, "urlopen", abrir)
    assert beta.serie_semanal("^GDAXI", 5) == beta.serie_semanal("SAP", 5)                    # mismas semanas
    with pytest.raises(SystemExit, match="cotiza en USD"):
        beta.main(["SAP", "--indice", "^GDAXI"])
    assert beta.main(["SAP.DE", "--indice", "^GDAXI"]) == 0
