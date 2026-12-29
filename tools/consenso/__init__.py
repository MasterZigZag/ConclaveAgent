"""Rondas de consenso a ciegas (instructivo: docs/consenso_a_ciegas.md).

Una ronda vive en `rondas/<id>/`: `ronda.yaml` (fecha de corte, emisoras, umbrales comunes), el macro de referencia
y un paquete de insumos por emisora en `rondas/<id>/<TICKER>/` (`modelo_base.yaml` + datos con fuente).

Participante:  rondas -> bajar -> (modelar) -> verificar -> enviar
Comprobación:  huella, revisar (vuelve a correr cada modelo con el motor; es lo que decide si un envío se acepta)

Nada aquí opina: se copian datos y se comprueba que los datos comunes sigan intactos y que el modelo sea
reproducible. La consolidación del consenso y su página son del organizador y no viven en este repositorio.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import shutil
import statistics as st
from pathlib import Path

import yaml

from tools.modelo import ModelError, core, run_model
from tools.modelo import envio as _envio

from . import libre as _libre
from . import notas as _notas

REPO_ROOT = core.REPO_ROOT
ID_PLANTILLA = "tu-casa"          # id de equipo con el que viene la plantilla: hay que cambiarlo antes de enviar
META_FIJA = ("ticker", "serie", "sector", "model_type", "currency", "units", "projection_years", "country", "fiscal_year_end_month")
METRICAS = ("revenue", "ebitda", "net_income", "eps", "dps")
HISTORIA_OPCIONAL = ("dps", "other_income")   # series de `historical` que pueden quedar en null en una ronda de datos propios
ANOS_HISTORIA_MINIMOS = 3         # años recientes que la casa debe capturar completos en una ronda de datos propios
TOLERANCIA_PO = 0.005             # diferencia máxima entre el PO enviado y el que reproduce el organizador


class ErrorConsenso(Exception):
    pass


# --------------------------------------------------------------------------- ronda y paquetes

def rondas(root: Path = REPO_ROOT) -> list[dict]:
    return [cargar_ronda(p.parent.name, root) for p in sorted((root / "rondas").glob("*/ronda.yaml"))]


def cargar_ronda(ronda_id: str, root: Path = REPO_ROOT) -> dict:
    d = root / "rondas" / ronda_id
    if not (d / "ronda.yaml").exists():
        raise ErrorConsenso(f"No existe la ronda {ronda_id} (falta {d / 'ronda.yaml'})")
    r = yaml.safe_load((d / "ronda.yaml").read_text(encoding="utf-8"))
    if r.get("id") != ronda_id or not r.get("fecha_corte") or not r.get("emisoras"):
        raise ErrorConsenso(f"{d / 'ronda.yaml'}: faltan id, fecha_corte o emisoras, o el id no coincide con la carpeta")
    r["dir"] = d
    r["fecha_corte"] = str(r["fecha_corte"])
    try:
        _libre.es_libre(r)
    except _libre.ErrorEntrega as e:
        raise ErrorConsenso(str(e)) from None
    return r


def datos_propios(ronda: dict) -> bool:
    """`datos: propios` en ronda.yaml: cada casa investiga y captura sus históricos y su balance. Sin el campo, o con
    `comunes`, los datos vienen en el paquete y no se cambian."""
    modo = ronda.get("datos") or "comunes"
    if modo not in ("comunes", "propios"):
        raise ErrorConsenso(f"ronda.yaml: datos debe ser 'comunes' o 'propios', no {modo!r}")
    return modo == "propios"


def huella_paquete(carpeta: Path) -> str:
    """Huella del paquete de una emisora: nombres y contenido de sus archivos."""
    h = hashlib.sha256()
    for p in sorted(x for x in carpeta.rglob("*") if x.is_file()):
        h.update(str(p.relative_to(carpeta)).encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def huella_ronda(ronda: dict) -> str:
    """Huella de la ronda: definición, macro de referencia y paquetes. Va en el envío (`hash_paquete_insumos`)."""
    h = hashlib.sha256()
    h.update(json.dumps({k: ronda.get(k) for k in ("id", "fecha_corte", "calificaciones")}, sort_keys=True).encode())
    if datos_propios(ronda):      # solo entonces: la huella de las rondas de datos comunes no cambia
        h.update(b"datos: propios")
    if _libre.es_libre(ronda):
        h.update(f"modelo: libre {ronda.get('anos_estimados', _libre.ANOS)}".encode())
    macro = ronda["dir"] / str(ronda.get("macro_referencia") or "")
    if ronda.get("macro_referencia") and macro.exists():
        h.update(macro.read_bytes())
    for em in ronda["emisoras"]:
        h.update(em["ticker"].encode())
        h.update(huella_paquete(ronda["dir"] / em["ticker"]).encode())
    return h.hexdigest()[:12]


def ruta_aparte(casa: Path, em: dict, ronda_id: str) -> Path:
    """Modelo de la ronda fuera de la cobertura: para una casa que ya cubre la emisora con sus propios datos."""
    return casa / "research" / "consenso" / ronda_id / em["ticker"] / "modelo.yaml"


def ruta_modelo(casa: Path, em: dict, ronda_id: str | None = None) -> Path:
    """Modelo de la casa para la emisora: el de la ronda en research/consenso/<ronda>/<TICKER>/ si existe
    (`bajar --aparte`); si no, el de su cobertura."""
    if ronda_id and ruta_aparte(casa, em, ronda_id).exists():
        return ruta_aparte(casa, em, ronda_id)
    return casa / "research" / "cobertura" / em["sector"] / em["ticker"] / "modelo.yaml"


def ruta_trabajo(casa: Path, em: dict, ronda: dict) -> Path:
    """El archivo que la casa llena para la emisora: `entrega.yaml` si la ronda es de modelo libre; si no, su `modelo.yaml`."""
    if _libre.es_libre(ronda):
        return _libre.carpeta(casa, ronda["id"], em["ticker"]) / "entrega.yaml"
    return ruta_modelo(casa, em, ronda["id"])


def archivo_paquete(ronda: dict, ticker: str) -> Path:
    """El archivo del paquete que se publica para la emisora."""
    return ronda["dir"] / ticker / ("ficha.yaml" if _libre.es_libre(ronda) else "modelo_base.yaml")


def contenido_base(ronda: dict, ticker: str) -> bytes | None:
    """Lo que la casa recibe para llenar, sin tocar; None si el paquete no está publicado."""
    p = archivo_paquete(ronda, ticker)
    if not p.exists():
        return None
    if not _libre.es_libre(ronda):
        return p.read_bytes()
    try:
        return _libre.base(ronda, ticker, core.load_yaml(p)).encode("utf-8")
    except (KeyError, TypeError, IndexError, ValueError, yaml.YAMLError) as e:
        raise ErrorConsenso(f"{ticker}: la ficha de la ronda está dañada ({type(e).__name__})") from None


def _equipo(casa: Path) -> dict:
    p = casa / "research" / "equipo.yaml"
    if not p.exists():
        raise ErrorConsenso("Falta research/equipo.yaml (identidad de la casa)")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def base_notas(ronda: dict, ticker: str) -> str:
    """`notas.md` con los títulos del formato, para llenar."""
    t = _notas.BASE.read_text(encoding="utf-8")
    return t.replace("{ticker}", ticker).replace("{ronda}", ronda["id"]).replace("{corte}", ronda["fecha_corte"])


# --------------------------------------------------------------------------- participante: bajar

def instalar(ronda_id: str, casa: Path = REPO_ROOT, origen: Path = REPO_ROOT, emisoras: list[str] | None = None,
             aparte: bool = False) -> list[str]:
    """Deja los modelos base y los insumos de la ronda en la casa. Nunca sobrescribe un modelo existente.
    Con `aparte`, los deja en research/consenso/<ronda>/<TICKER>/ y no toca la cobertura de la casa."""
    ronda, avisos = cargar_ronda(ronda_id, origen), []
    libre = _libre.es_libre(ronda)
    for em in ronda["emisoras"]:
        if emisoras and em["ticker"] not in emisoras:
            continue
        paquete = ronda["dir"] / em["ticker"]
        destino = ruta_aparte(casa, em, ronda["id"]) if aparte and not libre else ruta_trabajo(casa, em, ronda)
        contenido = contenido_base(ronda, em["ticker"])
        if contenido is None:
            avisos.append(f"{em['ticker']}: el paquete aún no está publicado")
            continue
        if destino.exists():
            avisos.append(f"{em['ticker']}: ya hay {'una entrega' if libre else 'un modelo'} en {destino.relative_to(casa)}; no se toca"
                          + ("" if aparte or "consenso" in destino.parts else " (si es tu cobertura propia, usa --aparte)"))
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(contenido)
        (destino.parent / "insumos").mkdir(exist_ok=True)
        for p in sorted(x for x in paquete.iterdir() if x.is_file() and x.name != "modelo_base.yaml"):
            shutil.copy2(p, destino.parent / "insumos" / p.name)
        notas = destino.parent / "notas.md"
        if ronda.get("formato_notas") == _notas.FORMATO and not notas.exists():
            notas.write_text(base_notas(ronda, em["ticker"]), encoding="utf-8")
        avisos.append(f"{em['ticker']}: {'entrega por llenar' if libre else 'modelo base'} en {destino.relative_to(casa)} e insumos en insumos/")
    macro = ronda["dir"] / str(ronda.get("macro_referencia") or "")
    if ronda.get("macro_referencia") and macro.exists():
        propio = casa / "research" / "macro" / "supuestos_macro.yaml"
        estado = (yaml.safe_load(propio.read_text(encoding="utf-8")) or {}).get("estado") if propio.exists() else None
        if estado in (None, "sin_inicializar"):
            propio.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(macro, propio)
            avisos.append("Macro de referencia de la ronda instalado en research/macro/supuestos_macro.yaml")
        elif propio.read_bytes() != macro.read_bytes():
            avisos.append(f"Tu casa ya tiene macro propio (estado {estado}); el de referencia está en {macro.relative_to(origen)}")
    return avisos


# --------------------------------------------------------------------------- verificación

def diferencias_datos(base: dict, modelo: dict) -> list[str]:
    """Datos comunes que la casa cambió respecto del paquete (deben quedar intactos)."""
    difs = []
    for k in META_FIJA:
        if (base.get("meta") or {}).get(k) != (modelo.get("meta") or {}).get(k):
            difs.append(f"meta.{k} cambió respecto del paquete")
    hb, hm = base.get("historical") or {}, modelo.get("historical") or {}
    for k in sorted(set(hb) | set(hm)):
        if hb.get(k) != hm.get(k):
            difs.append(f"historical.{k} cambió respecto del paquete")
    mb, mm = base.get("market") or {}, modelo.get("market") or {}
    for k, v in mb.items():
        if v is not None and mm.get(k) != v:
            difs.append(f"market.{k} cambió respecto del paquete")
        if v is None and mm.get(k) is None:
            difs.append(f"market.{k} es juicio de la casa y sigue en null")
    return difs


def pendientes_propios(base: dict, modelo: dict) -> list[str]:
    """Ronda de datos propios: lo que fija la ronda sigue intacto y la casa capturó lo suyo con fuente."""
    difs = []
    for k in META_FIJA:
        if (base.get("meta") or {}).get(k) != (modelo.get("meta") or {}).get(k):
            difs.append(f"meta.{k} cambió respecto de la ronda")
    mb, mm = base.get("market") or {}, modelo.get("market") or {}
    for k, v in mb.items():
        if v is not None and mm.get(k) != v:
            difs.append(f"market.{k} cambió respecto de la ronda")
        if v is None and mm.get(k) is None:
            difs.append(f"market.{k} sigue en null")
    hb, hm = base.get("historical") or {}, modelo.get("historical") or {}
    if hb.get("years") != hm.get("years"):
        difs.append("historical.years cambió respecto de la ronda")
    n = len(hb.get("years") or [])
    for k in hb:
        if k in ("years", "source"):
            continue
        v = hm.get(k)
        if not isinstance(v, list) or len(v) != n:
            difs.append(f"historical.{k} debe ser una lista de {n} valores")
        elif k not in HISTORIA_OPCIONAL and any(x is None for x in v[-ANOS_HISTORIA_MINIMOS:]):
            difs.append(f"historical.{k}: faltan datos en los últimos {ANOS_HISTORIA_MINIMOS} años")
    if not _texto(hm.get("source")):
        difs.append("historical.source: di de qué documentos salen los datos")
    return difs


@contextlib.contextmanager
def entorno_de(casa: Path):
    """Corre el motor de ESTE repositorio con la configuración y el macro de `casa` (su Ke y su macro son parte de su
    juicio). Así el organizador reproduce un modelo ajeno sin ejecutar código ajeno."""
    previo = (core.CONFIG_PATH, core.MACRO_PATH, core._MACRO_CACHE, core._KE_FIJO_CACHE)
    core.CONFIG_PATH = casa / "research" / "config.yaml"
    core.MACRO_PATH = casa / "research" / "macro" / "supuestos_macro.yaml"
    core._MACRO_CACHE, core._KE_FIJO_CACHE = None, None
    try:
        yield
    finally:
        core.CONFIG_PATH, core.MACRO_PATH, core._MACRO_CACHE, core._KE_FIJO_CACHE = previo


def _texto(v) -> bool:
    if isinstance(v, dict):
        return any(_texto(x) for x in v.values())
    return isinstance(v, str) and len(v.strip()) >= 20


def _id_declarado(casa: Path) -> str | None:
    try:
        x = _libre.leer(casa / "research" / "equipo.yaml").get("id")
    except _libre.ErrorEntrega:
        return None
    return x if isinstance(x, str) and len(x) <= 60 else None


def _problemas_notas(carpeta: Path, ronda: dict, resumen: dict | None) -> list[str]:
    con_formato, notas = ronda.get("formato_notas") is not None, carpeta / "notas.md"
    if not notas.exists():
        return ["falta notas.md: copia tools/consenso/notas_base.md junto al modelo y llena sus secciones" if con_formato
                else "falta notas.md (tesis, supuestos, cómo se fijó el Ke, riesgos)"]
    return _notas.problemas(notas, resumen, ronda["formato_notas"]) if con_formato else []


def verificar(ronda_id: str, casa: Path = REPO_ROOT, origen: Path = REPO_ROOT, emisoras: list[str] | None = None) -> dict:
    """Comprueba, por emisora de la ronda, que el modelo de la casa conserva los datos comunes, corre con el motor
    y trae su razonamiento. Devuelve {ticker: {estado, problemas, resumen}}; estado: ok | con_problemas | sin_modelo."""
    ronda, out = cargar_ronda(ronda_id, origen), {}
    comunes = ronda.get("calificaciones")
    with entorno_de(casa):
        cfg = {} if _libre.es_libre(ronda) and comunes else core.load_config()
        equipo_id = _id_declarado(casa) if _libre.es_libre(ronda) else None
        for em in ronda["emisoras"]:
            t = em["ticker"]
            if emisoras and t not in emisoras:
                continue
            ruta, base_p = ruta_trabajo(casa, em, ronda), archivo_paquete(ronda, t)
            if not ruta.exists():
                out[t] = {"estado": "sin_modelo", "problemas": [], "resumen": None}
                continue
            problemas, resumen = [], None
            if _libre.es_libre(ronda):
                if not base_p.exists():
                    out[t] = {"estado": "con_problemas", "problemas": ["el paquete de la ronda no tiene ficha.yaml"], "resumen": None}
                    continue
                if not all(_libre.dentro(casa, ruta.parent / x) for x in ("entrega.yaml", "notas.md", "modelo")):
                    out[t] = {"estado": "con_problemas", "problemas": ["la entrega no puede traer enlaces a otros archivos o carpetas: copia los archivos"], "resumen": None}
                    continue
                problemas, resumen = _libre.revisar_entrega(ruta, ronda, core.load_yaml(base_p), comunes or cfg["calificaciones"], equipo_id)
                problemas += _problemas_notas(ruta.parent, ronda, resumen)
                out[t] = {"estado": "con_problemas" if problemas else "ok", "problemas": problemas, "resumen": resumen}
                continue
            try:
                modelo = core.load_yaml(ruta)
                if not isinstance(modelo, dict) or any(not isinstance(modelo.get(k) or {}, dict) for k in ("meta", "market", "historical", "assumptions", "valuation")):
                    raise ValueError("no tiene la estructura del modelo base")
            except (yaml.YAMLError, ModelError, ValueError, UnicodeDecodeError) as e:
                out[t] = {"estado": "con_problemas", "problemas": [f"modelo.yaml no se puede leer: {' '.join(str(e).split())[:300]}"], "resumen": None}
                continue
            if not base_p.exists():
                problemas.append("el paquete de la ronda no tiene modelo_base.yaml")
            else:
                comparar = pendientes_propios if datos_propios(ronda) else diferencias_datos
                problemas += comparar(core.load_yaml(base_p), modelo)
            if datos_propios(ronda):
                fuentes = ruta.parent / "fuentes.md"
                if not fuentes.exists() or "http" not in fuentes.read_text(encoding="utf-8"):
                    problemas.append("falta fuentes.md con el documento y la dirección de donde sale cada cifra")
            if comunes and any(cfg["calificaciones"].get(k) != v for k, v in comunes.items()):
                problemas.append("research/config.yaml: los umbrales de recomendación difieren de los comunes de la ronda")
            try:
                res = run_model(modelo)
                resumen = res.summary
            except ModelError as e:
                problemas.append(f"el modelo no corre: {e}")
            if not _texto((modelo.get("assumptions") or {}).get("rationale")):
                problemas.append("assumptions.rationale: falta el razonamiento de los supuestos")
            if not _texto((modelo.get("valuation") or {}).get("rationale")):
                problemas.append("valuation.rationale: falta el razonamiento de la valuación")
            problemas += _problemas_notas(ruta.parent, ronda, resumen)
            out[t] = {"estado": "con_problemas" if problemas else "ok", "problemas": problemas, "resumen": resumen}
    return out


# --------------------------------------------------------------------------- participante: enviar

def enviar(ronda_id: str, casa: Path = REPO_ROOT, origen: Path = REPO_ROOT, emisoras: list[str] | None = None) -> tuple[dict, Path, dict]:
    """Arma el envío v1 de la casa para la ronda con las emisoras que pasan la verificación."""
    ronda, equipo = cargar_ronda(ronda_id, origen), _equipo(casa)
    if not equipo.get("id") or equipo["id"] == ID_PLANTILLA:
        raise ErrorConsenso("research/equipo.yaml: pon la identidad de tu casa (id único, nombre, herramienta, modelo de IA)")
    ver = verificar(ronda_id, casa, origen, emisoras)
    malas = {t: v["problemas"] for t, v in ver.items() if v["estado"] == "con_problemas"}
    if malas:
        raise ErrorConsenso("Hay modelos con problemas; corrígelos o exclúyelos con --emisoras:\n" + "\n".join(
            f"  {t}: {p}" for t, ps in malas.items() for p in ps))
    buenas = {t: v for t, v in ver.items() if v["estado"] == "ok"}
    if not buenas:
        raise ErrorConsenso("Ningún modelo de la ronda está listo (corre `bajar` y completa al menos una emisora)")
    series = {em["ticker"]: {"estado": "cubierta",
                             "serie": (core.load_yaml(archivo_paquete(ronda, em["ticker"]) if _libre.es_libre(ronda)
                                                      else ruta_modelo(casa, em, ronda["id"])).get("meta") or {}).get("serie")}
              for em in ronda["emisoras"] if em["ticker"] in buenas}
    macro_p = casa / "research" / "macro" / "supuestos_macro.yaml"
    macro = yaml.safe_load(macro_p.read_text(encoding="utf-8")) if macro_p.exists() else None
    env = _envio.construir_envio(
        [v["resumen"] for v in buenas.values()], equipo, ronda["fecha_corte"], universo=series, macro=macro,
        version_motor=_envio.hash_files(casa / "tools" / "modelo", ("*.py",)),
        version_prompts=_envio.hash_files(casa, _envio.PROMPT_GLOBS), commit=_envio.git_commit(casa),
        hash_insumos=f"{ronda['id']}:{huella_ronda(ronda)}")
    errs = _envio.validar_envio(env)
    if errs:
        raise ErrorConsenso("Envío no válido:\n  " + "\n  ".join(errs[:20]))
    destino = casa / "research" / "envios" / "rondas" / ronda["id"]
    destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / f"{env['id']}.json"
    ruta.write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return env, ruta, ver


def ultimo_envio(casa: Path, ronda: dict) -> tuple[dict, Path] | None:
    carpeta = casa / "research" / "envios" / "rondas" / ronda["id"]
    envs = []
    for p in carpeta.glob("*.json"):
        e = json.loads(p.read_text(encoding="utf-8"))
        envs.append((e["corrida"].get("generado") or "", e, p))
    if not envs:
        return None
    _, e, p = max(envs, key=lambda x: x[0])
    return e, p


# --------------------------------------------------------------------------- comprobación del envío (revisar)

DEL_UNIVERSO = ("serie", "isin", "subsector")     # campos del envío que no salen de la entrega


def _iguales(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_iguales(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_iguales, a, b))
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-6 * max(1.0, abs(a))
    return a == b


def _para_enviar(resumen: dict) -> dict:
    return {k: x for k, x in json.loads(json.dumps(_envio.emisora_desde_resumen(resumen), default=str)).items() if k not in DEL_UNIVERSO}


def al_dia(resumen: dict, enviada: dict) -> bool:
    """Ronda de modelo libre: ¿lo enviado es lo que hoy dice la entrega?"""
    return _iguales(_para_enviar(resumen), {k: x for k, x in enviada.items() if k not in DEL_UNIVERSO})


def convertir(ronda_id: str, ticker: str, casa: Path = REPO_ROOT, origen: Path = REPO_ROOT) -> str:
    """Motor estándar, opcional, en una ronda de modelo libre. La primera vez deja `modelo/modelo.yaml` con los hechos; ya lleno, lo corre y
    pasa sus resultados a `entrega.yaml`."""
    ronda = cargar_ronda(ronda_id, origen)
    em = next((e for e in ronda["emisoras"] if e["ticker"] == ticker), None)
    if em is None or not _libre.es_libre(ronda):
        raise ErrorConsenso(f"{ticker} no es de {ronda_id}, o la ronda no es de modelo libre")
    if contenido_base(ronda, ticker) is None:
        raise ErrorConsenso(f"{ticker}: el paquete aún no está publicado")
    ficha, entrega = core.load_yaml(archivo_paquete(ronda, ticker)), ruta_trabajo(casa, em, ronda)
    if not entrega.exists():
        raise ErrorConsenso(f"primero: python -m tools.consenso bajar {ronda_id} --emisoras {ticker}")
    ruta = entrega.parent / "modelo" / "modelo.yaml"
    if not ruta.exists():
        ruta.parent.mkdir(exist_ok=True)
        ruta.write_text(_libre.modelo_estandar(ronda, ficha), encoding="utf-8")
        return f"Modelo del motor estándar en {ruta.relative_to(casa)}, con los supuestos en null. Llénalo y vuelve a correr este comando."
    try:
        m = core.load_yaml(ruta)
        cambios = [k for k in ("historical",) if m.get(k) != ficha[k]] + [
            f"market.{k}" for k, v in ficha["market"].items() if (m.get("market") or {}).get(k) != v]
        if cambios:
            raise ErrorConsenso(f"{ruta.relative_to(casa)}: cambió respecto de la ficha: {', '.join(cambios)}")
        with entorno_de(casa):
            res = run_model(m)
            fx = None
            if ficha["meta"]["currency"] != ficha["market"].get("price_currency", "MXN"):
                fx = core.fx_rates(m["meta"], m["market"], m["valuation"], [])[0]
        previa = _libre.leer(entrega)
        nueva = _libre.desde_motor(res, m, ficha, ronda, previa, fx)
    except (ModelError, _libre.ErrorEntrega, yaml.YAMLError) as e:
        raise ErrorConsenso(f"{ruta.relative_to(casa)}: {e}") from None
    entrega.write_text(_libre.texto_entrega(nueva, f"# {ticker} - ENTREGA DE LA RONDA {ronda_id}, armada con modelo/modelo.yaml. `convertir` reemplaza `estimados` y `valuacion`.\n"),
                       encoding="utf-8")
    return "\n".join([f"{entrega.relative_to(casa)} quedó con los resultados del motor. Completa `enfoque` y la explicación de cada método.",
                      *[f"  AVISO: {x}" for x in _libre.reemplazos(previa, nueva)], *[f"  ALERTA del motor: {x}" for x in res.warnings]])


def revisar(casa: Path, ronda_id: str, origen: Path = REPO_ROOT) -> dict:
    """Valida el envío de una casa: huella de la ronda, datos comunes intactos y PO reproducible con el motor del
    organizador. Devuelve {equipo, envio, aceptadas: [tickers], rechazadas: {ticker: [motivos]}, avisos: [...]}."""
    ronda = cargar_ronda(ronda_id, origen)
    ult = ultimo_envio(casa, ronda)
    if ult is None:
        return {"equipo": None, "envio": None, "aceptadas": [], "rechazadas": {}, "avisos": ["la casa no tiene envío para la ronda"]}
    env, ruta = ult
    avisos, rechazadas, aceptadas = [], {}, []
    errs = _envio.validar_envio(env)
    try:
        json.dumps(env, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except ValueError:
        errs = [*errs, "trae cifras que no son números o caracteres que no son válidos"]
    if errs:
        eq = env.get("equipo")
        return {"equipo": eq if isinstance(eq, dict) and isinstance(eq.get("id"), str) else None, "envio": str(env.get("id"))[:100], "invalido": True, "aceptadas": [], "rechazadas": {},
                "avisos": ["el envío no cumple el esquema v1: " + "; ".join(errs[:5])]}
    esperado = f"{ronda['id']}:{huella_ronda(ronda)}"
    if env["corrida"].get("hash_paquete_insumos") != esperado:
        avisos.append(f"huella del paquete distinta (envío {env['corrida'].get('hash_paquete_insumos')}, ronda {esperado})")
    if env["corrida"]["fecha_corte"] != ronda["fecha_corte"]:
        avisos.append("la fecha de corte del envío no es la de la ronda")
    if not _libre.es_libre(ronda) and env["corrida"].get("version_motor") != _envio.hash_files(origen / "tools" / "modelo", ("*.py",)):
        avisos.append("la casa usó otra versión del motor; se reproduce con el motor de la ronda")
    if not env["equipo"].get("modelo_llm"):
        avisos.append("la casa no declaró su modelo de IA (equipo.modelo_llm)")
    tickers = [e["ticker"] for e in env["emisoras"]]
    ver = verificar(ronda_id, casa, origen, tickers)
    for e in env["emisoras"]:
        t, v = e["ticker"], ver.get(e["ticker"])
        if v is None or v["estado"] == "sin_modelo":
            rechazadas[t] = ["la emisora no es de la ronda o la casa no entregó el modelo"]
            continue
        motivos = list(v["problemas"])
        if _libre.es_libre(ronda) and v["resumen"] is not None:
            avisos += [f"{t}: {x}" for x in v["resumen"]["warnings"]]
            calculada = _para_enviar(v["resumen"])
            if not al_dia(v["resumen"], e):
                motivos.append("lo enviado no es lo que hoy dice entrega.yaml: corre enviar otra vez")
            e.update(calculada)
        if v["resumen"] is not None:
            po = v["resumen"]["target_price"]
            if abs(po - e["target_price"]) > TOLERANCIA_PO * max(1.0, abs(po)):
                motivos.append(f"el PO enviado ({e['target_price']:.2f}) no se reproduce con el modelo ({po:.2f})")
            if v["resumen"]["rating"] != e["rating"]:
                motivos.append(f"la recomendación enviada ({e['rating']}) no coincide con la del modelo ({v['resumen']['rating']})")
        if motivos:
            rechazadas[t] = motivos
        else:
            aceptadas.append(t)
    return {"equipo": env["equipo"], "envio": env["id"], "enviado": env["corrida"].get("generado"), "archivo": str(ruta),
            "aceptadas": aceptadas, "rechazadas": rechazadas, "avisos": avisos,
            "emisoras": {e["ticker"]: e for e in env["emisoras"]}}
