from tools.beta import aplicar_excepcion, excepciones_de_la_casa, prueba_vs_uno


def test_beta_no_significativa_va_a_uno():
    r = prueba_vs_uno(0.80, 0.135, 0.079)
    assert not r["significativa_vs_1"] and r["beta_regla"] == 1.0
    assert abs(r["error_estandar_casa"] - (4 / 9 * 0.135 ** 2 + 5 / 9 * 0.079 ** 2) ** 0.5) < 1e-12


def test_beta_significativa_se_queda():
    r = prueba_vs_uno(0.53, 0.12, 0.09)
    assert r["significativa_vs_1"] and r["beta_regla"] == 0.53
    assert r["t_vs_1"] < -1.96


def test_sin_cinco_anos_usa_error_de_dos():
    r = prueba_vs_uno(1.53, 0.20, None)
    assert r["error_estandar_casa"] == 0.20 and r["significativa_vs_1"]


def test_excepcion_del_usuario():
    # excepción ficticia: la prueba no depende de las excepciones vigentes en research/config.yaml
    exc = {"DEMO.MX": {"beta": 1.0, "fecha": "2026-01-01", "motivo": "decisión del usuario (ejemplo)"}}
    r = aplicar_excepcion(prueba_vs_uno(-0.11, 0.03, 0.03), "DEMO.MX", exc)
    assert r["beta_regla"] == 1.0 and r["beta_regla_sin_excepcion"] == -0.11 and "motivo" in r["beta_excepcion"]
    r = aplicar_excepcion(prueba_vs_uno(0.53, 0.12, 0.09), "OTRA.MX", exc)
    assert r["beta_regla"] == 0.53 and "beta_excepcion" not in r


def test_excepciones_de_la_casa_se_leen_de_config():
    exc = excepciones_de_la_casa()
    assert isinstance(exc, dict) and all("beta" in v for v in exc.values())
