from tools.modelo.formato import fmt_pct


def test_supuestos_exactos_con_dos_decimales():
    assert fmt_pct(0.0425) == "4.25%"
    assert fmt_pct(0.1455) == "14.55%"


def test_calculados_un_decimal_redondeo_medio_arriba():
    assert fmt_pct(0.1164735843902438) == "11.6%"
    assert fmt_pct(0.15) == "15.0%"
    assert fmt_pct(-0.212, "−") == "−21.2%"


def test_sin_menos_cero():
    assert fmt_pct(-0.00004) == "0.0%"
    assert fmt_pct(None) == "-"
