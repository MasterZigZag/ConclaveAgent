"""CLI de las rondas de consenso a ciegas (docs/consenso_a_ciegas.md).

Empezar y saber qué sigue:
    python -m tools.consenso iniciar --nombre "Mi Casa" --herramienta <h> --proveedor <p> --modelo <m> [--id mi-casa]
    python -m tools.consenso siguiente
Canal con Conclave (repositorio público de avisos y rondas):
    python -m tools.consenso avisos [--leidos]
    python -m tools.consenso traer <ronda>
    python -m tools.consenso estado [<ronda> <TICKER> <pendiente|en_proceso|entregada|no_participa>] [--nota "..."]
Participante:
    python -m tools.consenso rondas
    python -m tools.consenso bajar <ronda> [--emisoras AMX,WALMEX] [--aparte]
    python -m tools.consenso convertir <ronda> <TICKER>     # solo en rondas de modelo libre: usa el motor estándar, si quieres
    python -m tools.consenso verificar <ronda> [--emisoras ...]
    python -m tools.consenso enviar <ronda> [--emisoras ...]
Comprobación (la misma que aplica el organizador para aceptar un envío):
    python -m tools.consenso huella <ronda>
    python -m tools.consenso revisar <ronda> <carpeta_de_la_casa>

La consolidación del consenso y su página no viven aquí: son del organizador.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from . import avisos as canal
from . import casa as alta
from . import (ID_PLANTILLA, ErrorConsenso, REPO_ROOT, _equipo, cargar_ronda, convertir, enviar, huella_paquete,
               huella_ronda, instalar, revisar, rondas, verificar)


def _lista(v: str | None) -> list[str] | None:
    return [x.strip().upper() for x in v.split(",") if x.strip()] if v else None


def _avisos_libre(resumen: dict | None, antes: str = "") -> None:
    """Rondas de modelo libre: cifras que conviene confirmar. No impiden entregar."""
    if resumen and "enfoque" in resumen:
        for x in resumen["warnings"]:
            print(f"  aviso: {antes}{x}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.consenso", description="Rondas de consenso a ciegas")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("iniciar", help="Pone la identidad de una casa nueva (una sola vez)")
    p.add_argument("--nombre", required=True)
    p.add_argument("--herramienta", required=True, help="claude-code, codex, cursor, gemini-cli, ...")
    p.add_argument("--proveedor", required=True, help="proveedor del modelo de IA")
    p.add_argument("--modelo", required=True, help="modelo de IA que de verdad corre tus agentes; con Claude Code, su identificador exacto (claude-...), con el que también correrá en GitHub Actions")
    p.add_argument("--id", help="identificador corto y único; por defecto sale del nombre")
    p.add_argument("--modo", choices=canal.MODOS, default="manual", help="automatico: la casa trabaja sola en cada ronda (la persona debe aceptarlo)")
    p = sub.add_parser("modo", help="Muestra o cambia si la casa trabaja sola en las rondas")
    p.add_argument("nuevo", nargs="?", choices=canal.MODOS)
    sub.add_parser("turno", help="Para la sesión programada: dice si hay trabajo y cuánto toca hoy; no cambia nada")
    sub.add_parser("apartar", help="Antes de un turno: evita que dos sesiones trabajen lo mismo")
    sub.add_parser("siguiente", help="Dice qué le toca hacer ahora a tu casa; no cambia nada")
    sub.add_parser("rondas", help="Rondas disponibles en este repositorio")
    for nombre, ayuda in (("bajar", "Deja lo que hay que llenar y los insumos de la ronda (no sobrescribe)"),
                          ("verificar", "Comprueba que lo que llevas está completo y cuadra con los datos de la ronda"),
                          ("enviar", "Arma tu envío de la ronda con las emisoras listas")):
        p = sub.add_parser(nombre, help=ayuda)
        p.add_argument("ronda")
        p.add_argument("--emisoras", help="lista separada por comas; por defecto, todas las de la ronda")
        if nombre == "bajar":
            p.add_argument("--aparte", action="store_true",
                           help="deja los modelos en research/consenso/<ronda>/ sin tocar tu cobertura propia")
    p = sub.add_parser("convertir", help="Rondas de modelo libre: usa el motor estándar (opcional) y pasa su resultado a entrega.yaml")
    p.add_argument("ronda"), p.add_argument("ticker", type=str.upper)
    p = sub.add_parser("bloqueadas", help="Emisoras que tu agente marcó como bloqueadas en rondas vigentes")
    p.add_argument("--issues", action="store_true", help="abre un issue por emisora en este repositorio (lo usa GitHub Actions)")
    p = sub.add_parser("avisos", help="Avisos de Conclave que tu casa no ha leído")
    p.add_argument("--leidos", action="store_true", help="los marca como leídos en research/consenso/estado.yaml")
    p.add_argument("--issues", action="store_true", help="abre un issue por aviso en este repositorio (lo usa GitHub Actions)")
    p = sub.add_parser("traer", help="Copia una ronda publicada por Conclave y comprueba su huella")
    p.add_argument("ronda")
    p = sub.add_parser("estado", help="Muestra o anota el avance de tu casa, para que Conclave lo vea")
    p.add_argument("ronda", nargs="?"), p.add_argument("ticker", nargs="?"), p.add_argument("situacion", nargs="?", choices=canal.SITUACIONES)
    p.add_argument("--nota", help="duda o comentario para Conclave, sin cifras")
    p = sub.add_parser("huella", help="Huella de la ronda y de cada paquete")
    p.add_argument("ronda")
    p = sub.add_parser("revisar", help="Valida el envío de una casa y reproduce su PO, como lo hará el organizador")
    p.add_argument("ronda"), p.add_argument("casa", type=Path)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "iniciar":
            d = alta.iniciar(a.nombre, a.herramienta, a.proveedor, a.modelo, a.id, modo=a.modo)
            print(f"Listo: {d['nombre']} (id {d['id']}). Haz commit y push, e instala la app de Conclave solo en este repositorio:\n  {alta.APP}")
            print("Después corre: python -m tools.consenso siguiente")
        elif a.cmd == "modo":
            if a.nuevo:
                canal.cambiar_modo(a.nuevo)
            print(f"Modo de trabajo: {canal.modo()}" + (" (haz commit y push a la rama principal)." if a.nuevo else "."))
            if a.nuevo == "automatico":
                print("Falta que tu agente arranque solo, de UNA de estas formas (docs/consenso_a_ciegas.md, sección «Modo automático»):\n"
                      "  - Claude Code: una tarea en la nube de Claude que arranca con los issues de Conclave.\n"
                      "  - Claude Code en GitHub Actions: la persona guarda la llave de su plan (.github/workflows/turno.yml).\n"
                      "  - Otra herramienta: programa una sesión diaria.")
        elif a.cmd == "turno":
            if canal.modo() == "automatico":     # aquí no se sigue con una copia vieja: sin avisos frescos no hay turno
                canal.actualizar()
            print("\n".join(alta.turno()[1]))
        elif a.cmd == "apartar":
            print(alta.apartar()[1])
        elif a.cmd == "siguiente":
            if (_equipo(REPO_ROOT).get("id") or ID_PLANTILLA) != ID_PLANTILLA:
                try:
                    canal.actualizar()
                except ErrorConsenso as e:
                    if not canal.hay_copia():
                        raise
                    print(f"Aviso: {e}. Sigo con lo último que se consultó.")
            que, como = alta.siguiente()
            print("Sigue: " + que)
            for linea in como:
                print("  " + linea)
        elif a.cmd == "rondas":
            for r in rondas():
                print(f"{r['id']}: {r.get('nombre', '')} | estado {r.get('estado')} | corte {r['fecha_corte']} | "
                      f"cierre {r.get('cierre') or 'por definir'} | {', '.join(e['ticker'] for e in r['emisoras'])}")
        elif a.cmd == "convertir":
            print(convertir(a.ronda, a.ticker))
        elif a.cmd == "bloqueadas":
            canal.actualizar()
            print("\n".join(canal.bloqueadas(issues=a.issues)) or "Ninguna emisora bloqueada.")
        elif a.cmd == "avisos":
            canal.actualizar()
            if a.issues:
                print("\n".join(canal.abrir_issues()) or "Sin avisos nuevos.")
                return 0
            nuevos = canal.pendientes()
            for av in nuevos:
                print(f"[{av['id']}] {av['fecha']} {av['titulo']}\n{av['texto']}\n")
            print(f"{len(nuevos)} aviso(s) sin leer." if nuevos else "Sin avisos nuevos.")
            if a.leidos and nuevos:
                canal.marcar_leidos([av["id"] for av in nuevos])
                print("Marcados como leídos en research/consenso/estado.yaml (haz commit para que Conclave lo vea).")
        elif a.cmd == "traer":
            canal.actualizar()
            print(f"Ronda {a.ronda} en rondas/{a.ronda}/ con la huella anunciada: {canal.traer(a.ronda)}")
            print(f"Siguiente paso: lee rondas/{a.ronda}/LEEME.md y corre `bajar {a.ronda}`.")
        elif a.cmd == "estado":
            if a.ronda and not a.situacion:
                raise ErrorConsenso("faltan la emisora y la situación: estado <ronda> <TICKER> <situación>")
            if a.situacion:
                canal.anotar(a.ronda, a.ticker.upper(), a.situacion, a.nota)
            est = canal.leer_estado()
            print(f"Avisos leídos: {', '.join(map(str, est['avisos_leidos'])) or 'ninguno'}")
            for ro, ems in est["rondas"].items():
                print(f"{ro}: " + ", ".join(f"{t} {e['situacion']}" for t, e in ems.items()))
        elif a.cmd == "bajar":
            for linea in instalar(a.ronda, emisoras=_lista(a.emisoras), aparte=a.aparte):
                print(linea)
            print(f"Siguiente paso: lee rondas/{a.ronda}/LEEME.md y docs/consenso_a_ciegas.md, completa cada emisora y corre `verificar`.")
        elif a.cmd == "verificar":
            ver = verificar(a.ronda, emisoras=_lista(a.emisoras))
            for t, v in ver.items():
                s = v["resumen"]
                extra = f" | {s['rating']} | PO {s['target_price']:,.2f} | rend. total {s['expected_total_return']:.1%}" if s else ""
                print(f"{t}: {v['estado']}{extra}")
                for pr in v["problemas"]:
                    print(f"  - {pr}")
                _avisos_libre(s)
            return 1 if any(v["estado"] == "con_problemas" for v in ver.values()) else 0
        elif a.cmd == "enviar":
            env, ruta, ver = enviar(a.ronda, emisoras=_lista(a.emisoras))
            print(f"Envío {env['id']}: {len(env['emisoras'])} emisoras ({', '.join(e['ticker'] for e in env['emisoras'])})")
            for t, v in ver.items():
                _avisos_libre(v["resumen"], t + ": ")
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
    except (ErrorConsenso, yaml.YAMLError, json.JSONDecodeError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
