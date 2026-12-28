"""Formato de cifras compartido por el motor y el editor."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def fmt_pct(v: float | None, signo_menos: str = "-") -> str:
    """Porcentaje con un decimal, redondeo hacia arriba en el medio (14.55% -> 14.6% y no 14.5% por punto flotante).

    Si el valor es un supuesto exacto con dos decimales (p. ej. g = 4.25% o margen = 14.55%), lo muestra con dos
    decimales para que la tabla coincida con el texto del reporte.
    """
    if v is None:
        return "-"
    x = Decimal(repr(float(v))) * 100
    centesimas = x * 100
    exacto = abs(centesimas - centesimas.to_integral_value(ROUND_HALF_UP)) < Decimal("1e-6")
    if exacto and centesimas.to_integral_value(ROUND_HALF_UP) % 10 != 0:
        s = f"{x.quantize(Decimal('0.01'), ROUND_HALF_UP)}%"
    else:
        s = f"{x.quantize(Decimal('0.1'), ROUND_HALF_UP)}%"
    if s.startswith("-") and s.strip("-0.%") == "":
        s = s[1:]  # evita "-0.0%"
    return s.replace("-", signo_menos)
