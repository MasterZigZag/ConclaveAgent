"""Pruebas del editor con una emisora FICTICIA."""
from __future__ import annotations

import copy
import re
import shutil
import subprocess

import pytest

from tools.editor import EditorError, publicar
from tools.modelo import run_model
from tools.modelo.salidas import write_outputs
from tools.tests.test_modelo import CORP


def _reporte(tmp_path, **cambios):
    res = run_model(copy.deepcopy(CORP))
    write_outputs(res, tmp_path / "DEMO" / "output")
    s = res.summary
    meta = {"ticker": "DEMO", "tipo": "inicio_cobertura", "fecha": "2026-11-26", "analista": "test",
            "recomendacion": s["rating"], "precio": s["price"], "precio_objetivo": s["target_price"],
            "estado": "aprobado", "revisado_por": "head-of-research"}
    meta.update(cambios.pop("meta", {}))
    cuerpo = cambios.pop("cuerpo", "# Demo: tesis de prueba\n\n## Valuación\n\n{{grafica:valuacion}}\n\n## Riesgos\n- Uno.\n\n{{AVISO_LEGAL}}\n")
    fm = "\n".join(f"{k}: {v}" for k, v in meta.items())
    p = tmp_path / "DEMO" / "reportes" / "2026-11-26_inicio.md"
    p.parent.mkdir(parents=True)
    p.write_text(f"---\n{fm}\n---\n\n{cuerpo}", encoding="utf-8")
    return p


def test_html_con_marca_graficas_y_aviso(tmp_path):
    r = publicar(_reporte(tmp_path), pdf=False)
    html = r["html"].read_text(encoding="utf-8")
    import yaml
    from tools.editor.render import MARCA_PATH
    assert yaml.safe_load(MARCA_PATH.read_text(encoding="utf-8"))["casa"]["nombre"] in html   # nombre de la casa (marca.yaml)
    assert "Precio objetivo a 12 meses por método" in html      # gráfica de valuación
    assert "Ingresos (MXN millones)" in html                   # insertada automáticamente
    assert "Aviso legal" in html and "{{" not in html


def test_bloquea_recomendacion_distinta_al_modelo(tmp_path):
    with pytest.raises(EditorError, match="recomendación"):
        publicar(_reporte(tmp_path, meta={"recomendacion": "VENTA_X"}), pdf=False)


def test_bloquea_po_distinto_al_modelo(tmp_path):
    with pytest.raises(EditorError, match="precio objetivo"):
        publicar(_reporte(tmp_path, meta={"precio_objetivo": 1.0}), pdf=False)


def test_bloquea_no_aprobado_salvo_borrador(tmp_path):
    p = _reporte(tmp_path, meta={"estado": "en_revision", "revisado_por": None})
    with pytest.raises(EditorError, match="aprobado"):
        publicar(p, pdf=False)
    r = publicar(p, borrador=True, pdf=False)
    assert "BORRADOR" in r["html"].read_text(encoding="utf-8")


def test_bloquea_datos_pendientes(tmp_path):
    p = _reporte(tmp_path, cuerpo="# T\n\nVentas [DATO PENDIENTE: 3T26].\n")
    with pytest.raises(EditorError, match="DATO PENDIENTE"):
        publicar(p, pdf=False)
    assert publicar(p, permitir_pendientes=True, pdf=False)["avisos"]


def _sin_playwright() -> bool:
    if shutil.which("node") is None:
        return True
    try:
        return subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, timeout=30).returncode != 0
    except Exception:
        return True


@pytest.mark.skipif(_sin_playwright(), reason="requiere Node + Playwright (solo para generar PDF)")
def test_pdf(tmp_path):
    r = publicar(_reporte(tmp_path))
    assert r["pdf"].read_bytes()[:4] == b"%PDF"


def test_recuadro_en_usd_con_referencia_en_pesos(tmp_path):
    p = _reporte(tmp_path, meta={"precio_usd": 50.0, "precio_objetivo_usd": 40.0})
    html = publicar(p, pdf=False)["html"].read_text(encoding="utf-8")
    assert "USD 50.00" in html and "USD 40.00" in html          # precio y PO en dólares
    assert "PO en MXN (referencia)" in html                     # el PO del modelo queda como referencia
    assert "Rendimiento total esperado (USD)" in html and "−20.0%" in html
    sin_usd = publicar(_reporte(tmp_path / "b"), pdf=False)["html"].read_text(encoding="utf-8")
    assert "USD" not in sin_usd.split('<aside class="datos">')[1].split("</aside>")[0]


def test_eje_de_anios_sin_etiquetas_encimadas():
    from tools.editor import graficas
    col = {"serie_real": "#1757ac", "serie_estimada": "#84b9f3"}
    largo = [f"{a}A" for a in range(2020, 2026)] + [f"{a}E" for a in range(2026, 2041)]   # 21 años, 6 reportados
    rot = graficas._rotulos_eje(len(largo), 6)
    assert {0, 5, 20} <= rot                                    # primero, último reportado y último
    assert all(b - a >= 2 for a, b in zip(sorted(rot), sorted(rot)[1:]))   # nunca dos años contiguos
    svg = graficas.barras_estimados("Ingresos", largo, list(range(1, 22)), 6, col)
    assert ">2020A<" in svg and ">2025A<" in svg and ">2040E<" in svg and ">2021A<" not in svg
    lin = graficas.linea_ratio("Margen", largo, [0.05] * 21, 6, "#257de0")
    assert ">2025A<" in lin and ">2040E<" in lin and ">2021A<" not in lin
    corto = [f"{a}A" for a in range(2021, 2026)] + [f"{a}E" for a in range(2026, 2033)]  # 12 años: todos
    svg = graficas.barras_estimados("Ingresos", corto, list(range(1, 13)), 5, col)
    assert all(f">{y}<" in svg for y in corto)


def test_etiquetas_de_metodos_desde_el_encabezado(tmp_path):
    # un método usado como vehículo (p. ej. `pe` para un escenario ponderado) se rotula como el reporte indica
    p = _reporte(tmp_path, meta={"etiquetas_metodos": "{pe: 'Escenario de prueba'}"})
    html = publicar(p, pdf=False)["html"].read_text(encoding="utf-8")
    assert "Escenario de prueba (10%)" in html and "P/U objetivo" not in html
    sin = publicar(_reporte(tmp_path / "b"), pdf=False)["html"].read_text(encoding="utf-8")
    assert "P/U objetivo (10%)" in sin


def test_valor_negativo_en_valuacion_se_rotula_dentro_del_lienzo():
    from tools.editor import graficas
    # un DCF con capital negativo no dibuja barra y su cifra queda junto al eje (antes se rotulaba fuera del SVG)
    svg = graficas.valuacion_metodos({"dcf": -15.64, "ev_ebitda": 11.84}, {"ev_ebitda": 1.0}, 15.17, 11.84, "MXN",
                                     "#257de0")
    assert "−15.64 (negativo, fuera de escala)" in svg      # signo menos tipográfico (U+2212)
    xs = [float(x) for x in re.findall(r'<text x="(-?[\d.]+)"', svg)]
    assert min(xs) >= 0


def _marcas_eje_y(svg):
    """Valores de las marcas del eje Y (rótulos con text-anchor=end en x = L - 6)."""
    return re.findall(r'text-anchor="end" style="font-variant-numeric:tabular-nums">([^<]+)<', svg)


def test_marcas_bonitas_y_uniformes():
    from tools.editor import graficas
    for lo, hi in ((0.0589, 0.0795), (-0.097, 0.401), (-0.47, 0.61), (0, 3.2), (12792, 22193), (0.05, 0.05)):
        paso, marcas = graficas._marcas(lo, hi)
        mant = paso / 10 ** __import__("math").floor(__import__("math").log10(paso))
        assert round(mant, 9) in (1, 2, 2.5, 5)                          # paso 1-2-2.5-5 x 10^k
        assert marcas[0] <= lo and marcas[-1] >= hi
        difs = [round(b - a, 9) for a, b in zip(marcas, marcas[1:])]
        assert len(set(difs)) == 1                                       # espaciado uniforme
    # serie ficticia de margen entre 6.0% y 7.9%: marcas de medio punto, sin decimales raros
    anios = [f"{a}A" for a in range(2021, 2026)] + [f"{a}E" for a in range(2026, 2036)]
    margen = [0.0791, 0.0764, 0.0738, 0.0712, 0.0674, 0.0648, 0.0602, 0.0612, 0.0622, 0.0628] + [0.0632] * 5
    svg = graficas.linea_ratio("Margen EBITDA", anios, margen, 5, "#257de0")
    assert _marcas_eje_y(svg) == ["5.5%", "6.0%", "6.5%", "7.0%", "7.5%", "8.0%"]


def test_signo_menos_y_cifra_negativa_debajo_de_la_barra():
    from tools.editor import graficas
    col = {"serie_real": "#1757ac", "serie_estimada": "#84b9f3"}
    anios = ["2021A", "2022A", "2023A", "2024A", "2025A", "2026E", "2027E"]
    svg = graficas.barras_estimados("AFFO por CBFI (MXN)", anios, [-0.47, 0.11, 0.22, 0.44, 0.33, 0.14, 0.33], 5, col, "ps")
    marcas = _marcas_eje_y(svg)
    assert "0" in marcas and all("-" not in m for m in marcas) and any(m.startswith("−") for m in marcas)
    assert ">−0.47<" in svg and ">-0.47<" not in svg
    # la cifra negativa queda debajo del extremo de su barra y dentro del área de la gráfica (no toca el eje de años)
    y_cifra = float(re.search(r'<text x="[\d.]+" y="([\d.]+)"[^>]*>−0.47<', svg).group(1))
    fondo = max(float(y) for y in re.findall(r'<line x1="[\d.]+" x2="[\d.]+" y1="([\d.]+)"', svg))
    path = re.search(r'<path d="M[\d.]+,([\d.]+) V([\d.]+)', svg)
    assert float(path.group(2)) > float(path.group(1))                 # la barra baja desde la línea base
    assert y_cifra > float(path.group(2)) + 8 and y_cifra <= fondo     # debajo de la barra, arriba del eje de años
    assert "font-feature-settings:'calt' 0" in svg                     # «x» de los múltiplos sin sustitución de Inter


def test_leyenda_sin_reportado_si_no_hay_anios_reportados():
    from tools.editor import graficas
    col = {"serie_real": "#1757ac", "serie_estimada": "#84b9f3"}
    anios = [f"{a}A" for a in range(2021, 2026)] + [f"{a}E" for a in range(2026, 2031)]
    affo = [None] * 5 + [1.05, 1.19, 1.43, 1.67, 1.87]
    svg = graficas.barras_estimados("AFFO por CBFI (MXN)", anios, affo, 5, col, "ps")
    assert ">Estimado<" in svg and ">Reportado<" not in svg
    assert ">1.05<" in svg and ">1.87<" in svg and svg.count('fill="#191919" text-anchor="middle"') == 2
    con = graficas.barras_estimados("AFFO por CBFI (MXN)", anios, [0.9] * 5 + affo[5:], 5, col, "ps")
    assert ">Reportado<" in con and ">Estimado<" in con


def test_multiplo_con_x_en_etiquetas():
    from tools.editor import graficas
    svg = graficas.valuacion_metodos({"ev_ebitda": 7.53}, {"ev_ebitda": 1.0}, 6.73, 7.53, "MXN", "#257de0",
                                     etiquetas={"ev_ebitda": "VE/EBITDA NTM 8.0×"})
    assert "8.0x (100%)" in svg and "×" not in svg


def test_margen_ebitda_ajustado_desde_el_encabezado(tmp_path):
    html = publicar(_reporte(tmp_path, meta={"ebitda_ajustado": "true"}), pdf=False)["html"].read_text(encoding="utf-8")
    assert "Margen EBITDA ajustado" in html
    sin = publicar(_reporte(tmp_path / "b"), pdf=False)["html"].read_text(encoding="utf-8")
    assert "Margen EBITDA" in sin and "Margen EBITDA ajustado" not in sin
