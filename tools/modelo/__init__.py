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
    return run(data)


__all__ = ["run_model", "ModelError", "Result", "MODEL_TYPES"]
