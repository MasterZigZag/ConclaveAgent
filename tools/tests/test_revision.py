"""Revisión post-resultados: varianza contra el estimado congelado, precio desde el último cambio y calendario."""
import datetime as dt
import sqlite3

import pytest

from tools.dashboard import revision as rv
from tools.dashboard.basedatos import construir_db


def _base_con_real(tmp_path, tk="WALMEX", factor=1.05):
    """Base temporal con una foto previa y un 4T26 'real' = estimado x factor en ingresos (resto igual)."""
    db = construir_db(tmp_path / "a.db")
    con = sqlite3.connect(db)
    with con:
        con.execute("INSERT OR REPLACE INTO fotos (fecha_corte, motivo, creada) VALUES ('2027-01-05', 'prueba', 'x')")
        con.execute("""INSERT OR REPLACE INTO fotos_cifras SELECT '2027-01-05', ticker, frecuencia, periodo, metrica,
                       es_estimado, valor FROM cifras WHERE ticker=? AND frecuencia='trimestral'""", (tk,))
        filas = con.execute("""SELECT metrica, valor, anio, trimestre, moneda, unidades FROM cifras
                               WHERE ticker=? AND frecuencia='trimestral' AND periodo='4T26E'""", (tk,)).fetchall()
        for m, v, a, t, mon, un in filas:
            real = v * factor if (m == "ingresos" and v is not None) else v
            con.execute("""INSERT INTO cifras (ticker, frecuencia, periodo, anio, trimestre, es_estimado, metrica, valor,
                           moneda, unidades, origen, fuente) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (tk, "trimestral", "4T26", a, t, 0, m, real, mon, un, "financieros", "prueba"))
    con.close()
    return db


def test_alertas_del_calendario(monkeypatch):
    cal = {"periodos": {"4T26": {"cierre": "2026-12-31", "foto_previa": "2026-12-14", "emisoras": {
        "AAA": {"fecha": "2027-02-03", "tipo_fecha": "confirmada", "estado": "pendiente"},
        "BBB": {"fecha": "2027-01-27", "tipo_fecha": "estimada", "estado": "publicado"},
        "CCC": {"fecha": "2027-01-27", "estado": "revisado"},
        "DDD": {"fecha": None, "estado": "pendiente"}}}}}
    monkeypatch.setattr(rv, "calendario", lambda: cal)
    al = "\n".join(rv.alertas_calendario(dt.date(2027, 2, 1)))
    assert "AAA 2027-02-03" in al and "próximos" in al                  # en la ventana de 7 días
    assert "BBB (reportó 2027-01-27)" in al and "vencidas" in al         # 3 días hábiles > 2
    assert "CCC" not in al                                               # ya revisada
    assert "1 de 4 emisoras sin fecha" in al
    cal["periodos"]["4T26"]["foto_previa"] = None
    assert "falta congelar" in "\n".join(rv.alertas_calendario(dt.date(2027, 2, 1)))
