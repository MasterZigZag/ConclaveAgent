"""Estado del repositorio al abrir sesión (lo corre el hook SessionStart de .claude/settings.json).

Motivo: cada sesión nueva clona la rama por defecto de GitHub. Si el trabajo de sesiones anteriores quedó en
otras ramas sin integrar, la sesión arranca con una foto vieja de la cobertura. Este script
trae las ramas remotas y avisa, antes de cualquier trabajo, si hay commits que la rama actual no tiene.

Uso: python -m tools.estado_sesion   (nunca falla: un error de red o de git solo se reporta)
"""
from __future__ import annotations

import collections
import sys
import pathlib
import subprocess

REPO = pathlib.Path(__file__).resolve().parents[1]


def git(*args: str, timeout: int = 60) -> str:
    r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} falló")
    return r.stdout.strip()


def cobertura() -> str:
    try:
        import yaml
        u = yaml.safe_load((REPO / "research" / "universo.yaml").read_text(encoding="utf-8"))
        em = [e for s in u["sectores"].values() for e in s["emisoras"]]
        c = collections.Counter(e["estado"] for e in em)
        return f"{c.get('cubierta', 0)} emisoras cubiertas de {len(em)} en el universo (research/universo.yaml)"
    except Exception as exc:  # noqa: BLE001
        return f"no se pudo leer research/universo.yaml ({exc})"


def main() -> int:
    out = ["## Estado del repositorio al abrir sesión (tools/estado_sesion.py)"]
    try:
        rama = git("rev-parse", "--abbrev-ref", "HEAD")
        out.append(f"- Rama actual: `{rama}` ({git('log', '-1', '--format=%h %cs %s')})")
        try:
            git("fetch", "--quiet", "--prune", "origin", timeout=90)
        except Exception as exc:  # noqa: BLE001
            out.append(f"- **No se pudo hacer `git fetch`** ({exc}); el aviso de ramas puede estar incompleto.")
        try:
            defecto = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
        except Exception:  # noqa: BLE001
            try:  # clon sin origin/HEAD: se pregunta al remoto
                linea = git("ls-remote", "--symref", "origin", "HEAD", timeout=30).splitlines()[0]
                defecto = linea.split()[1].removeprefix("refs/heads/")
            except Exception:  # noqa: BLE001
                defecto = None
        if defecto:
            out.append(f"- Rama por defecto en GitHub: `{defecto}`")
        pend = []
        for ref in git("for-each-ref", "--format=%(refname:short)", "refs/remotes/origin").splitlines():
            if ref in ("origin", "origin/HEAD") or ref == f"origin/{rama}":
                continue
            n = int(git("rev-list", "--count", f"HEAD..{ref}") or 0)
            if n:
                pend.append((git("log", "-1", "--format=%cs", ref), ref, n, git("log", "-1", "--format=%s", ref)))
        ahead_def = int(git("rev-list", "--count", f"origin/{defecto}..HEAD") or 0) if defecto and rama != defecto else 0
        if pend:
            out.append("- **ATENCIÓN: hay trabajo en ramas remotas que esta sesión NO tiene.** Antes de cualquier trabajo "
                       "sustantivo, revísalas e intégralas (`git merge --ff-only origin/<rama>` si es avance lineal; si no, "
                       "`git merge`) o confirma con el usuario que se descartan (la sesión programada de Conclave no las integra). No supongas que el repo local está al día:")
            for fecha, ref, n, msg in sorted(pend, reverse=True):
                out.append(f"  - `{ref}`: {n} commits que no tienes (último {fecha}: {msg[:110]})")
        else:
            out.append("- Al día: ninguna rama remota tiene commits que esta sesión no tenga.")
        if ahead_def:
            out.append(f"- La rama por defecto (`{defecto}`) está {ahead_def} commits detrás de esta rama: al cerrar, "
                       "intégrala para que la próxima sesión arranque al día (ver «Git» en head-of-research.md).")
    except Exception as exc:  # noqa: BLE001
        out.append(f"- No se pudo revisar git ({exc}).")
    out.append(f"- Cobertura: {cobertura()}")
    try:  # calendario de resultados y revisiones post-resultados (regla del 2026-12-14)
        sys.path.insert(0, str(REPO))
        from tools.dashboard.revision import alertas_calendario
        al = alertas_calendario()
        out.append("- Calendario de resultados: " + ("sin alertas." if not al else "atención:"))
        out.extend("  " + a for a in al)
    except Exception as exc:  # noqa: BLE001
        out.append(f"- No se pudo leer el calendario de resultados ({exc}).")
    try:  # avisos de Conclave (tools/consenso/avisos.py): solo informa; si la casa trabaja sola lo dice modo_trabajo en equipo.yaml
        sys.path.insert(0, str(REPO))
        from tools.consenso import avisos as canal
        canal.actualizar(REPO, timeout=20)
        nuevos = canal.pendientes(REPO)
        out.append("- Avisos de Conclave: " + ("sin avisos nuevos." if not nuevos else "hay avisos sin leer (`python -m tools.consenso avisos`). "
                                               + ("La casa está en modo automático: los atiende la sesión automática (GitHub Actions o la programada) con `python -m tools.consenso turno`:" if canal.modo(REPO) == "automatico"
                                                  else "Díselo al usuario y pregúntale si la casa participa; no empieces por tu cuenta:")))
        out.extend(f"  - [{a['id']}] {a['fecha']} {a['titulo']}" for a in nuevos)
    except Exception as exc:  # noqa: BLE001
        out.append(f"- No se pudieron revisar los avisos de Conclave ({exc}).")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
