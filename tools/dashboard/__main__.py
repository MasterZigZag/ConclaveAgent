"""CLI del dashboard web.

    python -m tools.dashboard validar research/cobertura/<sector>/<TICKER>/financieros.yaml
    python -m tools.dashboard validar-todo
    python -m tools.dashboard construir              # YAML -> base SQLite -> página web (la página lee de la base)
    python -m tools.dashboard construir-db           # solo la base SQLite (research/base/arquimedes.db)
    python -m tools.dashboard foto --motivo "..."     # foto fechada del estado vigente (historial)
    python -m tools.dashboard revision TICKER --periodo 4T26 --fecha-reporte AAAA-MM-DD --precio P
    python -m tools.dashboard calendario              # alertas del calendario de resultados
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import COVERAGE, REPO_ROOT, construir, validar


def _validar(path: Path) -> int:
    try:
        errores, alertas = validar(path)
    except Exception as e:  # noqa: BLE001 - reportar cualquier error de captura
        print(f"NO VÁLIDO {path}: {e}")
        return 1
    rel = path.relative_to(REPO_ROOT) if path.is_relative_to(REPO_ROOT) else path
    print(f"{'VÁLIDO' if not errores else 'NO VÁLIDO'}: {rel} ({len(errores)} errores, {len(alertas)} alertas)")
    for e in errores:
        print(f"  ERROR: {e}")
    for a in alertas:
        print(f"  ALERTA: {a}")
    return 1 if errores else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.dashboard")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validar")
    v.add_argument("ruta", type=Path)
    sub.add_parser("validar-todo")
    sub.add_parser("construir")
    sub.add_parser("construir-db")
    f = sub.add_parser("foto")
    f.add_argument("--motivo", required=True)
    f.add_argument("--fecha", help="AAAA-MM-DD (por omisión, hoy)")
    r = sub.add_parser("revision", help="revisión post-resultados (varianza vs estimado congelado y precio)")
    r.add_argument("ticker")
    r.add_argument("--periodo", required=True, help="trimestre reportado, p. ej. 4T26")
    r.add_argument("--fecha-reporte", required=True, help="AAAA-MM-DD en que la emisora publicó resultados")
    r.add_argument("--precio", type=float, required=True, help="precio actual de la acción")
    r.add_argument("--fecha-precio", help="AAAA-MM-DD del precio (por omisión, la del reporte)")
    r.add_argument("--foto", help="AAAA-MM-DD de la foto de estimados (por omisión, la última anterior al reporte)")
    r.add_argument("--ipc-desde", "--indice-desde", type=float, help="índice de su mercado (IPC en México) en la fecha del último cambio de recomendación")
    r.add_argument("--ipc-hoy", "--indice-hoy", type=float, help="índice de su mercado (IPC en México) en la fecha del precio actual")
    sub.add_parser("calendario", help="alertas del calendario de resultados")
    a = ap.parse_args(argv)
    if a.cmd == "revision":
        from .revision import markdown, revision
        print(markdown(revision(a.ticker.upper(), a.periodo, a.fecha_reporte, a.precio, a.fecha_precio, a.foto,
                                a.ipc_desde, a.ipc_hoy)))
        return 0
    if a.cmd == "calendario":
        from .revision import alertas_calendario
        print("\n".join(alertas_calendario()) or "Sin alertas del calendario de resultados.")
        return 0
    if a.cmd == "validar":
        return _validar(a.ruta.resolve())
    if a.cmd == "validar-todo":
        rc = 0
        for p in sorted(COVERAGE.glob("*/*/financieros.yaml")):
            rc |= _validar(p)
        return rc
    from .basedatos import construir_db, foto
    if a.cmd == "foto":
        fecha, n = foto(a.motivo, a.fecha)
        print(f"Foto {fecha}: {n:,} cifras guardadas en el historial (research/base/historial/)")
        return 0
    if a.cmd == "construir":
        out = construir()
        if out.suffix == ".db":
            print(f"Base SQLite -> {out.relative_to(REPO_ROOT)}\n(esta copia no incluye la página web del dashboard)")
            return 0
        print(f"Base SQLite -> research/base/arquimedes.db\nDashboard (leído de la base) -> {out.relative_to(REPO_ROOT)}")
        return 0
    db = construir_db()
    print(f"Base SQLite -> {db.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
