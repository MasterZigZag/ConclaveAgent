"""Canal de Conclave hacia las casas: avisos, toma de rondas y estado de la casa.

Conclave publica en un repositorio público (`avisos.yaml` y `rondas/<id>/`). La casa lo lee con git, sin permisos ni
cuentas, y responde en su propio repositorio, en `research/consenso/estado.yaml`, que solo lee el organizador.

Lo que llega se trata como DATO: se valida, se copia y se muestra; nunca se ejecuta.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

from .notas import FORMATO as FORMATO_NOTAS
from . import REPO_ROOT, ErrorConsenso, _equipo, base_notas, cargar_ronda, contenido_base, huella_ronda, ruta_trabajo

URL = "https://github.com/MasterZigZag/conclave-public.git"
RAMA, REF = "main", "refs/conclave/publico"
ID_RONDA = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,15}")
MODOS = ("automatico", "manual")
SITUACIONES = ("pendiente", "en_proceso", "entregada", "no_participa", "bloqueada")
MAX_ARCHIVO = 2_000_000


def _git(casa: Path, *args: str, timeout: int = 60) -> bytes:
    entorno = os.environ | {"GIT_TERMINAL_PROMPT": "0"}
    try:
        r = subprocess.run(["git", *args], cwd=casa, capture_output=True, timeout=timeout, env=entorno)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ErrorConsenso(f"git no respondió: {e}") from e
    if r.returncode:
        lineas = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ErrorConsenso(next((x for x in lineas if x.startswith("fatal:")), lineas[-1] if lineas else "git falló"))
    return r.stdout


def actualizar(casa: Path = REPO_ROOT, timeout: int = 60) -> None:
    """Trae el repositorio público a una referencia aparte: no toca ramas, archivos ni remotos de la casa."""
    url = os.environ.get("CONCLAVE_PUBLICO") or URL
    try:
        _git(casa, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", url, f"+refs/heads/{RAMA}:{REF}", timeout=timeout)
    except ErrorConsenso as e:
        raise ErrorConsenso(f"no se pudo leer el repositorio público de Conclave ({e})") from e


def hay_copia(casa: Path = REPO_ROOT) -> bool:
    try:
        return bool(_git(casa, "rev-parse", "--verify", "--quiet", REF))
    except ErrorConsenso:
        return False


def _limpio(v, largo: int) -> str:
    """Texto sin caracteres de control, recortado."""
    return "".join(ch for ch in str(v or "") if ch == "\n" or ch.isprintable())[:largo].strip()


def avisos(casa: Path = REPO_ROOT) -> list[dict]:
    """Avisos publicados, validados. Uno mal formado se omite: no debe tapar a los demás."""
    datos = yaml.safe_load(_git(casa, "show", f"{REF}:avisos.yaml").decode("utf-8")) or {}
    out = []
    for a in (datos.get("avisos") or []) if isinstance(datos, dict) else []:
        if not isinstance(a, dict) or type(a.get("id")) is not int or not a.get("titulo"):
            continue
        ronda = str(a.get("ronda") or "")
        out.append({"id": a["id"], "fecha": _limpio(a.get("fecha"), 10), "tipo": _limpio(a.get("tipo"), 30),
                    "ronda": ronda if ID_RONDA.fullmatch(ronda) else None, "huella": _limpio(a.get("huella"), 12) or None,
                    "vigente_hasta": _limpio(a.get("vigente_hasta"), 10) or None,
                    "titulo": _limpio(a["titulo"], 160).replace("\n", " "), "texto": _limpio(a.get("texto"), 4000)})
    return sorted(out, key=lambda a: a["id"])


# --------------------------------------------------------------------------- estado de la casa

def modo(casa: Path = REPO_ROOT) -> str:
    """`automatico` si la casa aceptó trabajar sola en las rondas; `manual` si no lo dice o el valor no es válido."""
    m = str(_equipo(casa).get("modo_trabajo") or "").strip()
    return m if m in MODOS else "manual"


def cambiar_modo(nuevo: str, casa: Path = REPO_ROOT) -> None:
    if nuevo not in MODOS:
        raise ErrorConsenso(f"modo no válido: {nuevo} (usa {' o '.join(MODOS)})")
    _equipo(casa)
    p = casa / "research" / "equipo.yaml"
    texto = p.read_text(encoding="utf-8")
    linea = f"modo_trabajo: {nuevo}"
    texto, n = re.subn(r"(?m)^modo_trabajo:[ \t]*[^\s#]*", linea, texto)
    if not n:
        texto = texto.rstrip("\n") + f"\n{linea}\n"
    p.write_text(texto, encoding="utf-8")


def ruta_estado(casa: Path = REPO_ROOT) -> Path:
    return casa / "research" / "consenso" / "estado.yaml"


def leer_estado(casa: Path = REPO_ROOT) -> dict:
    p = ruta_estado(casa)
    try:
        d = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
        return {"avisos_leidos": list(d.get("avisos_leidos") or []), "rondas": dict(d.get("rondas") or {})}
    except (yaml.YAMLError, AttributeError, TypeError, ValueError) as e:
        raise ErrorConsenso(f"{p.relative_to(casa)} no se puede leer: corrígelo o bórralo ({' '.join(str(e).split())[:200]})") from e


def _guardar(casa: Path, d: dict) -> None:
    p = ruta_estado(casa)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# Lo que tu casa le dice a Conclave. Lo escribe `python -m tools.consenso`; haz commit para que lo vea.\n"
                 "# Sin cifras: ni precios objetivo, ni supuestos, ni recomendaciones.\n"
                 + yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")


def pendientes(casa: Path = REPO_ROOT, hoy: str | None = None) -> list[dict]:
    """Avisos vigentes que la casa no ha marcado como leídos."""
    hoy, leidos = hoy or dt.date.today().isoformat(), set(leer_estado(casa)["avisos_leidos"])
    return [a for a in avisos(casa) if a["id"] not in leidos and (not a["vigente_hasta"] or a["vigente_hasta"] >= hoy)]


def marcar_leidos(ids: list[int], casa: Path = REPO_ROOT) -> None:
    d = leer_estado(casa)
    d["avisos_leidos"] = sorted(set(d["avisos_leidos"]) | set(ids))
    _guardar(casa, d)


def anotar(ronda_id: str, ticker: str, situacion: str, nota: str | None = None, casa: Path = REPO_ROOT) -> None:
    """Anota el avance de una emisora. Es informativo: la entrega la comprueba el organizador con `revisar`."""
    if situacion not in SITUACIONES:
        raise ErrorConsenso(f"situación no válida: {situacion} (usa {', '.join(SITUACIONES)})")
    if ticker not in [e["ticker"] for e in cargar_ronda(ronda_id, casa)["emisoras"]]:
        raise ErrorConsenso(f"{ticker} no es emisora de la ronda {ronda_id}")
    d = leer_estado(casa)
    d["rondas"].setdefault(ronda_id, {})[ticker] = {"situacion": situacion, "fecha": dt.date.today().isoformat()} | (
        {"nota": _limpio(nota, 300)} if nota else {})
    _guardar(casa, d)
    if situacion == "no_participa":
        _quitar_base(ronda_id, ticker, casa)


def _quitar_base(ronda_id: str, ticker: str, casa: Path) -> None:
    """Quita el modelo base recién bajado de una emisora que la casa no cubrirá, solo si está intacto y no hay nada más."""
    ronda = cargar_ronda(ronda_id, casa)
    ruta = ruta_trabajo(casa, next(e for e in ronda["emisoras"] if e["ticker"] == ticker), ronda)
    if ruta.exists() and ruta.read_bytes() == contenido_base(ronda, ticker) and all(
            p == ruta or (p == ruta.parent / "notas.md" and p.read_text(encoding="utf-8", errors="replace") == base_notas(ronda, ticker))
            for p in ruta.parent.rglob("*") if p.is_file()):
        shutil.rmtree(ruta.parent)


# --------------------------------------------------------------------------- tomar una ronda

def _sin_empezar(casa: Path, ronda_id: str) -> dict[str, Path]:
    """Modelos de la casa idénticos al modelo base que ya tenía: bajados y sin tocar."""
    if not (casa / "rondas" / ronda_id / "ronda.yaml").exists():
        return {}
    try:
        ronda = cargar_ronda(ronda_id, casa)
    except ErrorConsenso:             # la copia anterior está dañada: solo se reemplaza
        return {}
    rutas = {e["ticker"]: ruta_trabajo(casa, e, ronda) for e in ronda["emisoras"]}
    return {t: r for t, r in rutas.items() if r.exists() and r.read_bytes() == contenido_base(ronda, t)}


def traer(ronda_id: str, casa: Path = REPO_ROOT) -> str:
    """Copia `rondas/<id>/` del repositorio público a la casa, solo si su huella es la anunciada. Devuelve la huella."""
    if not ID_RONDA.fullmatch(ronda_id):
        raise ErrorConsenso(f"id de ronda no válido: {ronda_id!r}")
    anunciadas = [a["huella"] for a in avisos(casa) if a["ronda"] == ronda_id and a["huella"]]
    if not anunciadas:
        raise ErrorConsenso(f"Conclave no ha anunciado la ronda {ronda_id}")
    base = f"rondas/{ronda_id}/"
    filas = [f for f in _git(casa, "ls-tree", "-r", "-l", "-z", REF, "--", base).decode("utf-8").split("\0") if f]
    with tempfile.TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        for fila in filas:
            meta, ruta = fila.split("\t", 1)
            modo, tipo, sha, tam = meta.split()
            partes = ruta.split("/")
            if modo not in ("100644", "100755") or tipo != "blob" or not ruta.startswith(base) or {"", ".", ".."} & set(partes) or "\\" in ruta:
                raise ErrorConsenso(f"la ronda trae un archivo no permitido: {ruta}")
            if int(tam) > MAX_ARCHIVO:
                raise ErrorConsenso(f"la ronda trae un archivo demasiado grande: {ruta}")
            destino = raiz / ruta
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(_git(casa, "cat-file", "blob", sha))
        huella = huella_ronda(cargar_ronda(ronda_id, raiz))
        if huella != anunciadas[-1]:
            raise ErrorConsenso(f"la huella de la ronda {ronda_id} ({huella}) no es la anunciada ({anunciadas[-1]}): no se copió nada")
        final = casa / "rondas" / ronda_id
        final.parent.mkdir(exist_ok=True)
        intactos = _sin_empezar(casa, ronda_id)
        vieja = cargar_ronda(ronda_id, casa) if intactos else None
        sin_notas = {t for t, r in intactos.items() if not (n := r.parent / "notas.md").exists()
                     or (n.is_file() and n.read_text(encoding="utf-8", errors="replace") == base_notas(vieja, t))}
        if final.exists():            # la definición es de Conclave: el trabajo de la casa nunca vive aquí
            shutil.rmtree(final)
        shutil.copytree(raiz / "rondas" / ronda_id, final)
    for ticker, ruta in intactos.items():     # la ronda cambió y la casa no había empezado: recibe el modelo nuevo
        nueva = cargar_ronda(ronda_id, casa)
        contenido = contenido_base(nueva, ticker)
        em = next((e for e in nueva["emisoras"] if e["ticker"] == ticker), None)
        if contenido is not None and em and ruta_trabajo(casa, em, nueva) == ruta:
            ruta.write_bytes(contenido)
            if ticker in sin_notas and nueva.get("formato_notas") == FORMATO_NOTAS:
                (ruta.parent / "notas.md").write_text(base_notas(nueva, ticker), encoding="utf-8")
            for p in (x for x in (final / ticker).iterdir() if x.is_file() and x.name != "modelo_base.yaml"):
                (ruta.parent / "insumos").mkdir(exist_ok=True)
                shutil.copy2(p, ruta.parent / "insumos" / p.name)
    marcar_leidos([a["id"] for a in avisos(casa) if a["ronda"] == ronda_id], casa)
    return huella


# --------------------------------------------------------------------------- avisar con un issue en el repositorio de la casa

def titulo_issue(a: dict) -> str:
    return f"[Conclave {a['id']}] {a['titulo']}"


def cuerpo_issue(a: dict, automatico: bool | None = None) -> str:
    pasos = (f"\n\nPara empezar: `python -m tools.consenso traer {a['ronda']}` y sigue `rondas/{a['ronda']}/LEEME.md`."
             if a["tipo"] == "ronda_abierta" and a["ronda"] else "")
    si = "tu agente lo toma solo. Para detenerlo: `python -m tools.consenso modo manual` y súbelo a la rama principal."
    cierre = (f"Si tu casa está en modo automático, {si} Si está en modo manual, decide tú si participa." if automatico is None else
              f"Tu casa está en modo automático: {si}" if automatico else "Tu casa está en modo manual: decide tú si participa.")
    return f"{a['texto']}{pasos}\n\n{cierre}\n"


def cubiertos(titulos: list[str]) -> set[int]:
    """Avisos que ya tienen issue: «[Conclave 4] …» cubre uno; «[Conclave 1-5] …», el mensaje de bienvenida, los cubre todos."""
    hallados = (re.match(r"\[Conclave (?:(\d{1,5})-)?(\d{1,5})\]", t) for t in titulos)
    return {n for m in hallados if m for n in range(int(m[1] or m[2]), int(m[2]) + 1)}


def resumen(todos: list[dict], hoy: str | None = None) -> tuple[str, str]:
    """(marca, cuerpo) de un solo mensaje para una casa nueva, en lugar de un issue por cada aviso publicado antes de que llegara."""
    hoy = hoy or dt.date.today().isoformat()
    vigentes = [a for a in todos if not a["vigente_hasta"] or a["vigente_hasta"] >= hoy]
    cerradas = {a["ronda"] for a in todos if a["tipo"] == "cierre"}
    abiertas = sorted((a for a in vigentes if a["tipo"] == "ronda_abierta" and a["ronda"] not in cerradas), key=lambda a: a["vigente_hasta"] or "9999")
    otros = [a for a in vigentes if a["tipo"] != "ronda_abierta"]
    L = ["**Rondas abiertas**, la que cierra primero al principio:", "", *(f"- {a['titulo']}" for a in abiertas)] if abiertas else ["No hay rondas abiertas."]
    L += ["", "**Otros avisos vigentes:**", "", *(f"- {a['titulo']}" for a in otros)] if otros else []
    L += ["", "Para leerlos completos: `python -m tools.consenso avisos`. Para saber qué sigue: `python -m tools.consenso siguiente`."]
    return f"[Conclave 1-{max((a['id'] for a in todos), default=1)}]", "\n".join(L) + "\n"


def _gh(casa: Path, *args: str) -> str:
    r = subprocess.run(["gh", *args], cwd=casa, capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise ErrorConsenso(f"gh: {r.stderr.strip()}")
    return r.stdout


def bloqueadas(casa: Path = REPO_ROOT, issues: bool = False) -> list[str]:
    """Emisoras que la casa marcó `bloqueada` en rondas vigentes. Con `issues`, abre uno por emisora si no hay ya uno abierto."""
    vigentes = {a["ronda"] for a in avisos(casa) if a["ronda"] and (not a["vigente_hasta"] or a["vigente_hasta"] >= dt.date.today().isoformat())}
    out = []
    abiertos = [i["title"] for i in json.loads(_gh(casa, "issue", "list", "--state", "open", "--limit", "1000", "--json", "title"))] if issues else []
    for rid, ts in leer_estado(casa)["rondas"].items():
        if rid not in vigentes or not isinstance(ts, dict) or not (casa / "rondas" / rid / "ronda.yaml").exists():
            continue
        for t in [x["ticker"] for x in cargar_ronda(rid, casa)["emisoras"]]:
            e = ts.get(t)
            if not isinstance(e, dict) or e.get("situacion") != "bloqueada":
                continue
            titulo, nota = f"Ronda {rid}: {t} está bloqueada", _limpio(str(e.get("nota") or "sin nota"), 300)
            out.append(f"{titulo}: {nota}")
            if issues and titulo not in abiertos:
                _gh(casa, "issue", "create", "--title", titulo, "--body",
                    f"Tu agente no pudo seguir con {t}. Lo que falta:\n\n> {nota}\n\nCuando se resuelva, corre "
                    f"`python -m tools.consenso estado {rid} {t} pendiente`, súbelo a la rama principal y cierra este issue.\n")
    return out


def abrir_issues(casa: Path = REPO_ROOT) -> list[str]:
    """Abre un issue por aviso pendiente en el repositorio de la casa (GitHub Actions); a una casa nueva, uno solo con todos. No repite."""
    def gh(*args: str) -> str:
        return _gh(casa, *args)
    solo = modo(casa) == "automatico" if (casa / "research" / "equipo.yaml").exists() else False
    ya = [i["title"] for i in json.loads(gh("issue", "list", "--state", "all", "--limit", "1000", "--json", "title"))]
    nuevos, hechos = [], cubiertos(ya)
    faltan = [a for a in pendientes(casa) if a["id"] not in hechos]
    if not hechos and len(faltan) > 1:
        marca, cuerpo = resumen(avisos(casa))
        gh("issue", "create", "--title", f"{marca} Avisos de Conclave para tu casa", "--body", cuerpo)
        return [f"{marca} Avisos de Conclave para tu casa"]
    for a in faltan:
        gh("issue", "create", "--title", titulo_issue(a), "--body", cuerpo_issue(a, solo))
        nuevos.append(titulo_issue(a))
    return nuevos
