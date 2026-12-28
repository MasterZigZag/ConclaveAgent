"""Pruebas del dashboard web (validador de financieros.yaml y generador)."""
import json
import shutil
from pathlib import Path

import pytest
import yaml

import tools.dashboard as dash

WALMEX = dash.COVERAGE / "consumo" / "WALMEX"


def _carpeta(tmp_path: Path, fin: dict) -> Path:
    d = tmp_path / "WALMEX"
    d.mkdir()
    shutil.copy(WALMEX / "modelo.yaml", d / "modelo.yaml")
    shutil.copytree(WALMEX / "output", d / "output", ignore=shutil.ignore_patterns("*.xlsx"))
    p = d / "financieros.yaml"
    p.write_text(yaml.safe_dump(fin, allow_unicode=True), encoding="utf-8")
    return p


def _anual_modelo(clave: str) -> dict:
    r = json.loads((WALMEX / "output" / "resumen.json").read_text(encoding="utf-8"))
    return dict(zip(r["series"]["years"], r["series"]["sheets"]["Resultados"][clave]))


def _fin_base(ingresos_4t26: float) -> dict:
    ing = _anual_modelo("Ingresos")
    q25 = [ing["2025A"] / 4] * 4
    q26 = [240000.0, 250000.0, 254795.0, ingresos_4t26]
    return {
        "ticker": "WALMEX", "moneda": "MXN", "unidades": "millones",
        "anual": {"periodos": ["2025A", "2026E"], "utilidad_bruta": [240000, 245000],
                  "fuentes": {"2025A": "comunicado 4T25"}, "supuestos": "margen bruto estable"},
        "trimestral": {"periodos": ["1T25", "2T25", "3T25", "4T25", "1T26", "2T26", "3T26", "4T26E"],
                       "ingresos": q25 + q26,
                       "fuentes": {p: "comunicado" for p in ["1T25", "2T25", "3T25", "4T25", "1T26", "2T26", "3T26"]},
                       "supuestos": "estacionalidad 2024-2025"},
        "notas": {m: "no aplica: prueba" for m in ["utilidad_bruta", "ebitda", "ebit", "utilidad_neta"]},
    }


def test_etiquetas_metodos_y_conviccion_del_reporte_aprobado(tmp_path):
    rep = tmp_path / "reportes"
    rep.mkdir()
    (rep / "2026-12-01_inicio.md").write_text(
        "---\nestado: aprobado\nrevisado_por: head-of-research\nconviccion: baja\n"
        "etiquetas_metodos: {pe: \"Escenario de fusión\"}\n---\n# x\n", encoding="utf-8")
    (rep / "2026-12-09_trimestral.md").write_text(  # borrador posterior: no cuenta
        "---\nestado: borrador\nconviccion: alta\n---\n# y\n", encoding="utf-8")
    fm = dash._reporte_vigente(tmp_path)
    assert fm["conviccion"] == "baja"
    etq = dash._etiquetas_metodos({"dcf": 1.0, "pe": 2.0}, fm, "Volaris")
    assert etq == {"dcf": "DCF (FCFF)", "pe": "Escenario de fusión"}
    assert dash._etiquetas_metodos({"dividend_yield": 1.0}, {}, "FIBRA GAP")["dividend_yield"] == "Rendimiento por distribución"


def test_datos_publicos_sin_notas_internas():
    datos = {"casa": "x", "generado": "2026-12-08 10:00", "fuente": "research/base/arquimedes.db", "emisoras": [{
        "ticker": "T", "analyst": "analyst-consumo", "notas": {"cuadre_2025": "ver financieros.yaml"},
        "anual": {"fuentes": {"2021A": "Reporte 4T22 (BMV, x.pdf; fuentes.md F7), ingresos 10"}, "supuestos": "interno",
                  "fuente_modelo": "tools/modelo"},
        "trimestral": {"fuentes": {"4T25": "Prospecto (p. 5; suma en research/cobertura/x/fuentes.md): ingresos 3"},
                       "supuestos": "interno"}}]}
    pub = dash.datos_publicos(datos)
    e = pub["emisoras"][0]
    assert "fuente" not in pub and "analyst" not in e and e["notas"] == {}
    assert e["anual"]["supuestos"] is None and "fuente_modelo" not in e["anual"]
    # la página cita una sola fuente genérica; el detalle por periodo se queda en la base
    assert e["anual"]["fuentes"] == {} and e["trimestral"]["fuentes"] == {}
    assert datos["emisoras"][0]["notas"] and datos["emisoras"][0]["anual"]["fuentes"]  # la base no se toca


def test_pagina_publica_hasta_2031():
    per = ["2024A", "2025A", "2031E", "2032E", "2033E", "2035E"]
    datos = {"casa": "x", "emisoras": [{
        "ticker": "T", "notas": {},
        "anual": {"periodos": per, "n_hist": 2, "datos": {"ingresos": {p: 1.0 for p in per}}, "fuentes": {}},
        "trimestral": {"periodos": [], "datos": {}, "fuentes": {}},
        "estados": {"balance": [{"concepto": "Caja", "valores": {p: 2.0 for p in per}}, {"concepto": "Activo", "seccion": True}]}}]}
    e = dash.datos_publicos(datos)["emisoras"][0]
    assert e["anual"]["periodos"] == ["2024A", "2025A", "2031E"]
    assert set(e["anual"]["datos"]["ingresos"]) == {"2024A", "2025A", "2031E"}
    assert "2032E" not in e["estados"]["balance"][0]["valores"]
    assert datos["emisoras"][0]["anual"]["periodos"][-1] == "2035E"  # la base conserva el horizonte completo


def test_montecarlo_viejo_no_se_publica(tmp_path):
    import json
    carpeta = tmp_path / "X"
    (carpeta / "output").mkdir(parents=True)
    (carpeta / "output" / "montecarlo.json").write_text(json.dumps({"po_base": 10.0, "precio": 9.0}))
    assert dash._montecarlo(carpeta, {"target_price": 11.0, "price": 9.0}) is None
