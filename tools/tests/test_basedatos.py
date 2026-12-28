"""Pruebas de la base SQLite consolidada (tools/dashboard/basedatos.py)."""
import sqlite3

import pytest

import tools.dashboard.basedatos as bd


def _con(tmp_path):
    p = bd.construir_db(tmp_path / "prueba.db")
    return sqlite3.connect(p)


def test_origen_y_estimados(tmp_path):
    c = _con(tmp_path)
    origenes = {r[0] for r in c.execute("SELECT DISTINCT origen FROM cifras")}
    assert origenes <= {"motor", "financieros", "derivada"}
    from tools.dashboard import casa
    (n,) = c.execute("SELECT COUNT(*) FROM cifras WHERE es_estimado=1 AND fuente <> ?",
                     (f"Estimado {casa()['nombre']}",)).fetchone()
    assert n == 0
    (n,) = c.execute("SELECT COUNT(*) FROM cifras WHERE origen='motor' AND metrica IN "
                     "('utilidad_bruta','ingresos_por_intereses')").fetchone()
    assert n == 0


def test_foto_es_acumulativa_y_reemplaza_el_mismo_dia(tmp_path, monkeypatch):
    monkeypatch.setattr(bd, "HIST_DIR", tmp_path / "hist")
    db = tmp_path / "f.db"
    bd.foto("primera", "2026-01-01", db)
    bd.foto("segunda", "2026-01-02", db)
    bd.foto("segunda bis", "2026-01-02", db)
    c = sqlite3.connect(db)
    assert [r[0] for r in c.execute("SELECT motivo FROM fotos ORDER BY fecha_corte")] == ["primera", "segunda bis"]
    n1 = c.execute("SELECT COUNT(*) FROM fotos_cifras WHERE fecha_corte='2026-01-01'").fetchone()[0]
    assert n1 == c.execute("SELECT COUNT(*) FROM cifras WHERE frecuencia='trimestral'").fetchone()[0]
    # historial unificado: lo anual y la valuación no se fotografían aquí (viven en los envíos de consenso)
    assert c.execute("SELECT COUNT(*) FROM fotos_cifras WHERE frecuencia<>'trimestral'").fetchone()[0] == 0
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='fotos_valuacion'").fetchone()


def test_pagina_lee_de_la_base_sin_perder_nada(tmp_path):
    """Lo que la página lee de la base es idéntico a lo que sale de los YAML."""
    import json

    import tools.dashboard as dash

    db = bd.construir_db(tmp_path / "eq.db")
    norm = lambda x: json.loads(json.dumps(x, default=str))  # noqa: E731
    a = {e["ticker"]: {k: v for k, v in e.items() if k not in ("_del_motor", "carpeta")}
         for e in norm(dash.datos_casa())["emisoras"]}
    b = {e["ticker"]: e for e in norm(bd.datos_desde_db(db))["emisoras"]}
    assert a.keys() == b.keys()
    for tk in a:
        for k, v in a[tk].items():
            got = b[tk].get(k)
            if k in ("anual", "trimestral"):  # la base agrega el origen por cifra; lo demás debe ser idéntico
                got = {kk: vv for kk, vv in got.items() if kk != "origen"}
            assert got == v, (tk, k)


def test_construir_sin_plantilla_de_pagina_deja_solo_la_base(tmp_path, monkeypatch):
    """La plantilla abierta no lleva la página web: `construir` genera la base y no escribe HTML."""
    import tools.dashboard as dash

    monkeypatch.setattr(dash, "WEB_DIR", tmp_path / "web")
    monkeypatch.setattr(dash, "PLANTILLA", tmp_path / "no_existe.html")
    out = dash.construir(tmp_path / "solo.db")
    assert out == tmp_path / "solo.db" and out.exists() and not (tmp_path / "web").exists()
    with pytest.raises(FileNotFoundError):
        dash.pagina({"casa": "x", "emisoras": []})


def test_construir_usa_la_base(tmp_path, monkeypatch):
    import tools.dashboard as dash

    if not dash.PLANTILLA.exists():
        pytest.skip("esta copia no incluye la página web del dashboard")

    monkeypatch.setattr(dash, "WEB_DIR", tmp_path)
    dash.construir(tmp_path / "web.db")
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert (tmp_path / "web.db").exists() and '"emisoras":[' in html
    # la página es pública: no lleva rutas internas del repositorio
    assert "research/" not in html and "analyst-" not in html


def test_perfil_aseguradora(tmp_path):
    """Q (seguros, modelo banco): etiquetas propias y utilidad técnica = primas devengadas − costo técnico."""
    db = bd.construir_db(tmp_path / "q.db")
    q = next((e for e in bd.datos_desde_db(db)["emisoras"] if e["ticker"] == "Q"), None)
    if q is None:
        return
    assert q["perfil"] == "aseguradora"
    et = {m["clave"]: m["etiqueta"] for m in q["metricas"]}
    assert et["margen_financiero_ajustado"] == "Utilidad técnica"
    a = q["anual"]["datos"]
    for p, v in a["margen_financiero_ajustado"].items():
        if v is not None:
            assert abs(v - (a["ingresos_por_intereses"][p] - a["estimaciones_preventivas"][p])) < 1e-6
    # los bancos conservan la definición original
    g = next(e for e in bd.datos_desde_db(db)["emisoras"] if e["ticker"] == "GFNORTE")
    assert g["perfil"] is None and g["metricas"][3]["formula"].startswith("Calculado: margen financiero")
