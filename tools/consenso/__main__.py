"""CLI de las rondas de consenso a ciegas (docs/consenso_a_ciegas.md).

Participante:
    python -m tools.consenso rondas
    python -m tools.consenso bajar <ronda> [--emisoras AMX,WALMEX] [--aparte]
    python -m tools.consenso verificar <ronda> [--emisoras ...]
    python -m tools.consenso enviar <ronda> [--emisoras ...]
Comprobación (la misma que aplica el organizador para aceptar un envío):
    python -m tools.consenso huella <ronda>
    python -m tools.consenso revisar <ronda> <carpeta_de_la_casa>

La consolidación del consenso y su página no viven aquí: son del organizador.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import (ErrorConsenso, REPO_ROOT, cargar_ronda, enviar, huella_paquete,
               huella_ronda, instalar, revisar, rondas, verificar)


def _lista(v: str | None) -> list[str] | None:
    return [x.strip().upper() for x in v.split(",") if x.strip()] if v else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.consenso", description="Rondas de consenso a ciegas")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rondas", help="Rondas disponibles en este repositorio")
    for nombre, ayuda in (("bajar", "Instala modelos base e insumos de la ronda (no sobrescribe)"),
                          ("verificar", "Comprueba que tus modelos conservan los datos comunes y corren"),
                          ("enviar", "Arma tu envío de la ronda con las emisoras listas")):
        p = sub.add_parser(nombre, help=ayuda)
        p.add_argument("ronda")
        p.add_argument("--emisoras", help="lista separada por comas; por defecto, todas las de la ronda")
        if nombre == "bajar":
            p.add_argument("--aparte", action="store_true",
                           help="deja los modelos en research/consenso/<ronda>/ sin tocar tu cobertura propia")
    p = sub.add_parser("huella", help="Huella de la ronda y de cada paquete")
    p.add_argument("ronda")
    p = sub.add_parser("revisar", help="Valida el envío de una casa y reproduce su PO, como lo hará el organizador")
    p.add_argument("ronda"), p.add_argument("casa", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "rondas":
            for r in rondas():
                print(f"{r['id']}: {r.get('nombre', '')} | estado {r.get('estado')} | corte {r['fecha_corte']} | "
                      f"cierre {r.get('cierre') or 'por definir'} | {', '.join(e['ticker'] for e in r['emisoras'])}")
        elif a.cmd == "bajar":
            for linea in instalar(a.ronda, emisoras=_lista(a.emisoras), aparte=a.aparte):
                print(linea)
            print(f"Siguiente paso: lee rondas/{a.ronda}/LEEME.md y docs/consenso_a_ciegas.md, completa cada modelo y corre `verificar`.")
        elif a.cmd == "verificar":
            ver = verificar(a.ronda, emisoras=_lista(a.emisoras))
            for t, v in ver.items():
                s = v["resumen"]
                extra = f" | {s['rating']} | PO {s['target_price']:,.2f} | rend. total {s['expected_total_return']:.1%}" if s else ""
                print(f"{t}: {v['estado']}{extra}")
                for pr in v["problemas"]:
                    print(f"  - {pr}")
            return 1 if any(v["estado"] == "con_problemas" for v in ver.values()) else 0
        elif a.cmd == "enviar":
            env, ruta, ver = enviar(a.ronda, emisoras=_lista(a.emisoras))
            print(f"Envío {env['id']}: {len(env['emisoras'])} emisoras ({', '.join(e['ticker'] for e in env['emisoras'])})")
            faltan = [t for t, v in ver.items() if v["estado"] == "sin_modelo"]
            if faltan:
                print(f"  Sin modelo (no entran): {', '.join(faltan)}")
            if not env["equipo"].get("modelo_llm"):
                print("  AVISO: declara tu modelo de IA en research/equipo.yaml (modelo_llm) y vuelve a enviar")
            print(f"  -> {ruta.relative_to(REPO_ROOT)}")
            print("  Para entregarlo: haz commit (modelos, notas y este envío) y push antes del cierre; el commit que contiene el envío es tu sello de tiempo.")
        elif a.cmd == "huella":
            r = cargar_ronda(a.ronda)
            print(f"Ronda {r['id']}: {huella_ronda(r)}")
            for em in r["emisoras"]:
                d = r["dir"] / em["ticker"]
                print(f"  {em['ticker']}: {huella_paquete(d) if d.exists() else 'sin paquete'}")
        elif a.cmd == "revisar":
            r = revisar(a.casa.resolve(), a.ronda)
            print(f"Casa {(r['equipo'] or {}).get('id')}: envío {r['envio']}")
            print(f"  Aceptadas: {', '.join(r['aceptadas']) or '-'}")
            for t, ms in r["rechazadas"].items():
                for m in ms:
                    print(f"  RECHAZADA {t}: {m}")
            for av in r["avisos"]:
                print(f"  aviso: {av}")
            return 1 if r["rechazadas"] or not r["envio"] else 0
    except ErrorConsenso as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
