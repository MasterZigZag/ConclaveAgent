"""Rondas de modelo libre: la casa modela como quiera y entrega sus resultados en el formato común."""
import copy
import datetime as dt

import pytest
import yaml

import tools.consenso as c
from tools.consenso import avisos as canal
from tools.consenso import libre
from tools.modelo import core, run_model

if not (core.REPO_ROOT / "ejemplos" / "banco" / "modelo.yaml").exists():
    pytest.skip("esta casa no conserva los modelos de ejemplo de la plantilla", allow_module_level=True)

EJEMPLO = {t: core.load_yaml(core.REPO_ROOT / "ejemplos" / t / "modelo.yaml") for t in ("corporativo", "banco", "fibra")}
JUICIO = ("minority_interest", "investments_associates", "dividends_ntm_per_share")
PORQUE = "Explicación ficticia para la prueba del circuito"


def _ronda(org, tipo):
    m = EJEMPLO[tipo]
    d = org / "rondas" / "L1"
    (d / "DEMO").mkdir(parents=True)
    ficha = {"meta": {k: v for k, v in m["meta"].items() if k not in ("analyst", "last_update", "projection_years")} | {"ticker": "DEMO"},
             "market": {k: v for k, v in m["market"].items() if k not in JUICIO}, "historical": m["historical"]}
    (d / "DEMO" / "ficha.yaml").write_text(yaml.safe_dump(ficha, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (d / "DEMO" / "datos_demo.md").write_text("# Datos ficticios\n", encoding="utf-8")
    n = min(6, m["meta"]["projection_years"])
    (d / "ronda.yaml").write_text(yaml.safe_dump({
        "id": "L1", "estado": "abierta", "fecha_corte": str(m["market"]["price_date"]), "modelo": "libre", "anos_estimados": n,
        "calificaciones": {"compra_min_rendimiento": 0.15, "venta_max_rendimiento": 0.0},
        "emisoras": [{"ticker": "DEMO", "sector": m["meta"]["sector"], "tipo": tipo, "moneda": m["meta"]["currency"]}]}), encoding="utf-8")
    return org


def _casa(raiz, org, id_="alfa"):
    casa = raiz / "casas" / id_
    (casa / "research").mkdir(parents=True)
    (casa / "research" / "equipo.yaml").write_text(yaml.safe_dump(
        {"id": id_, "nombre": f"Casa {id_}", "harness": "prueba", "proveedor_llm": "ninguno", "modelo_llm": "modelo-x"}), encoding="utf-8")
    c.instalar("L1", casa, org)
    return casa, casa / "research" / "consenso" / "L1" / "DEMO"


def _guardar(d, e):
    (d / "entrega.yaml").write_text(yaml.safe_dump(e, allow_unicode=True, sort_keys=False), encoding="utf-8")


@pytest.fixture
def lista(tmp_path):
    """Una entrega completa hecha sin el motor: por segmentos y suma de partes, sin costo de capital."""
    org = _ronda(tmp_path / "org", "corporativo")
    casa, d = _casa(tmp_path, org)
    e = yaml.safe_load((d / "entrega.yaml").read_text(encoding="utf-8"))
    acc, n = EJEMPLO["corporativo"]["market"]["shares_outstanding"], len(e["estimados"]["years"])
    e["enfoque"] = {"tipo": "bottom_up", "descripcion": PORQUE}
    e["estimados"] |= {"revenue": [1000.0 + 50 * i for i in range(n)], "ebitda": [200.0] * n, "net_income": [90.0] * n, "eps": [90.0 / acc] * n, "dps": [0] * n}
    e["valuacion"] = {"metodos": [{"metodo": "suma_de_partes", "valor": 60, "peso": 0.75, "explicacion": PORQUE},
                                  {"metodo": "otro", "nombre": "Valor de reposición", "valor": 40, "peso": 0.25, "explicacion": PORQUE}], "dividendo_12m": 1}
    _guardar(d, e)
    (d / "modelo").mkdir()
    (d / "modelo" / "segmentos.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (d / "notas.md").write_text("# Notas\nTesis ficticia.\n", encoding="utf-8")
    return org, casa, d, e


def test_entrega_sin_el_motor(lista):
    org, casa, d, e = lista
    v = c.verificar("L1", casa, org)["DEMO"]
    assert v["estado"] == "ok", v["problemas"]
    r, precio = v["resumen"], EJEMPLO["corporativo"]["market"]["price"]
    assert r["target_price"] == 55 and r["expected_total_return"] == pytest.approx(56 / precio - 1)
    assert r["weights"] == {"suma_de_partes": 0.75, "otro_valor_de_reposicion": 0.25} and r["cost_of_equity"] is None
    env, _, _ = c.enviar("L1", casa, org)
    assert env["emisoras"][0]["terminal_growth"] is None
    assert c.revisar(casa, "L1", org)["aceptadas"] == ["DEMO"]
    e["estimados"]["revenue"][0] += 1                   # cambió después de enviar
    _guardar(d, e)
    assert "corre enviar otra vez" in c.revisar(casa, "L1", org)["rechazadas"]["DEMO"][0]


@pytest.mark.parametrize("cambio, dice", [
    (lambda e: e["enfoque"].update(tipo="magia"), "enfoque.tipo"),
    (lambda e: e["enfoque"].update(tipo=[1]), "enfoque.tipo"),
    (lambda e: e.update(ticker="OTRA"), "ticker"),
    (lambda e: e["estimados"]["years"].pop(), "years"),
    (lambda e: e["estimados"]["ebitda"].__setitem__(1, None), "estimados.ebitda"),
    (lambda e: e["estimados"]["ebitda"].__setitem__(1, 5000), "mayor que los ingresos"),
    (lambda e: e["estimados"].update(eps=[9000.0] * len(e["estimados"]["years"])), "no corresponde"),
    (lambda e: e["estimados"].update(revenue=[float("nan")] * len(e["estimados"]["years"])), "estimados.revenue"),
    (lambda e: e["estimados"].update(revenue=[10 ** 400] * len(e["estimados"]["years"])), "estimados.revenue"),
    (lambda e: e["estimados"].update(ventas=[1]), "no son de este formato"),
    (lambda e: e["valuacion"]["metodos"][0].update(peso=0.5), "suman"),
    (lambda e: e["valuacion"]["metodos"][0].update(metodo=["dcf"]), "metodo debe ser"),
    (lambda e: e["valuacion"]["metodos"][0].update(metodo="dcf"), "ke o wacc"),
    (lambda e: e["valuacion"]["metodos"][1].update(nombre=None), "nombre"),
    (lambda e: e["valuacion"]["metodos"][1].update(nombre="<b>x</b>"), "nombre"),
    (lambda e: e["valuacion"]["metodos"][0].update(explicacion=""), "explicacion"),
    (lambda e: e["valuacion"].update(dividendo_12m=None), "dividendo_12m"),
    (lambda e: e["valuacion"].update(asociadas=9e12), "asociadas"),
    (lambda e: e["valuacion"].update(minoritario=-1), "minoritario"),
    (lambda e: e["enfoque"].update({"luego margen": None}), "comillas"),
    (lambda e: e["valuacion"]["metodos"][0].update({"y otra cosa": None}), "comillas"),
    (lambda e: e["valuacion"].update(costo_capital={"ke": 12}), "decimales"),
    (lambda e: e.update(valuacion=[1]), "valuacion"),
])
def test_lo_que_no_cuadra_se_dice(lista, cambio, dice):
    org, casa, d, e = lista
    e = copy.deepcopy(e)
    cambio(e)
    _guardar(d, e)
    v = c.verificar("L1", casa, org)["DEMO"]
    assert v["estado"] == "con_problemas" and any(dice in p for p in v["problemas"]), v["problemas"]


def test_modelo_y_archivos(lista, tmp_path):
    org, casa, d, _ = lista
    def dice(x):
        return any(x in p for p in c.verificar("L1", casa, org)["DEMO"]["problemas"])
    (d / "modelo" / "enlace").symlink_to(tmp_path)
    assert dice("enlaces")
    (d / "modelo" / "enlace").unlink()
    (d / "modelo" / "grande.bin").write_bytes(b"0" * (libre.MAX_MODELO + 1))
    assert dice("MB")
    (d / "modelo" / "grande.bin").unlink()
    (d / "modelo" / "segmentos.csv").unlink()
    assert dice("vacía")
    (d / "notas.md").unlink()
    assert dice("notas.md")
    for malo in (b"\xff\xfe", b"[1, 2", b"- a\n", b"x: " + b"[" * 5000):
        (d / "entrega.yaml").write_bytes(malo)
        assert dice("entrega.yaml")
    (d / "entrega.yaml").unlink()
    assert c.verificar("L1", casa, org)["DEMO"]["estado"] == "sin_modelo"


def test_archivos_hostiles(lista, tmp_path):
    """Lo que manda un tercero no agota memoria, no lanza excepciones y no lee fuera de la casa."""
    org, casa, d, e = lista
    alias = "a0: &a0 [x]\n" + "".join(f"a{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 10)}]\n" for n in range(1, 13))
    mezcla = "a0: &a0 {x: 1}\n" + "".join(f"a{n}: &a{n} {{<<: [{', '.join([f'*a{n - 1}'] * 10)}]}}\n" for n in range(1, 13))
    for malo in (alias, mezcla, "a: !!python/object:os.system x", "=: =", "a: &a [*a]", "? [a]\n: 1", "a: !!int ''", "a: !!timestamp x", "a: !!float ''", 'a: "x\\uD800"',
                 "a: " + "[" * 400 + "]" * 400, "a: [" + "[],[]," * 30_000 + "1]"):
        (d / "entrega.yaml").write_text(malo, encoding="utf-8")
        assert c.verificar("L1", casa, org)["DEMO"]["estado"] == "con_problemas"
    e2 = copy.deepcopy(e)
    e2["estimados"]["revenue"][0] = [["x" * 1000] * 50] * 50
    _guardar(d, e2)
    assert "no es un número válido (list)" in c.verificar("L1", casa, org)["DEMO"]["problemas"][0]
    comparte = [0.0] * len(e["estimados"]["years"])
    e["estimados"]["dps"] = e["estimados"]["capex"] = comparte               # el propio PyYAML escribe esto con un alias
    _guardar(d, e)
    assert "&id001" in (d / "entrega.yaml").read_text(encoding="utf-8") and c.verificar("L1", casa, org)["DEMO"]["estado"] == "ok"
    for malo in ("[1]", "id: [a]\n" + alias):
        (casa / "research" / "equipo.yaml").write_text(malo, encoding="utf-8")
        assert c.verificar("L1", casa, org)["DEMO"]["estado"] == "ok"
    (d / "modelo" / ".gitignore").write_text("*\n", encoding="utf-8")
    assert "ocultos" in c.verificar("L1", casa, org)["DEMO"]["problemas"][0]
    (d / "modelo" / ".gitignore").unlink()
    (d / "modelo" / "Claude.md").write_text("x", encoding="utf-8")
    assert "instrucciones" in c.verificar("L1", casa, org)["DEMO"]["problemas"][0]
    (d / "modelo" / "Claude.md").unlink()
    for i in range(6):                                                      # las carpetas no gastan el límite de archivos
        (d / "modelo" / f"hoja{i}").mkdir()
        for j in range(9):
            (d / "modelo" / f"hoja{i}" / f"{j}.csv").write_text("1", encoding="utf-8")
    assert c.verificar("L1", casa, org)["DEMO"]["estado"] == "ok"
    d.rename(tmp_path / "fuera")
    d.symlink_to(tmp_path / "fuera")
    assert "enlaces" in c.verificar("L1", casa, org)["DEMO"]["problemas"][0]


@pytest.mark.parametrize("cambio", [
    lambda e: e.update(target_price=float("nan")), lambda e: e.update(cost_of_equity=0.5), lambda e: e.update(expected_total_return=9.0),
    lambda e: e["estimates"].append(dict(e["estimates"][0])), lambda e: e["estimates"][0].update(value=1.0)])
def test_un_envio_retocado_no_pasa(lista, cambio):
    import json
    org, casa, _, _ = lista
    env, ruta, _ = c.enviar("L1", casa, org)
    cambio(env["emisoras"][0])
    ruta.write_text(json.dumps(env), encoding="utf-8")
    assert c.revisar(casa, "L1", org)["aceptadas"] == []


@pytest.mark.parametrize("cambio, dice", [
    (lambda e: e["valuacion"].update(dividendo_12m=50), "dividendo_12m"),
    (lambda e: e["valuacion"].update(costo_capital={"wacc": 0.08, "crecimiento_terminal": 0.1}), "WACC"),
    (lambda e: e["estimados"].update(ebit=[300.0] * len(e["estimados"]["years"])), "utilidad de operación"),
    (lambda e: e["estimados"].update(eps=[x * 2 for x in e["estimados"]["eps"]]), "difiere más de 25%"),
])
def test_cifras_raras_avisan_sin_rechazar(lista, cambio, dice):
    org, casa, d, e = lista
    cambio(e)
    _guardar(d, e)
    v = c.verificar("L1", casa, org)["DEMO"]
    assert v["estado"] == "ok" and any(dice in x for x in v["resumen"]["warnings"]), (v["problemas"], v["resumen"]["warnings"])


@pytest.mark.parametrize("tipo", EJEMPLO)
def test_el_motor_estandar_sigue_sirviendo(tmp_path, tipo):
    """`convertir` da el mismo precio objetivo, recomendación y múltiplos que el motor."""
    org = _ronda(tmp_path / "org", tipo)
    casa, d = _casa(tmp_path, org)
    assert "supuestos en null" in c.convertir("L1", "DEMO", casa, org)
    ruta = d / "modelo" / "modelo.yaml"
    m = core.load_yaml(ruta)
    assert m["historical"] == EJEMPLO[tipo]["historical"]
    with pytest.raises(c.ErrorConsenso):
        c.convertir("L1", "DEMO", casa, org)                     # sin llenar no corre
    m["assumptions"], m["valuation"], m["meta"]["projection_years"] = EJEMPLO[tipo]["assumptions"], EJEMPLO[tipo]["valuation"], EJEMPLO[tipo]["meta"]["projection_years"]
    m["market"] |= {k: EJEMPLO[tipo]["market"][k] for k in JUICIO if k in EJEMPLO[tipo]["market"]}
    for k in JUICIO:
        if k in m["market"] and m["market"][k] is None:
            m["market"][k] = 0
    ruta.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")
    c.convertir("L1", "DEMO", casa, org)
    e = yaml.safe_load((d / "entrega.yaml").read_text(encoding="utf-8"))
    e["enfoque"] = {"tipo": "top_down", "descripcion": PORQUE}
    for x in e["valuacion"]["metodos"]:
        x["explicacion"] = PORQUE
    _guardar(d, e)
    c.convertir("L1", "DEMO", casa, org)                         # volver a convertir no borra lo escrito
    (d / "notas.md").write_text("# Notas\n", encoding="utf-8")
    v = c.verificar("L1", casa, org)["DEMO"]
    assert v["estado"] == "ok", v["problemas"]
    with c.entorno_de(casa):
        s = run_model(m).summary
    assert v["resumen"]["target_price"] == pytest.approx(s["target_price"], abs=0.011) and v["resumen"]["rating"] == s["rating"]
    for k in ("ltv_last", "pe_ntm", "ev_ebitda_ntm", "pbv_current", "roe_next", "p_ffo_ntm", "affo_yield_ntm", "expected_total_return"):
        if s.get(k) is not None:
            assert v["resumen"][k] == pytest.approx(s[k], rel=2e-3), k
    m["historical"]["years"][0] -= 1
    ruta.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with pytest.raises(c.ErrorConsenso, match="ficha"):
        c.convertir("L1", "DEMO", casa, org)


def test_siguiente_pide_reenviar_si_cambio_algo_que_no_mueve_el_po(lista, monkeypatch):
    import shutil

    from tools.consenso import casa as alta
    org, casa, d, e = lista
    shutil.copytree(org / "rondas", casa / "rondas")
    c.enviar("L1", casa, casa)
    monkeypatch.setattr(alta, "_por_subir", lambda *a: None)
    aviso = {"titulo": "x", "ronda": "L1", "vigente_hasta": None, "huella": None}
    assert "ya está en GitHub" in alta._siguiente_en(casa, aviso)[1]
    e["estimados"]["revenue"][1] += 1
    _guardar(d, e)
    hay, que, como = alta._siguiente_en(casa, aviso)
    assert hay and "Arma el envío" in que and "enviar L1" in como[0]


def test_huella_plantilla_y_modo(tmp_path):
    org = _ronda(tmp_path / "org", "fibra")
    f, huella = org / "rondas" / "L1" / "ronda.yaml", c.huella_ronda(c.cargar_ronda("L1", org))
    t = f.read_text(encoding="utf-8")
    f.write_text(t.replace("modelo: libre\n", ""), encoding="utf-8")
    assert c.huella_ronda(c.cargar_ronda("L1", org)) != huella          # el modo es parte de la ronda
    f.write_text(t.replace("modelo: libre", "modelo: raro"), encoding="utf-8")
    with pytest.raises(c.ErrorConsenso):
        c.cargar_ronda("L1", org)
    f.write_text(t, encoding="utf-8")
    casa, d = _casa(tmp_path, org)
    assert (d / "insumos" / "ficha.yaml").exists() and "ya hay una entrega" in c.instalar("L1", casa, org)[0]
    assert yaml.safe_load((d / "entrega.yaml").read_text(encoding="utf-8"))["ticker"] == "DEMO"
    assert c.verificar("L1", casa, org)["DEMO"]["estado"] == "con_problemas"
    import shutil
    shutil.copytree(org / "rondas", casa / "rondas")
    assert list(canal._sin_empezar(casa, "L1")) == ["DEMO"]
    (d / "entrega.yaml").write_text("entrega: 1\n", encoding="utf-8")
    assert not canal._sin_empezar(casa, "L1")
