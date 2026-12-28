"""Pruebas del paquete de envío v1 y del archivo de fotos (datos FICTICIOS)."""
from __future__ import annotations

import copy
import sqlite3

import pytest

from tools.modelo import run_model
from tools.modelo.envio import EnvioError, construir_envio, guardar_foto, validar_envio
from tools.tests.test_modelo import CORP

EQUIPO = {"id": "demo", "nombre": "Equipo demo", "harness": "claude-code", "proveedor_llm": "anthropic",
          "modelo_llm": None, "persona": None}


def _resumen(ticker="DEMO", price=50.0):
    d = copy.deepcopy(CORP)
    d["meta"]["ticker"] = ticker
    d["market"]["price"] = price
    s = run_model(d).summary
    s["last_update"] = s.get("last_update") or s["price_date"]
    return s


def _envio(resumenes, universo=None, fecha="2026-12-02"):
    return construir_envio(resumenes, EQUIPO, fecha, universo=universo, version_motor="abc", version_prompts="def",
                           generado="2026-12-02T15:00:00")


def test_envio_valido_y_formato_largo():
    env = _envio([_resumen()])
    assert validar_envio(env) == []
    e = env["emisoras"][0]
    assert e["rating_score"] in (1, 0, -1)
    assert e["estimates"] and {"fiscal_year", "metric", "value"} == set(e["estimates"][0])
    assert env["id"].startswith("demo_2026-12-02_")


def test_solo_cobertura_aprobada():
    uni = {"DEMO": {"ticker": "DEMO", "estado": "cubierta"}, "OTRA": {"ticker": "OTRA", "estado": "en_proceso"}}
    env = _envio([_resumen("DEMO"), _resumen("OTRA")], universo=uni)
    assert [e["ticker"] for e in env["emisoras"]] == ["DEMO"]
    assert env["excluidas"][0]["ticker"] == "OTRA"


def test_id_deterministico_y_sensible_al_contenido():
    a, b = _envio([_resumen()]), _envio([_resumen()])
    assert a["id"] == b["id"]
    assert _envio([_resumen(price=55.0)])["id"] != a["id"]


def test_esquema_rechaza_errores():
    env = _envio([_resumen()])
    env["emisoras"][0]["rating"] = "COMPRAR"
    del env["emisoras"][0]["target_price"]
    errs = validar_envio(env)
    assert any("rating" in x for x in errs) and any("target_price" in x for x in errs)


def test_fotos_append_only_e_idempotente(tmp_path):
    db = tmp_path / "f.sqlite"
    env1 = _envio([_resumen()])
    assert guardar_foto(env1, db) is True
    assert guardar_foto(env1, db) is False  # mismo contenido: no duplica
    env2 = _envio([_resumen(price=55.0)], fecha="2026-12-03")
    assert guardar_foto(env2, db) is True
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM envios").fetchone()[0] == 2
    # el consenso usa solo el último envío del equipo
    assert con.execute("SELECT n_equipos FROM consenso_actual WHERE ticker='DEMO'").fetchone()[0] == 1
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("UPDATE recomendaciones SET target_price = 1")
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM envios")


def test_foto_invalida_no_se_guarda(tmp_path):
    env = _envio([_resumen()])
    env["emisoras"][0]["rating_score"] = 1 if env["emisoras"][0]["rating"] != "COMPRA" else 0
    with pytest.raises(EnvioError):
        guardar_foto(env, tmp_path / "f.sqlite")
