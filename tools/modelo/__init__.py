"""Motor estándar de modelos financieros para la cobertura de la casa.

Uso: ver `python -m tools.modelo --help` y docs/metodologia_valuacion.md.
"""
from __future__ import annotations

from .core import ModelError, Result

MODEL_TYPES = ("corporativo", "banco", "fibra")


def run_model(data: dict) -> Result:
    tipo = (data.get("meta") or {}).get("model_type")
    if tipo == "corporativo":
        from .corporativo import run
    elif tipo == "banco":
        from .banco import run
    elif tipo == "fibra":
        from .fibra import run
    else:
        raise ModelError(f"meta.model_type debe ser uno de {MODEL_TYPES} (recibido: {tipo!r})")
    tk = data["meta"].get("ticker")
    if tk is not None and not isinstance(tk, str):
        raise ModelError(f"meta.ticker debe ser texto (recibido: {tk!r}): ponlo entre comillas, p. ej. \"ON\" o \"1234\"")
    res = run(data)
    if tipo == "fibra" and res.summary.get("country"):   # CBFI es un título mexicano
        for filas in res.sheets.values():
            for x in filas:
                for a in ("label", "title"):
                    if isinstance(getattr(x, a, None), str):
                        setattr(x, a, getattr(x, a).replace("CBFIs", "títulos").replace("CBFI", "título"))
    return res


__all__ = ["run_model", "ModelError", "Result", "MODEL_TYPES"]
