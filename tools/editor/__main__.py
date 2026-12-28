"""CLI del editor.

    python -m tools.editor publicar <reporte.md> [--borrador] [--permitir-pendientes] [--sin-pdf] [--vista-previa]
    python -m tools.editor validar  <reporte.md> [--borrador] [--permitir-pendientes]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .render import REPO_ROOT, EditorError, leer, publicar, validar


def _rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.editor")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("publicar", "validar"):
        sp = sub.add_parser(name)
        sp.add_argument("reporte", type=Path)
        sp.add_argument("--borrador", action="store_true", help="vista previa con marca de agua (no exige aprobación)")
        sp.add_argument("--permitir-pendientes", action="store_true", help="permite [DATO PENDIENTE] (decisión del Head)")
        if name == "publicar":
            sp.add_argument("--sin-pdf", action="store_true")
            sp.add_argument("--vista-previa", action="store_true", help="genera PNG de la página 1 para revisión visual")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "validar":
            doc = leer(a.reporte)
            validar(doc, a.borrador, a.permitir_pendientes)
            for w in doc.avisos:
                print(f"AVISO: {w}")
            if doc.problemas:
                print("NO PUBLICABLE:\n  - " + "\n  - ".join(doc.problemas))
                return 1
            print("PUBLICABLE")
            return 0
        res = publicar(a.reporte, a.borrador, a.permitir_pendientes, pdf=not a.sin_pdf, vista_previa=a.vista_previa)
    except EditorError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    for w in res["avisos"]:
        print(f"AVISO: {w}")
    for k in ("html", "pdf", "png"):
        if k in res:
            print(f"-> {_rel(res[k])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
