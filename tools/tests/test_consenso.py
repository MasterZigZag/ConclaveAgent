"""Rondas de consenso a ciegas (tools/consenso): bajar, verificar, enviar y revisar con una ronda ficticia."""
import copy
import time
import json

import pytest
import yaml

import tools.consenso as c
from tools.tests.test_modelo import CORP

JUICIO = {"assumptions": copy.deepcopy(CORP["assumptions"]) | {"rationale": {"revenue": "Crecimiento ficticio para la prueba del circuito"}},
          "valuation": copy.deepcopy(CORP["valuation"]) | {"rationale": "Valuación ficticia para la prueba del circuito"}}


def _organizador(tmp_path):
    """Repositorio del organizador con la ronda T1 (una emisora ficticia) y el macro de referencia."""
    org = tmp_path / "organizador"
    base = copy.deepcopy(CORP)
    base["meta"] |= {"serie": "*", "analyst": None, "last_update": CORP["market"]["price_date"]}
    base["market"]["minority_interest"] = None          # juicio de la casa
    base["assumptions"] = {k: None for k in CORP["assumptions"]}
    base["valuation"] = {"beta": None, "terminal_growth": None, "weights": {"dcf": None, "ev_ebitda": None}}
    d = org / "rondas" / "T1"
    (d / "DEMO").mkdir(parents=True)
    (d / "DEMO" / "modelo_base.yaml").write_text(yaml.safe_dump(base, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (d / "DEMO" / "datos_demo.md").write_text("# Datos ficticios\n", encoding="utf-8")
    (d / "supuestos_macro.yaml").write_text("estado: vigente\nlargo_plazo: {crecimiento_nominal: 0.06}\n", encoding="utf-8")
    (d / "ronda.yaml").write_text(yaml.safe_dump({
        "id": "T1", "nombre": "Ronda de prueba", "estado": "abierta", "fecha_corte": CORP["market"]["price_date"],
        "macro_referencia": "supuestos_macro.yaml",
        "calificaciones": {"compra_min_rendimiento": 0.15, "venta_max_rendimiento": 0.0},
        "emisoras": [{"ticker": "DEMO", "sector": "consumo", "tipo": "corporativo", "moneda": "MXN"}]}), encoding="utf-8")
    return org


def _casa(tmp_path, org, id_, g=0.04, completar=True):
    casa = tmp_path / "casas" / id_
    (casa / "research").mkdir(parents=True)
    (casa / "research" / "equipo.yaml").write_text(yaml.safe_dump(
        {"id": id_, "nombre": f"Casa {id_}", "harness": "prueba", "proveedor_llm": "ninguno", "modelo_llm": "modelo-x"}), encoding="utf-8")
    (casa / "research" / "config.yaml").write_text("calificaciones: {compra_min_rendimiento: 0.15, venta_max_rendimiento: 0.0}\n", encoding="utf-8")
    c.instalar("T1", casa, org)
    if completar:
        ruta = c.ruta_modelo(casa, {"sector": "consumo", "ticker": "DEMO"})
        m = yaml.safe_load(ruta.read_text(encoding="utf-8"))
        m["market"]["minority_interest"] = 500
        m["assumptions"], m["valuation"] = copy.deepcopy(JUICIO["assumptions"]), copy.deepcopy(JUICIO["valuation"])
        m["valuation"]["terminal_growth"] = g
        ruta.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")
        (ruta.parent / "notas.md").write_text("# Notas\nTesis ficticia.\n", encoding="utf-8")
    return casa


def test_formato_de_notas(tmp_path):
    org = _organizador(tmp_path)
    r = org / "rondas" / "T1" / "ronda.yaml"
    huella = c.huella_ronda(c.cargar_ronda("T1", org))
    r.write_text(r.read_text(encoding="utf-8") + "formato_notas: 1\n", encoding="utf-8")
    assert c.huella_ronda(c.cargar_ronda("T1", org)) == huella
    casa = _casa(tmp_path, org, "alfa")
    notas = casa / "research" / "cobertura" / "consumo" / "DEMO" / "notas.md"
    def ver():
        return c.verificar("T1", casa, org)["DEMO"]
    assert "faltan secciones" in ver()["problemas"][0]                       # la nota libre ya no basta
    notas.write_text(c.base_notas(c.cargar_ronda("T1", org), "DEMO"), encoding="utf-8")
    assert "DEMO" in notas.read_text(encoding="utf-8") and ["sin contenido" in p for p in ver()["problemas"]] == [True]
    s = ver()["resumen"]
    def llenar(po, rend, rating):
        largo = "Texto ficticio con una explicación suficiente para que la sección tenga algo de contenido que leer."
        cuerpo = {t: largo for t in c._notas.SECCIONES} | {"Recomendación y precio objetivo": f"**{rating}**, PO MXN {po:,.2f}, rendimiento {rend * 100:.1f}%.", "Datos pendientes": "Ninguno."}
        notas.write_text("# DEMO\n" + "".join(f"## {n}. {t.upper()}\n\n### Detalle\n{x}\n" for n, (t, x) in enumerate(cuerpo.items(), 1)), encoding="utf-8")
    llenar(s["target_price"], s["expected_total_return"], s["rating"])
    assert ver()["estado"] == "ok" and c.enviar("T1", casa, org)[0]["emisoras"]
    llenar(s["target_price"] + 1, s["expected_total_return"] + 0.01, "OTRA")
    assert len(ver()["problemas"]) == 3                                      # quedó desactualizada: recomendación, precio y rendimiento
    r.write_text(r.read_text(encoding="utf-8").replace("formato_notas: 1", "formato_notas: 2"), encoding="utf-8")
    assert "actualiza las herramientas" in ver()["problemas"][0]


def test_cifras_de_las_notas(tmp_path):
    f = tmp_path / "notas.md"
    def faltas(linea, rating="VENTA", po=1024.5, rend=-0.115):
        f.write_text(f"## Recomendación y precio objetivo\n{linea}\n", encoding="utf-8")
        return [p for p in c._notas.problemas(f, {"rating": rating, "target_price": po, "expected_total_return": rend}) if "«" in p and "##" not in p]
    for bien in ("VENTA MXN1,024.50, -11.5%", "__VENTA__ | $1024.50 | \u201111.5 %", "**VENTA** (antes MANTENER), PO a 12 meses 1,024.50; (11.5%)", "| VENTA | 1,024.50 | −11.5% |"):
        assert faltas(bien) == [], bien
    assert len(faltas("COMPRA 31.00, 25.0%. Antes VENTA 1,024.50 y -11.5%")) == 1
    assert len(faltas("MANTENER, precio objetivo a 12 meses 24.50, rendimiento 3.4%", "MANTENER", 24.5, 0.1203)) == 1     # el 12 es el plazo
    assert len(faltas("VENTA 1,024.50, 11.5%")) == 1                          # signo contrario
    f.write_text("## Tesis\n" + "\n" * 390_000, encoding="utf-8")
    antes = time.monotonic()
    assert c._notas.problemas(f, None) and time.monotonic() - antes < 5
    assert c._notas.problemas(tmp_path, None) == ["notas.md no se puede leer"]


def test_bajar_instala_sin_sobrescribir(tmp_path):
    org = _organizador(tmp_path)
    casa = _casa(tmp_path, org, "alfa", completar=False)
    ruta = c.ruta_modelo(casa, {"sector": "consumo", "ticker": "DEMO"})
    assert ruta.exists() and (ruta.parent / "insumos" / "datos_demo.md").exists()
    assert (casa / "research" / "macro" / "supuestos_macro.yaml").exists()
    ruta.write_text("meta: {ticker: MIO}\n", encoding="utf-8")
    avisos = c.instalar("T1", casa, org)
    assert "no se toca" in " ".join(avisos) and "MIO" in ruta.read_text(encoding="utf-8")


def test_verificar_exige_datos_intactos_juicio_completo_y_modelo_que_corra(tmp_path):
    org = _organizador(tmp_path)
    sin_llenar = c.verificar("T1", _casa(tmp_path, org, "beta", completar=False), org)["DEMO"]
    assert sin_llenar["estado"] == "con_problemas"
    assert any("sigue en null" in p for p in sin_llenar["problemas"]) and any("no corre" in p for p in sin_llenar["problemas"])
    casa = _casa(tmp_path, org, "gama")
    assert c.verificar("T1", casa, org)["DEMO"]["estado"] == "ok"
    ruta = c.ruta_modelo(casa, {"sector": "consumo", "ticker": "DEMO"})
    m = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    m["historical"]["revenue"][-1] += 1
    m["market"]["net_debt"] = 1
    ruta.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")
    problemas = c.verificar("T1", casa, org)["DEMO"]["problemas"]
    assert "historical.revenue cambió respecto del paquete" in problemas and "market.net_debt cambió respecto del paquete" in problemas


def test_enviar_lleva_la_huella_y_revisar_reproduce_el_po(tmp_path):
    org = _organizador(tmp_path)
    casa = _casa(tmp_path, org, "delta")
    env, ruta, _ = c.enviar("T1", casa, org)
    assert env["corrida"]["hash_paquete_insumos"] == f"T1:{c.huella_ronda(c.cargar_ronda('T1', org))}"
    assert [e["ticker"] for e in env["emisoras"]] == ["DEMO"] and ruta.parent.name == "T1"
    r = c.revisar(casa, "T1", org)
    assert r["aceptadas"] == ["DEMO"] and not r["rechazadas"]
    # un envío cuyo PO no sale del modelo entregado se rechaza
    trucado = json.loads(ruta.read_text(encoding="utf-8"))
    trucado["emisoras"][0]["target_price"] *= 1.2
    trucado["corrida"]["generado"] = "9999-01-01T00:00:00"
    (ruta.parent / "trucado.json").write_text(json.dumps(trucado), encoding="utf-8")
    r = c.revisar(casa, "T1", org)
    assert not r["aceptadas"] and "no se reproduce" in r["rechazadas"]["DEMO"][0]


def test_enviar_rechaza_la_identidad_de_la_plantilla_y_modelos_con_problemas(tmp_path):
    org = _organizador(tmp_path)
    with pytest.raises(c.ErrorConsenso, match="identidad"):
        c.enviar("T1", _casa(tmp_path, org, c.ID_PLANTILLA), org)
    with pytest.raises(c.ErrorConsenso, match="problemas"):
        c.enviar("T1", _casa(tmp_path, org, "epsilon", completar=False), org)


def test_el_ke_de_cada_casa_entra_en_su_modelo_y_no_contamina_al_organizador(tmp_path, monkeypatch):
    from tools.modelo import core
    monkeypatch.undo()          # conftest apaga el Ke propio para las pruebas del motor; aquí es lo que se prueba
    org = _organizador(tmp_path)
    a, b = _casa(tmp_path, org, "ke-capm"), _casa(tmp_path, org, "ke-propio")
    (b / "research" / "config.yaml").write_text(
        "calificaciones: {compra_min_rendimiento: 0.15, venta_max_rendimiento: 0.0}\ncosto_capital: {ke_mxn_fijo: 0.2}\n", encoding="utf-8")
    antes = (core.CONFIG_PATH, core.MACRO_PATH)
    ke_a = c.verificar("T1", a, org)["DEMO"]["resumen"]["cost_of_equity"]
    ke_b = c.verificar("T1", b, org)["DEMO"]["resumen"]["cost_of_equity"]
    assert ke_b == pytest.approx(0.2) and ke_a != pytest.approx(0.2)
    assert (core.CONFIG_PATH, core.MACRO_PATH) == antes


def test_ronda_de_datos_propios(tmp_path):
    """La casa captura su historia con fuente; lo que fija la ronda sigue intacto y las rondas comunes no cambian."""
    org = _organizador(tmp_path)
    comun = c.huella_ronda(c.cargar_ronda("T1", org))
    d = org / "rondas" / "T1"
    r = yaml.safe_load((d / "ronda.yaml").read_text(encoding="utf-8"))
    (d / "ronda.yaml").write_text(yaml.safe_dump(r | {"datos": "comunes"}), encoding="utf-8")
    assert c.huella_ronda(c.cargar_ronda("T1", org)) == comun
    (d / "ronda.yaml").write_text(yaml.safe_dump(r | {"datos": "propios"}), encoding="utf-8")
    assert c.huella_ronda(c.cargar_ronda("T1", org)) != comun
    base = yaml.safe_load((d / "DEMO" / "modelo_base.yaml").read_text(encoding="utf-8"))
    historia, deuda = copy.deepcopy(base["historical"]), base["market"]["net_debt"]
    n = len(historia["years"])
    base["historical"] = {k: v if k == "years" else (None if k == "source" else [None] * n) for k, v in historia.items()} | {"source": None}
    base["market"]["net_debt"] = None
    (d / "DEMO" / "modelo_base.yaml").write_text(yaml.safe_dump(base, sort_keys=False), encoding="utf-8")

    casa = _casa(tmp_path, org, "zeta")
    problemas = c.verificar("T1", casa, org)["DEMO"]["problemas"]
    assert "market.net_debt sigue en null" in problemas and any("faltan datos" in p for p in problemas)
    assert any("historical.source" in p for p in problemas) and any("fuentes.md" in p for p in problemas)

    ruta = c.ruta_modelo(casa, {"sector": "consumo", "ticker": "DEMO"})
    m = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    m["historical"] = historia | {"source": "Informe anual ficticio 2025, estados dictaminados"}
    m["historical"]["revenue"][-1] += 1          # una cifra distinta a la de otra casa no se rechaza
    m["market"]["net_debt"] = deuda
    ruta.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (ruta.parent / "fuentes.md").write_text("| Informe anual | https://ejemplo.mx/informe.pdf |\n", encoding="utf-8")
    assert c.verificar("T1", casa, org)["DEMO"]["estado"] == "ok"
    c.enviar("T1", casa, org)
    assert c.revisar(casa, "T1", org)["aceptadas"] == ["DEMO"]

    m["market"]["price"] += 1
    ruta.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert "market.price cambió respecto de la ronda" in c.verificar("T1", casa, org)["DEMO"]["problemas"]
