"""Pruebas de la simulación Montecarlo del PO (tools/modelo/montecarlo.py)."""
import random

import pytest

from tools.modelo import run_model
from tools.modelo.core import REPO_ROOT, load_config, load_yaml
from tools.modelo.montecarlo import aplicar_choques, parametros, simular

MODELOS = {t: REPO_ROOT / "research" / "cobertura" / s / t / "modelo.yaml"
           for s, t in (("consumo", "WALMEX"), ("financiero", "GFNORTE"), ("fibras", "FUNO"), ("materiales", "GMEXICO"))}


# --------------------------------------------------------------------------- mejoras del 2026-12-09
import copy  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402

import yaml  # noqa: E402

from tools.modelo.core import ModelError  # noqa: E402
from tools.modelo.montecarlo import (bloque_modelo, etiqueta, sigma_margen, sigma_margen_emisora,  # noqa: E402
                                     sigma_margenes, sorteo_comun)
from tools.modelo.montecarlo_portafolio import calcular  # noqa: E402
from tools.tests.test_modelo import CORP  # noqa: E402


def _corp(ticker="DEMO", sector="consumo", **bloque):
    d = copy.deepcopy(CORP)
    d["meta"]["ticker"], d["meta"]["sector"] = ticker, sector
    if bloque:
        d["montecarlo"] = bloque
    return d


def _cfg(**mc):
    """Config de la casa con todos los σ en cero salvo los que se piden (claves de primer nivel o anidadas)."""
    cfg = load_config()
    p = parametros(cfg)
    ceros = {}
    for k, v in p.items():
        if k in ("simulaciones", "semilla", "bins", "intentos_idiosincraticos"):
            ceros[k] = v
        elif k == "commodities":
            ceros[k] = {}
        elif isinstance(v, dict):
            ceros[k] = {kk: ({} if isinstance(vv, dict) else 0) for kk, vv in v.items()}
        else:
            ceros[k] = 0
    for k, v in mc.items():
        if isinstance(v, dict) and isinstance(ceros.get(k), dict) and k != "commodities":
            ceros[k].update(v)
        else:
            ceros[k] = v
    cfg["montecarlo"] = ceros
    return cfg


# ---- 1. σ de margen por sector
def test_sigma_margen_emisora_y_sector(tmp_path):
    margenes = [0.10, 0.12, 0.08, 0.11, 0.09]
    d = _corp()
    d["historical"]["ebitda"] = [r * m for r, m in zip(d["historical"]["revenue"], margenes)]
    s = sigma_margen_emisora(d)
    prom = sum(margenes) / 5
    esperado = math.sqrt(sum((math.log(m / prom) - sum(math.log(x / prom) for x in margenes) / 5) ** 2
                             for m in margenes) / 4)
    assert s["sigma"] == pytest.approx(esperado)
    # tres emisoras en dos sectores: mediana por sector, con piso y tope
    rutas = []
    for tk, sector, ms in (("A", "consumo", [0.10, 0.10, 0.10, 0.101, 0.099]),       # σ ~0.8% -> piso 4%
                           ("B", "materiales", [0.05, 0.15, 0.30, 0.10, 0.20]),       # σ muy alto -> tope 30%
                           ("C", "materiales", [0.20, 0.22, 0.18, 0.21, 0.19])):
        x = _corp(tk, sector)
        x["historical"]["ebitda"] = [r * m for r, m in zip(x["historical"]["revenue"], ms)]
        p = tmp_path / sector / tk / "modelo.yaml"
        p.parent.mkdir(parents=True)
        p.write_text(yaml.safe_dump(x, allow_unicode=True), encoding="utf-8")
        rutas.append(p)
    r = sigma_margenes(rutas)
    assert r["sectores"]["consumo"]["sigma"] == 0.04
    sb = sigma_margen_emisora(load_yaml(rutas[1]))["sigma"]
    sc = sigma_margen_emisora(load_yaml(rutas[2]))["sigma"]
    assert r["sectores"]["materiales"]["sigma"] == pytest.approx(round(min(0.30, (sb + sc) / 2), 4))


def test_sigma_margen_por_sector_y_respaldo():
    p = parametros(_cfg(corporativo={"margen_ebitda_rel": 0.08, "margen_ebitda_rel_por_sector": {"consumo": 0.0}}))
    assert sigma_margen(p, "consumo") == 0.0 and sigma_margen(p, "telecom_medios") == 0.08
    m0 = CORP["assumptions"]["ebitda_margin"]
    lista = lambda v: v if isinstance(v, list) else [v]
    d, z = aplicar_choques(_corp(sector="consumo"), random.Random(5), p)
    assert lista(d["assumptions"]["ebitda_margin"]) == pytest.approx([m0] * len(lista(d["assumptions"]["ebitda_margin"])))   # σ = 0
    d, z = aplicar_choques(_corp(sector="telecom_medios"), random.Random(5), p)
    assert lista(d["assumptions"]["ebitda_margin"])[-1] != pytest.approx(m0)   # sector sin σ propio: usa el general


def test_config_de_la_casa_trae_sigma_por_sector():
    por = parametros()["corporativo"]["margen_ebitda_rel_por_sector"]
    assert set(por) >= {"consumo", "materiales", "industriales", "telecom_medios"}
    assert all(0.04 <= v <= 0.30 for v in por.values())


# ---- 2. sin_rerating
def test_sin_rerating_excluye_el_vehiculo_del_reprecio():
    p = parametros(_cfg(multiplos_rel=0.15))
    base = CORP["valuation"]["multiples"]
    comunes = {**sorteo_comun(1, 0), "multiplos": 1.5}
    d, z = aplicar_choques(_corp(sin_rerating=["pe"]), None, p, comunes)
    assert d["valuation"]["multiples"]["pe_target"] == base["pe_target"]
    assert d["valuation"]["multiples"]["ev_ebitda_target"] > base["ev_ebitda_target"]
    assert "multiplos" in z
    d, z = aplicar_choques(_corp(sin_rerating=["pe", "ev_ebitda"]), None, p, comunes)
    assert d["valuation"]["multiples"] == base and "multiplos" not in z


def test_bloque_montecarlo_valida_claves():
    with pytest.raises(ModelError, match="Claves desconocidas"):
        bloque_modelo(_corp(sin_rerating=["pe"], otra_cosa=1))
    with pytest.raises(ModelError, match="no es un método"):
        bloque_modelo(_corp(sin_rerating=["dcf"]))
    d = _corp(sin_rerating=["dividend_yield"])
    with pytest.raises(ModelError, match="no captura"):
        bloque_modelo(d)
    assert bloque_modelo(_corp(sin_rerating=["pe"]))["sin_rerating"] == ["pe"]


def test_validar_acepta_y_rechaza_el_bloque(tmp_path, capsys):
    from tools.modelo.__main__ import cmd_validar
    ok, malo = tmp_path / "ok.yaml", tmp_path / "malo.yaml"
    ok.write_text(yaml.safe_dump(_corp(sin_rerating=["pe"])), encoding="utf-8")
    malo.write_text(yaml.safe_dump(_corp(sin_rerating=["pe"], foo=1)), encoding="utf-8")
    assert cmd_validar(ok) == 0
    assert cmd_validar(malo) == 1 and "Claves desconocidas" in capsys.readouterr().out


# ---- 3. commodities
def _cfg_cobre(**extra):
    return _cfg(commodities={"cobre": {"sigma_rel": 0.25, "fuente": "valor de prueba"}}, **extra)


def test_commodity_sin_sigma_es_error_de_validacion():
    d = _corp(commodities=[{"nombre": "unobtainium", "elasticidad_ingresos": 1, "elasticidad_ebitda": 1}])
    with pytest.raises(ModelError, match="no tiene σ"):
        bloque_modelo(d, parametros(_cfg_cobre()))
    with pytest.raises(ModelError, match="Claves desconocidas"):
        bloque_modelo(_corp(commodities=[{"nombre": "cobre", "elasticidad_ingresos": 1, "elasticidad_ebitda": 1,
                                          "beta": 2}]), parametros(_cfg_cobre()))


def test_commodity_responde_en_la_direccion_esperada():
    p = parametros(_cfg_cobre())
    d = _corp(commodities=[{"nombre": "cobre", "elasticidad_ingresos": 0.85, "elasticidad_ebitda": 1.6}])
    base = run_model(d)
    res = {}
    for zc in (-1.0, 1.0):
        comunes = {**sorteo_comun(1, 0, ["cobre"]), "commodity:cobre": zc}
        dd, z = aplicar_choques(d, None, p, comunes)
        assert z["commodity:cobre"] == zc and etiqueta("commodity:cobre") == "Commodities: cobre"
        res[zc] = run_model(dd)
        f = math.exp(0.25 * zc - 0.25 ** 2 / 2)
        est, est0 = res[zc].summary["estimates"], base.summary["estimates"]
        anios = sorted(est)[1:]          # el primer año proyectado es el de la fecha del precio (solo la fracción restante)
        for y in anios:
            # centrado por emisora: F = exp(e σ z − (e σ)²/2), media 1 para cualquier elasticidad
            fi = math.exp(0.85 * 0.25 * zc - (0.85 * 0.25) ** 2 / 2)
            fe = math.exp(1.6 * 0.25 * zc - (1.6 * 0.25) ** 2 / 2)
            assert est[y]["revenue"] / est0[y]["revenue"] == pytest.approx(fi, rel=1e-9)
            assert est[y]["ebitda"] / est0[y]["ebitda"] == pytest.approx(fe, rel=1e-9)
    assert res[1.0].summary["target_price"] > base.summary["target_price"] > res[-1.0].summary["target_price"]


def test_dos_emisoras_reciben_el_mismo_factor_de_commodity():
    p = parametros(_cfg_cobre(corporativo={"crecimiento_ingresos_pb": 200, "margen_ebitda_rel": 0.08}))
    coms = [{"nombre": "cobre", "elasticidad_ingresos": 1.0, "elasticidad_ebitda": 1.0}]
    a, b = _corp("MINA_A", commodities=coms), _corp("MINA_B", commodities=coms)
    for i in range(5):
        comunes = sorteo_comun(7, i, ["cobre"])
        _, za = aplicar_choques(a, random.Random(1), p, comunes)
        _, zb = aplicar_choques(b, random.Random(2), p, comunes)
        assert za["commodity:cobre"] == zb["commodity:cobre"] == comunes["commodity:cobre"]
        assert za["margen"] != zb["margen"]                     # los idiosincráticos sí difieren
    # agregar otro commodity a la config no cambia el z del cobre en la simulación i
    assert sorteo_comun(7, 3, ["cobre"])["commodity:cobre"] == sorteo_comun(7, 3, ["cobre", "zinc"])["commodity:cobre"]


# ---- 4. simulación conjunta
def test_choques_comunes_identicos_entre_emisoras():
    p = parametros()
    a, b = _corp("EMI_A"), _corp("EMI_B", sector="materiales")
    for i in (0, 1, 17):
        comunes = sorteo_comun(p["semilla"], i)
        _, za = aplicar_choques(a, random.Random(11), p, comunes)
        _, zb = aplicar_choques(b, random.Random(99), p, comunes)
        for k in ("ke", "g", "multiplos"):
            assert za[k] == zb[k] == comunes[k]
    assert sorteo_comun(p["semilla"], 0) != sorteo_comun(p["semilla"], 1)
    # de punta a punta: sin idiosincráticos, dos emisoras iguales con distinto ticker dan el MISMO vector de PO
    cfg = _cfg(costo_capital_pb=100, crecimiento_terminal_pb=50, multiplos_rel=0.15)
    ma, mb = simular(_corp("EMI_A"), n=60, cfg=cfg), simular(_corp("EMI_B"), n=60, cfg=cfg)
    assert ma["semilla"] != mb["semilla"] and ma["semilla_comun"] == mb["semilla_comun"]
    assert ma["po_simulados"] == mb["po_simulados"] and len(ma["po_simulados"]) == 60
    # con idiosincráticos, difieren pero siguen muy correlacionados por los comunes
    cfg = _cfg(costo_capital_pb=100, crecimiento_terminal_pb=50, multiplos_rel=0.15,
               corporativo={"crecimiento_ingresos_pb": 200, "margen_ebitda_rel": 0.08, "capex_rel": 0.10})
    ma, mb = simular(_corp("EMI_A"), n=200, cfg=cfg), simular(_corp("EMI_B"), n=200, cfg=cfg)
    assert ma["po_simulados"] != mb["po_simulados"]
    from tools.modelo.montecarlo import _corr
    pares = [(x, y) for x, y in zip(ma["po_simulados"], mb["po_simulados"]) if x is not None and y is not None]
    assert _corr([x for x, _ in pares], [y for _, y in pares]) > 0.2


def test_rechazo_por_choques_comunes_queda_null():
    """WACC − g pegado al mínimo: los Ke bajos se rechazan por los comunes y quedan en null (no se re-sortean)."""
    d = _corp()
    d["valuation"]["terminal_growth"] = 0.075        # WACC base 10.04%: spread de 2.54 pp contra el mínimo de 2
    cfg = _cfg(costo_capital_pb=100,
               corporativo={"crecimiento_ingresos_pb": 200, "margen_ebitda_rel": 0.08, "capex_rel": 0.10})
    mc = simular(d, n=120, cfg=cfg)
    nulos = sum(1 for x in mc["po_simulados"] if x is None)
    assert nulos == mc["descartadas_conjuntas"] == mc["descartadas_por_comunes"] > 0
    assert mc["simulaciones"] == 120 - nulos == sum(mc["histograma"]["frecuencias"])
    # el estado del mundo no depende de la emisora: los índices rechazados son los de Ke bajo
    zs = [sorteo_comun(mc["semilla_comun"], i)["ke"] for i in range(120)]
    assert max(z for z, x in zip(zs, mc["po_simulados"]) if x is None) < min(
        z for z, x in zip(zs, mc["po_simulados"]) if x is not None) + 1.0


# ---- montecarlo-portafolio
def _tablero(mcs: dict) -> list[dict]:
    rows = []
    for tk, m in mcs.items():
        dy = m["rendimiento_dividendo_ntm"]
        up = m["po_base"] / m["precio"] - 1
        rows.append({"ticker": tk, "price": m["precio"], "target_price": m["po_base"], "dividend_yield_ntm": dy,
                     "upside": up, "expected_total_return": up + dy})
    return rows


def test_montecarlo_portafolio_con_dos_emisoras(tmp_path):
    cfg = _cfg(costo_capital_pb=100, crecimiento_terminal_pb=50, multiplos_rel=0.15,
               corporativo={"crecimiento_ingresos_pb": 200, "margen_ebitda_rel": 0.08, "capex_rel": 0.10})
    a = _corp("EMI_A")
    b = _corp("EMI_B")
    b["market"]["price"] = 40.0
    mcs = {"EMI_A": simular(a, n=300, cfg=cfg), "EMI_B": simular(b, n=300, cfg=cfg)}
    mcs["EMI_B"]["po_simulados"][5] = None                     # una simulación rechazada en B
    tab = tmp_path / "tablero.json"
    tab.write_text(json.dumps(_tablero(mcs)), encoding="utf-8")
    vistas = tmp_path / "vistas.yaml"
    vistas.write_text(yaml.safe_dump({
        "ipc_objetivo": {"base": {"nivel": 70000}},
        "portafolio_modelo": [{"ticker": "EMI_A", "peso": 0.7, "peso_ipc": 0.4},
                              {"ticker": "EMI_B", "peso": 0.3, "peso_ipc": 0.6}]}), encoding="utf-8")
    r = calcular(vistas, tab, cargar_mc=lambda t: mcs[t])
    validos = [i for i in range(300) if all(mcs[t]["po_simulados"][i] is not None for t in mcs)]
    assert r["simulaciones_indice"] == 300 and r["simulaciones_validas"] == len(validos) == 300 - r["excluidas"]
    assert 5 not in validos and r["excluidas_por_emisora"]["EMI_B"] >= 1
    # RTE del portafolio en la simulación 0, a mano
    i0 = validos[0]
    rte = {t: mcs[t]["po_simulados"][i0] / mcs[t]["precio"] - 1 + mcs[t]["rendimiento_dividendo_ntm"] for t in mcs}
    port0 = 0.7 * rte["EMI_A"] + 0.3 * rte["EMI_B"]
    ipc0 = 0.4 * rte["EMI_A"] + 0.6 * rte["EMI_B"]
    s = r["rte_portafolio"]
    assert s["p5"] <= s["p10"] <= s["p50"] <= s["p90"] <= s["p95"]
    assert r["activo"]["base"] == pytest.approx(r["rte_portafolio"]["base"] - r["rte_ipc"]["base"])
    assert 0 <= r["prob_portafolio_supera_ipc"] <= 1 and 0 <= r["prob_rte_ipc_positivo"] <= 1
    # con idiosincráticos, los comunes explican una parte; el Ke es el factor común principal
    assert 0.2 < r["varianza_comun"]["portafolio"]["fraccion_varianza_comunes"] < 1
    assert r["varianza_comun"]["portafolio"]["r2_por_factor"][0]["choque"] == "ke"
    assert r["nivel_ipc"]["base_actual"] == 70000
    # la media muestral del RTE del portafolio coincide con la suma ponderada calculada a mano
    media = sum(0.7 * (mcs["EMI_A"]["po_simulados"][i] / 50.0 - 1 + mcs["EMI_A"]["rendimiento_dividendo_ntm"])
                + 0.3 * (mcs["EMI_B"]["po_simulados"][i] / 40.0 - 1 + mcs["EMI_B"]["rendimiento_dividendo_ntm"])
                for i in validos) / len(validos)
    assert s["media"] == pytest.approx(media)
    assert port0 != ipc0
    # sin idiosincráticos, toda la varianza es común
    cfg0 = _cfg(costo_capital_pb=100, crecimiento_terminal_pb=50, multiplos_rel=0.15)
    mcs0 = {"EMI_A": simular(a, n=150, cfg=cfg0), "EMI_B": simular(b, n=150, cfg=cfg0)}
    tab.write_text(json.dumps(_tablero(mcs0)), encoding="utf-8")
    r0 = calcular(vistas, tab, cargar_mc=lambda t: mcs0[t])
    assert r0["varianza_comun"]["portafolio"]["fraccion_varianza_comunes"] > 0.97


def test_montecarlo_portafolio_rechaza_simulacion_no_conjunta(tmp_path):
    cfg = _cfg(costo_capital_pb=100)
    mcs = {"EMI_A": simular(_corp("EMI_A"), n=20, cfg=cfg)}
    del mcs["EMI_A"]["po_simulados"]
    tab = tmp_path / "tablero.json"
    tab.write_text(json.dumps(_tablero(mcs)), encoding="utf-8")
    vistas = tmp_path / "vistas.yaml"
    vistas.write_text(yaml.safe_dump({"portafolio_modelo": [{"ticker": "EMI_A", "peso": 1.0, "peso_ipc": 1.0}]}))
    with pytest.raises(ModelError, match="conjunta"):
        calcular(vistas, tab, cargar_mc=lambda t: mcs[t])


def test_multiplicador_de_commodity_con_media_1_para_elasticidad_negativa():
    """Con elasticidad negativa (energía como costo) el EBITDA esperado no debe subir por la convexidad."""
    import random as _r
    sig, e = 0.37, -0.35
    rng = _r.Random(7)
    vals = [math.exp(e * sig * z - (e * sig) ** 2 / 2) for z in (rng.gauss(0, 1) for _ in range(200000))]
    assert sum(vals) / len(vals) == pytest.approx(1.0, abs=2e-3)


def test_choque_operativo_pesa_solo_la_parte_restante_del_anio_en_curso():
    """El año de la fecha del precio solo recibe la fracción restante del choque (decisión del Head 2026-12-11)."""
    from tools.modelo.montecarlo import _exposicion
    p = parametros(_cfg(corporativo={"margen_ebitda_rel": 0.10, "crecimiento_ingresos_pb": 300}))
    d0 = _corp(sector="sin_sigma")
    n = d0["meta"].get("projection_years", 5)
    w = _exposicion(d0, n)
    m0, g0 = d0["assumptions"]["ebitda_margin"], d0["assumptions"]["revenue_growth"]
    g0 = g0 if isinstance(g0, list) else [g0] * n
    d, z = aplicar_choques(d0, random.Random(11), p)
    m, g = d["assumptions"]["ebitda_margin"], d["assumptions"]["revenue_growth"]
    assert 0 < w[0] < 1 and all(x == 1.0 for x in w[1:])
    # relativo: (m_k / m0 − 1) = w_k (f − 1); aditivo: g_k − g0_k = w_k δ
    assert (m[0] / m0 - 1) == pytest.approx(w[0] * (m[1] / m0 - 1))
    assert (g[0] - g0[0]) == pytest.approx(w[0] * (g[1] - g0[1]))


def test_crecimiento_por_sector_con_choque_anual_independiente():
    from tools.modelo.montecarlo import sigma_crecimiento_anual
    p = parametros(_cfg(corporativo={"crecimiento_ingresos_pb": 200,
                                     "crecimiento_ingresos_anual_por_sector": {"consumo": 0.05}}))
    assert sigma_crecimiento_anual(p, "consumo") == 0.05 and sigma_crecimiento_anual(p, "telecom_medios") is None
    d0 = _corp(sector="consumo")
    n = d0["meta"].get("projection_years", 5)
    g0 = d0["assumptions"]["revenue_growth"]
    g0 = g0 if isinstance(g0, list) else [g0] * n
    d, z = aplicar_choques(d0, random.Random(3), p)
    dg = [a - b for a, b in zip(d["assumptions"]["revenue_growth"], g0)]
    assert len(set(round(x, 12) for x in dg[1:])) == n - 1      # un choque distinto por año (no persistente)
    # sector sin σ propio: desplazamiento persistente igual en todos los años completos
    d, z = aplicar_choques(_corp(sector="telecom_medios"), random.Random(3), p)
    g1 = d["assumptions"]["revenue_growth"]
    g1 = g1 if isinstance(g1, list) else [g1] * n
    dg = [a - b for a, b in zip(g1, g0)]
    assert dg[1] == pytest.approx(dg[-1])
