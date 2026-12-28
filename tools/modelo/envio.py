"""Paquete de envío de pronósticos (esquema v1) y archivo local de fotos con fecha.

Diseño en docs/arquitectura_consenso.md. Reglas:
- Solo se envía cobertura aprobada (estado `cubierta` en research/universo.yaml).
- El id del envío es determinístico (equipo + fecha de corte + hash de contenido): reexportar sin cambios no duplica.
- Los JSON en research/envios/ son la fuente de verdad (se versionan en git); el SQLite es derivado y se
  reconstruye con `python -m tools.modelo fotos --reconstruir`. Las tablas solo admiten INSERT.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import subprocess
from pathlib import Path

import yaml

from .core import REPO_ROOT, ModelError

SCHEMA_PATH = Path(__file__).parent / "esquemas" / "envio_v1.schema.json"
ENVIOS_DIR = REPO_ROOT / "research" / "envios"
DB_PATH = ENVIOS_DIR / "fotos.sqlite"
RATING_SCORE = {"COMPRA": 1, "MANTENER": 0, "VENTA": -1}
MULTIPLE_KEYS = ("pe_ntm", "pe_at_target", "ev_ebitda_ntm", "pbv_current", "pbv_at_target", "p_ffo_ntm",
                 "affo_yield_ntm", "implied_cap_rate", "ltv_last", "net_debt_ebitda_last", "roe_next",
                 "sustainable_roe", "eps_cagr_5y", "revenue_cagr_5y", "dpu_cagr_5y")
# Instrucciones que definen el comportamiento del equipo (para version_prompts)
PROMPT_GLOBS = (".claude/agents/*.md", "docs/*.md", "CLAUDE.md", "AGENTS.md", "templates/*.md")


class EnvioError(ValueError):
    pass


def _json_default(o):
    if isinstance(o, (dt.date, dt.datetime)):
        return o.isoformat()
    raise TypeError(f"No serializable: {type(o)}")


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=_json_default)


def hash_files(root: Path, globs) -> str:
    h = hashlib.sha256()
    for g in globs:
        for p in sorted(root.glob(g)):
            if p.is_file():
                h.update(str(p.relative_to(root)).encode())
                h.update(p.read_bytes())
    return h.hexdigest()[:12]


def git_commit(root: Path) -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                              check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def emisora_desde_resumen(r: dict, uni: dict | None = None) -> dict:
    """Convierte output/resumen.json del motor al registro de emisora del esquema v1."""
    uni = uni or {}
    est = []
    for year, metrics in sorted((r.get("estimates") or {}).items()):
        for k, v in sorted(metrics.items()):
            if isinstance(v, (int, float)) and v == v:  # descarta NaN
                est.append({"fiscal_year": int(year), "metric": k, "value": float(v)})
    rec = {
        "ticker": r["ticker"], "serie": uni.get("serie"), "isin": uni.get("isin"), "name": r.get("name", r["ticker"]),
        "sector": r.get("sector"), "subsector": uni.get("subsector"), "model_type": r["model_type"],
        "analyst": r.get("analyst"), "currency": r["currency"], "price_currency": r["price_currency"],
        "units": r["units"], "last_update": str(r["last_update"]), "price": r["price"],
        "price_date": str(r["price_date"]), "fair_value_today": r.get("fair_value_today"),
        "target_price": r["target_price"], "target_date": str(r["target_date"]), "rating": r["rating"],
        "rating_score": RATING_SCORE.get(r["rating"]), "upside": r["upside"],
        "dividend_yield_ntm": r.get("dividend_yield_ntm"), "expected_total_return": r["expected_total_return"],
        "cost_of_equity": r["cost_of_equity"], "wacc": r.get("wacc"), "terminal_growth": r["terminal_growth"],
        "market_cap": r.get("market_cap"), "target_by_method": r.get("target_by_method", {}),
        "weights": r.get("weights", {}), "multiples": {k: r[k] for k in MULTIPLE_KEYS if k in r},
        "estimates": est, "warnings": list(r.get("warnings") or []),
        **{k: r[k] for k in ("country", "fiscal_year_end_month") if r.get(k) is not None},   # solo si no es México / diciembre
    }
    return rec


def construir_envio(resumenes: list[dict], equipo: dict, fecha_corte: str, *, universo: dict | None = None,
                    macro: dict | None = None, vistas: dict | None = None, version_motor: str = "",
                    version_prompts: str = "", commit: str | None = None,
                    generado: str | None = None, hash_insumos: str | None = None) -> dict:
    """Arma el envío. `universo` = {ticker: entrada de universo.yaml}; si se da, solo entra lo `cubierta`."""
    emisoras, excluidas = [], []
    for r in sorted(resumenes, key=lambda x: x["ticker"]):
        u = (universo or {}).get(r["ticker"])
        if universo is not None and (u is None or u.get("estado") != "cubierta"):
            estado = "no está en universo.yaml" if u is None else f"estado {u.get('estado')}"
            excluidas.append({"ticker": r["ticker"], "motivo": f"sin cobertura aprobada ({estado})"})
            continue
        emisoras.append(emisora_desde_resumen(r, u))
    eq = {k: equipo.get(k) for k in ("id", "nombre", "persona", "operador", "harness", "proveedor_llm",
                                     "modelo_llm", "modelos_por_rol") if k in equipo}
    corrida = {"fecha_corte": fecha_corte, "commit": commit, "version_motor": version_motor,
               "version_prompts": version_prompts,
               "hash_macro": hashlib.sha256(_canon(macro).encode()).hexdigest()[:12] if macro else None,
               "hash_paquete_insumos": hash_insumos}   # paquete de datos común de la ronda (tools/consenso)
    # El hash de contenido excluye la hora de generación y el commit: mismo contenido => mismo id
    contenido = {"equipo": eq, "corrida": corrida | {"commit": None}, "emisoras": emisoras, "macro": macro,
                 "vistas": vistas}
    h = hashlib.sha256(_canon(contenido).encode()).hexdigest()[:12]
    corrida["generado"] = generado or dt.datetime.now().isoformat(timespec="seconds")
    env = {"schema_version": "1.0", "id": f"{eq['id']}_{fecha_corte}_{h}", "equipo": eq, "corrida": corrida,
           "macro": macro, "vistas_sectoriales": vistas, "emisoras": emisoras, "excluidas": excluidas}
    return json.loads(_canon(env))  # normaliza fechas a texto


def validar_envio(env: dict) -> list[str]:
    import jsonschema

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    v = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errs = [f"{'/'.join(map(str, e.absolute_path)) or '(raíz)'}: {e.message}" for e in v.iter_errors(env)]
    tickers = [e["ticker"] for e in env.get("emisoras", [])]
    if len(tickers) != len(set(tickers)):
        errs.append("emisoras: ticker duplicado")
    for e in env.get("emisoras", []):
        if RATING_SCORE.get(e.get("rating")) != e.get("rating_score"):
            errs.append(f"{e.get('ticker')}: rating_score no corresponde al rating")
    return errs


# --------------------------------------------------------------------------- archivo de fotos (SQLite)

DDL = """
CREATE TABLE IF NOT EXISTS envios (
  id TEXT PRIMARY KEY, schema_version TEXT NOT NULL, equipo_id TEXT NOT NULL, fecha_corte TEXT NOT NULL,
  generado TEXT NOT NULL, commit_sha TEXT, version_motor TEXT, version_prompts TEXT, hash_macro TEXT,
  proveedor_llm TEXT, modelo_llm TEXT, harness TEXT, cargado TEXT NOT NULL, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recomendaciones (
  envio_id TEXT NOT NULL REFERENCES envios(id), ticker TEXT NOT NULL, sector TEXT, model_type TEXT,
  rating TEXT NOT NULL, rating_score INTEGER NOT NULL, price REAL, price_currency TEXT, price_date TEXT,
  target_price REAL NOT NULL, target_date TEXT, upside REAL, dividend_yield_ntm REAL,
  expected_total_return REAL, fair_value_today REAL, cost_of_equity REAL, wacc REAL, terminal_growth REAL,
  market_cap REAL, last_update TEXT, PRIMARY KEY (envio_id, ticker));
CREATE TABLE IF NOT EXISTS estimaciones (
  envio_id TEXT NOT NULL REFERENCES envios(id), ticker TEXT NOT NULL, fiscal_year INTEGER NOT NULL,
  metric TEXT NOT NULL, value REAL NOT NULL, currency TEXT, units TEXT,
  PRIMARY KEY (envio_id, ticker, fiscal_year, metric));
CREATE TRIGGER IF NOT EXISTS envios_sin_update BEFORE UPDATE ON envios
  BEGIN SELECT RAISE(ABORT, 'append-only: no se modifican envíos'); END;
CREATE TRIGGER IF NOT EXISTS envios_sin_delete BEFORE DELETE ON envios
  BEGIN SELECT RAISE(ABORT, 'append-only: no se borran envíos'); END;
CREATE TRIGGER IF NOT EXISTS recom_sin_update BEFORE UPDATE ON recomendaciones
  BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS recom_sin_delete BEFORE DELETE ON recomendaciones
  BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS est_sin_update BEFORE UPDATE ON estimaciones
  BEGIN SELECT RAISE(ABORT, 'append-only'); END;
CREATE TRIGGER IF NOT EXISTS est_sin_delete BEFORE DELETE ON estimaciones
  BEGIN SELECT RAISE(ABORT, 'append-only'); END;
-- Último envío de cada equipo (para consenso "hoy"; para consenso a una fecha, filtrar fecha_corte <= X)
CREATE VIEW IF NOT EXISTS ultimo_envio AS
  SELECT e.* FROM envios e WHERE e.id = (SELECT e2.id FROM envios e2 WHERE e2.equipo_id = e.equipo_id
    ORDER BY e2.fecha_corte DESC, e2.generado DESC LIMIT 1);
CREATE VIEW IF NOT EXISTS consenso_actual AS
  SELECT r.ticker, COUNT(*) AS n_equipos, SUM(r.rating_score = 1) AS n_compra, SUM(r.rating_score = 0) AS n_mantener,
         SUM(r.rating_score = -1) AS n_venta, AVG(r.rating_score) AS rating_promedio,
         AVG(r.target_price) AS po_promedio, MIN(r.target_price) AS po_min, MAX(r.target_price) AS po_max,
         AVG(r.expected_total_return) AS rend_total_promedio
  FROM recomendaciones r JOIN ultimo_envio u ON u.id = r.envio_id GROUP BY r.ticker;
"""


def conectar(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.executescript(DDL)
    return con


def guardar_foto(env: dict, db_path: Path = DB_PATH) -> bool:
    """Agrega el envío al archivo de fotos. Devuelve False si ya existía (idempotente). Valida antes."""
    errs = validar_envio(env)
    if errs:
        raise EnvioError("Envío no válido:\n  " + "\n  ".join(errs[:20]))
    con = conectar(db_path)
    try:
        if con.execute("SELECT 1 FROM envios WHERE id = ?", (env["id"],)).fetchone():
            return False
        eq, c = env["equipo"], env["corrida"]
        with con:
            con.execute("INSERT INTO envios VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (env["id"], env["schema_version"], eq["id"], c["fecha_corte"], c["generado"], c.get("commit"),
                         c.get("version_motor"), c.get("version_prompts"), c.get("hash_macro"),
                         eq.get("proveedor_llm"), eq.get("modelo_llm"), eq.get("harness"),
                         dt.datetime.now().isoformat(timespec="seconds"), _canon(env)))
            for e in env["emisoras"]:
                con.execute("INSERT INTO recomendaciones VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (env["id"], e["ticker"], e["sector"], e["model_type"], e["rating"], e["rating_score"],
                             e["price"], e["price_currency"], e["price_date"], e["target_price"], e["target_date"],
                             e["upside"], e.get("dividend_yield_ntm"), e["expected_total_return"],
                             e.get("fair_value_today"), e["cost_of_equity"], e.get("wacc"), e["terminal_growth"],
                             e.get("market_cap"), e["last_update"]))
                con.executemany("INSERT INTO estimaciones VALUES (?,?,?,?,?,?,?)",
                                [(env["id"], e["ticker"], x["fiscal_year"], x["metric"], x["value"], e["currency"],
                                  e["units"]) for x in e["estimates"]])
        return True
    finally:
        con.close()


def reconstruir_fotos(envios_dir: Path = ENVIOS_DIR, db_path: Path = DB_PATH) -> int:
    """Reconstruye el SQLite desde los JSON (fuente de verdad)."""
    if db_path.exists():
        db_path.unlink()
    n = 0
    for p in sorted(envios_dir.glob("*.json")):
        n += guardar_foto(json.loads(p.read_text(encoding="utf-8")), db_path)
    return n


# --------------------------------------------------------------------------- armado desde el repo

def _universo_por_ticker(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = {}
    for sec in (data.get("sectores") or {}).values():
        for e in sec.get("emisoras") or []:
            if e["ticker"] in out:
                raise ModelError(f"universo.yaml: la clave {e['ticker']!r} está repetida; usa un sufijo para la de otro mercado (p. ej. GAP.US)")
            out[e["ticker"]] = e
    return out


def exportar(fecha_corte: str | None = None, root: Path = REPO_ROOT, out_dir: Path | None = None,
             db_path: Path | None = None) -> tuple[dict, Path, bool]:
    research = root / "research"
    equipo_path = research / "equipo.yaml"
    if not equipo_path.exists():
        raise EnvioError("Falta research/equipo.yaml (identidad del equipo)")
    equipo = yaml.safe_load(equipo_path.read_text(encoding="utf-8"))
    resumenes = [json.loads(p.read_text(encoding="utf-8"))
                 for p in sorted((research / "cobertura").glob("*/*/output/resumen.json"))]
    macro_p, vistas_p = research / "macro" / "supuestos_macro.yaml", research / "estrategia" / "vistas_sectoriales.yaml"
    macro = yaml.safe_load(macro_p.read_text(encoding="utf-8")) if macro_p.exists() else None
    vistas = yaml.safe_load(vistas_p.read_text(encoding="utf-8")) if vistas_p.exists() else None
    if vistas and vistas.get("estado") in (None, "sin_inicializar"):
        vistas = None
    env = construir_envio(
        resumenes, equipo, fecha_corte or dt.date.today().isoformat(),
        universo=_universo_por_ticker(research / "universo.yaml"), macro=macro, vistas=vistas,
        version_motor=hash_files(Path(__file__).parent, ("*.py",)),
        version_prompts=hash_files(root, PROMPT_GLOBS), commit=git_commit(root))
    errs = validar_envio(env)
    if errs:
        raise EnvioError("Envío no válido:\n  " + "\n  ".join(errs[:20]))
    out_dir = out_dir or (research / "envios")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{env['id']}.json"
    nuevo = guardar_foto(env, db_path or out_dir / "fotos.sqlite")
    if not path.exists():
        path.write_text(json.dumps(env, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return env, path, nuevo
