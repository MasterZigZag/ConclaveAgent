"""Alta de una casa nueva (`iniciar`) y guía del siguiente paso (`siguiente`)."""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import unicodedata
from pathlib import Path

import yaml

from . import ID_PLANTILLA, REPO_ROOT, ErrorConsenso, _equipo, cargar_ronda, huella_ronda, ruta_aparte, ruta_modelo, ultimo_envio, verificar
from . import avisos as canal

APP = "https://github.com/apps/conclave-equity-research/installations/new"
NOMBRE = re.compile(r"[^\W_][\w .,'-]{1,59}")
ID_CASA = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])")
CON_MARCADOR = ("CLAUDE.md", "AGENTS.md", "marca/marca.yaml", "marca/logo.svg", "research/base/README.md", "docs/*.md", "templates/*",
                ".claude/agents/*.md")


def _slug(nombre: str) -> str:
    t = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40].strip("-")


def iniciar(nombre: str, herramienta: str, proveedor: str, modelo: str, id_casa: str | None = None, casa: Path = REPO_ROOT) -> dict:
    """Pone la identidad de la casa en research/equipo.yaml y sustituye el marcador de la plantilla. Solo corre una vez."""
    actual = _equipo(casa)
    if actual.get("id") != ID_PLANTILLA:
        raise ErrorConsenso(f"esta casa ya tiene identidad: {actual.get('nombre')} ({actual.get('id')}). Para cambiarla, edita research/equipo.yaml")
    nombre = " ".join(unicodedata.normalize("NFC", nombre).replace("’", "'").split())
    id_casa = id_casa or _slug(nombre)
    if not NOMBRE.fullmatch(nombre) or "tu casa" in nombre.lower():
        raise ErrorConsenso("el nombre de la casa debe tener de 2 a 60 letras o números (se permiten espacios, puntos, comas, apóstrofos y guiones)")
    if not ID_CASA.fullmatch(id_casa) or id_casa == ID_PLANTILLA:
        raise ErrorConsenso(f"id no válido: {id_casa!r}. Usa --id con minúsculas, números y guiones")
    datos = {"id": id_casa, "nombre": nombre, "harness": herramienta, "proveedor_llm": proveedor, "modelo_llm": modelo}
    for k, v in datos.items():
        if not str(v or "").strip() or len(str(v)) > 80 or not str(v).isprintable():
            raise ErrorConsenso(f"falta un dato o no es válido: {k}")
    p = casa / "research" / "equipo.yaml"
    texto = p.read_text(encoding="utf-8")
    for k, v in datos.items():
        linea = f"{k}: {json.dumps(str(v).strip(), ensure_ascii=False)}"
        texto, n = re.subn(rf"(?m)^{k}:.*$", lambda _: linea, texto, count=1)
        if not n:
            texto += linea + "\n"
    archivos = sorted({f for patron in CON_MARCADOR for f in casa.glob(patron) if f.is_file()})
    for f in archivos:
        t = f.read_text(encoding="utf-8")
        nuevo = t.replace("Tu Casa Research", nombre).replace("Tu Casa", nombre)
        if nuevo != t:
            f.write_text(nuevo, encoding="utf-8")
    p.write_text(texto, encoding="utf-8")          # al final: si algo falla antes, se puede volver a correr
    return datos


# --------------------------------------------------------------------------- siguiente paso

def _git(casa: Path, *args: str) -> str | None:
    r = subprocess.run(["git", *args], cwd=casa, capture_output=True, text=True, timeout=60)
    return r.stdout.strip() if r.returncode == 0 else None


def rondas_abiertas(casa: Path, hoy: str | None = None) -> list[dict]:
    """Rondas anunciadas que siguen abiertas, la que cierra primero al principio, según los avisos (también los ya leídos)."""
    hoy, todos, out = hoy or dt.date.today().isoformat(), canal.avisos(casa), {}
    cerradas = {a["ronda"] for a in todos if a["tipo"] == "cierre"}
    for a in todos:
        if a["tipo"] == "ronda_abierta" and a["ronda"] and a["ronda"] not in cerradas and (not a["vigente_hasta"] or a["vigente_hasta"] >= hoy):
            out[a["ronda"]] = a | {"huella": [x["huella"] for x in todos if x["ronda"] == a["ronda"] and x["huella"]][-1:]}
    return sorted(out.values(), key=lambda a: (a["vigente_hasta"] or "9999", a["id"]))


def _por_subir(casa: Path, rutas: list[str]) -> str | None:
    """Qué falta para que `rutas` estén en la rama principal del repositorio en GitHub; None si ya están."""
    if _git(casa, "status", "--porcelain", "--", *rutas) != "":
        return f"Haz commit de {' y '.join(rutas)} y push a la rama principal de tu repositorio."
    ref = _git(casa, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    principal = ref.removeprefix("origin/") if ref else None
    if not principal:
        linea = (_git(casa, "ls-remote", "--symref", "origin", "HEAD") or "").split()
        principal = linea[1].removeprefix("refs/heads/") if len(linea) > 1 else "main"
    _git(casa, "fetch", "--quiet", "origin", f"+refs/heads/{principal}:refs/remotes/origin/{principal}")
    if _git(casa, "rev-list", "--count", f"origin/{principal}..HEAD", "--", *rutas) == "0" or _git(casa, "diff", "--quiet", f"origin/{principal}", "HEAD", "--", *rutas) == "":
        return None
    return f"Tu trabajo todavía no está en la rama principal (`{principal}`) de tu repositorio en GitHub, que es la que lee Conclave: súbelo o intégralo ahí."


def siguiente(casa: Path = REPO_ROOT, hoy: str | None = None) -> tuple[str, list[str]]:
    """(qué sigue, comandos o detalles). Solo mira; no cambia el trabajo de la casa."""
    if _equipo(casa).get("id") == ID_PLANTILLA:
        return "Ponle identidad a tu casa.", ['python -m tools.consenso iniciar --nombre "Nombre de la casa" --herramienta <herramienta> --proveedor <proveedor> --modelo <modelo de IA>']
    abiertas = rondas_abiertas(casa, hoy)
    if not abiertas:
        return "No hay rondas abiertas. Tu casa está lista; el próximo aviso llegará como issue a tu repositorio.", []
    listas = []
    for a in abiertas:
        pendiente, que, como = _siguiente_en(casa, a)
        if pendiente:
            otras = [x["ronda"] for x in abiertas if x is not a and x["ronda"] not in listas]
            return que, como + ([f"También está abierta: {', '.join(otras)}. Primero va la que cierra antes."] if otras else [])
        listas.append(a["ronda"])
        ultimo = (que, como)
    return ultimo if len(abiertas) == 1 else (f"No queda nada pendiente en las rondas abiertas ({', '.join(listas)}).", ultimo[1])


def _siguiente_en(casa: Path, a: dict) -> tuple[bool, str, list[str]]:
    py, rid = "python -m tools.consenso", a["ronda"]
    if not (casa / "rondas" / rid / "ronda.yaml").exists() or (a["huella"] and huella_ronda(cargar_ronda(rid, casa)) != a["huella"][0]):
        return True, f"{a['titulo']}. Trae la ronda a tu casa.", [f"{py} traer {rid}"]
    ronda = cargar_ronda(rid, casa)
    subir = ["research", f"rondas/{rid}"]
    declarado = canal.leer_estado(casa)["rondas"].get(rid)
    fuera = {t for t, e in (declarado if isinstance(declarado, dict) else {}).items() if isinstance(e, dict) and e.get("situacion") == "no_participa"}
    dentro = [e["ticker"] for e in ronda["emisoras"] if e["ticker"] not in fuera]
    ult = ultimo_envio(casa, ronda)
    if not dentro:
        falta = _por_subir(casa, subir)
        nota = [f"Ya habías enviado {rid}: ese envío sigue contando mientras exista en research/envios/rondas/{rid}/."] if ult else []
        return bool(falta), f"Tu casa marcó que no participa en la ronda {rid}.", ([falta] if falta else []) + nota
    ver = verificar(rid, casa, casa, dentro)
    faltan = [t for t, v in ver.items() if v["estado"] == "sin_modelo"]
    if faltan:
        return True, f"Ronda {rid}: instala los modelos base de {', '.join(faltan)}.", [
            f"{py} bajar {rid} --emisoras {','.join(faltan)}", f"Si no vas a cubrir alguna: {py} estado {rid} <TICKER> no_participa"]
    malas = {t: v["problemas"] for t, v in ver.items() if v["estado"] == "con_problemas"}
    if malas:
        t, ps = min(malas.items(), key=lambda x: len(x[1]))
        em = next(e for e in ronda["emisoras"] if e["ticker"] == t)
        ruta = ruta_modelo(casa, em, rid)
        det = [f"Lee rondas/{rid}/LEEME.md y completa {ruta.relative_to(casa)} (listas: {len(ver) - len(malas)} de {len(ver)}).", *[f"  - {x}" for x in ps[:8]]]
        if len(ps) > 8:
            det.append(f"  - y {len(ps) - 8} más: {py} verificar {rid} --emisoras {t}")
        if not ruta_aparte(casa, em, rid).exists():
            det.append(f"Si ese modelo es tu cobertura anterior y no el de la ronda: {py} bajar {rid} --emisoras {t} --aparte")
        return True, f"Ronda {rid}: trabaja en {t}.", det
    enviar = [f"{py} enviar {rid} --emisoras {','.join(ver)}"]
    if ult and ult[0]["corrida"].get("hash_paquete_insumos") != f"{rid}:{huella_ronda(ronda)}":
        return True, f"La ronda {rid} cambió después de tu envío. Revisa qué cambió y vuelve a enviar.", enviar
    enviados = {e["ticker"]: (round(e["target_price"], 4), e["rating"]) for e in ult[0]["emisoras"]} if ult else {}
    if enviados != {t: (round(v["resumen"]["target_price"], 4), v["resumen"]["rating"]) for t, v in ver.items()}:
        return True, f"Ronda {rid}: tus {len(ver)} emisoras están listas. Arma el envío.", enviar
    falta = _por_subir(casa, subir)
    if falta:
        return True, f"Ronda {rid}: el envío está armado, falta subirlo.", [falta]
    return False, f"Ronda {rid}: tu entrega ya está en GitHub.", [
        "Si tu casa ya está inscrita, Conclave la revisa y te responde con un issue en este repositorio, normalmente en unas horas.",
        f"Si no llega: busca el issue «Tu casa ya está inscrita» y comprueba que la app esté instalada ({APP})."]
