"""Aislamiento de las pruebas respecto de los parámetros de la casa y de su cobertura."""
from pathlib import Path

import pytest

COBERTURA = Path(__file__).resolve().parents[2] / "research" / "cobertura"


def pytest_configure(config):
    config.addinivalue_line("markers", "cobertura: la prueba usa los modelos aprobados de research/cobertura; "
                                       "se omite en un repositorio sin cobertura (plantilla recién clonada)")


def pytest_collection_modifyitems(config, items):
    if any(COBERTURA.glob("*/*/modelo.yaml")):
        return
    omitir = pytest.mark.skip(reason="sin modelos en research/cobertura (repositorio nuevo de la plantilla)")
    for item in items:
        if "cobertura" in item.keywords:
            item.add_marker(omitir)


@pytest.fixture(autouse=True)
def _sin_ke_fijo_de_la_casa(monkeypatch):
    """Las pruebas del motor usan modelos ficticios con el CAPM de Damodaran: se apaga la regla de Ke fijo de
    research/config.yaml (2026-12-16) para que no dependan del parámetro vigente. Las pruebas de la regla la activan
    con `monkeypatch.setattr(core, "ke_mxn_fijo_de_la_casa", lambda: 0.15)`."""
    from tools.modelo import core
    monkeypatch.setattr(core, "ke_mxn_fijo_de_la_casa", lambda: None)
