"""Base de datos SQLite de la casa (consolidado de solo lectura).

La fuente oficial sigue siendo el repositorio: `modelo.yaml` / `output/resumen.json` (motor) y
`financieros.yaml` aprobados por el Head. Esta base se REGENERA desde ahí; no se edita a mano.

Tablas vigentes (se reconstruyen en cada corrida):
    emisoras, metricas, cifras, valuacion, valuacion_metodos, estados, reportes, montecarlo (+ _hist, _motores),
    notas, sin_cobertura, meta
Historial ANUAL y de valuación (oficial): los envíos de consenso (research/envios/*.json, `python -m
    tools.modelo exportar`). Se importan en cada corrida a envios, envios_recomendaciones y envios_estimados;
    no hay otra copia del historial de PO, recomendación ni estimados anuales.
Historial TRIMESTRAL (solo se agrega): fotos, fotos_cifras (únicamente frecuencia trimestral, que los envíos v1
    no llevan). Respaldo en research/base/historial/*.csv (versionable); si la base se pierde, se recarga de ahí.

    python -m tools.dashboard construir-db
    python -m tools.dashboard foto --motivo "Aprobación de ..."
"""
from __future__ import annotations

import csv
import datetime as dt
import sqlite3
from pathlib import Path

from . import METRICAS, PERFILES, REPO_ROOT, casa, datos_casa, metricas_de, ratios_de

BASE_DIR = REPO_ROOT / "research" / "base"
DB_PATH = BASE_DIR / "arquimedes.db"
HIST_DIR = BASE_DIR / "historial"

ESQUEMA_VIGENTE = """
DROP VIEW  IF EXISTS v_cifras;
DROP VIEW  IF EXISTS v_tablero;
DROP TABLE IF EXISTS emisoras;
DROP TABLE IF EXISTS metricas;
DROP TABLE IF EXISTS cifras;
DROP TABLE IF EXISTS valuacion;
DROP TABLE IF EXISTS valuacion_metodos;
DROP TABLE IF EXISTS notas;
DROP TABLE IF EXISTS estados;
DROP TABLE IF EXISTS reportes;
DROP TABLE IF EXISTS montecarlo;
DROP TABLE IF EXISTS montecarlo_hist;
DROP TABLE IF EXISTS montecarlo_motores;
DROP TABLE IF EXISTS montecarlo_bandas;
DROP TABLE IF EXISTS multiplos;
DROP TABLE IF EXISTS sin_cobertura;
DROP TABLE IF EXISTS meta;
DROP VIEW  IF EXISTS v_historial_po;
DROP TABLE IF EXISTS envios;
DROP TABLE IF EXISTS envios_recomendaciones;
DROP TABLE IF EXISTS envios_estimados;

CREATE TABLE meta (clave TEXT PRIMARY KEY, valor TEXT);

CREATE TABLE emisoras (
    ticker TEXT PRIMARY KEY,
    nombre TEXT, nombre_corto TEXT, sector TEXT, subsector TEXT,
    tipo_modelo TEXT,            -- corporativo | banco | fibra
    perfil TEXT,                 -- perfil de presentación (p. ej. aseguradora); NULL = el del tipo
    analista TEXT, moneda TEXT, moneda_precio TEXT, unidades TEXT,
    fecha_modelo TEXT, carpeta TEXT,
    trimestral_aprobado INTEGER  -- 1 si su financieros.yaml está aprobado por el Head
);

CREATE TABLE metricas (
    tipo_modelo TEXT,            -- tipo de modelo o perfil de presentación (aseguradora)
    metrica TEXT, etiqueta TEXT, orden INTEGER,
    formula TEXT,                -- solo métricas derivadas
    formato TEXT,                -- NULL = cifra en moneda; pct = ratio (ROIC, ROE, ROA, AFFO/NAV; solo anual)
    PRIMARY KEY (tipo_modelo, metrica)
);

CREATE TABLE cifras (
    ticker TEXT NOT NULL REFERENCES emisoras(ticker),
    frecuencia TEXT NOT NULL,    -- anual | trimestral
    periodo TEXT NOT NULL,       -- 2025A, 2026E, 3T26, 4T26E
    anio INTEGER NOT NULL,
    trimestre INTEGER,           -- 1-4; NULL en anual
    es_estimado INTEGER NOT NULL,-- 0 reportado, 1 estimado de la casa
    metrica TEXT NOT NULL,
    valor REAL,                  -- NULL = sin dato ([DATO PENDIENTE] o no aplica; ver notas)
    moneda TEXT, unidades TEXT,
    origen TEXT,                 -- motor | financieros | derivada
    fuente TEXT,
    PRIMARY KEY (ticker, frecuencia, periodo, metrica)
);
CREATE INDEX ix_cifras_metrica ON cifras (metrica, frecuencia, anio, trimestre);

CREATE TABLE valuacion (
    ticker TEXT PRIMARY KEY REFERENCES emisoras(ticker),
    fecha_modelo TEXT, recomendacion TEXT,
    precio REAL, fecha_precio TEXT, precio_objetivo REAL, fecha_objetivo TEXT,
    potencial REAL, rend_dividendo_ntm REAL, rend_total_esperado REAL,
    costo_capital REAL, wacc REAL, g_terminal REAL, valor_mercado REAL,
    pu_ntm REAL, ve_ebitda_ntm REAL, pvl REAL, roe_siguiente REAL,
    p_ffo_ntm REAL, rend_affo_ntm REAL, ltv REAL, deuda_neta_ebitda REAL,
    cagr_upa_5a REAL,            -- CAGR de la UPA del primer año estimado al quinto siguiente (NULL si algún extremo no es positivo)
    cagr_upa_periodo TEXT,       -- periodo de ese CAGR, p. ej. 2026E-2031E
    conviccion TEXT              -- del reporte aprobado más reciente (NULL si no la declara)
);

CREATE TABLE valuacion_metodos (
    ticker TEXT, metodo TEXT, precio_objetivo REAL, peso REAL,
    etiqueta TEXT,               -- nombre a mostrar (el reporte puede renombrar un método: etiquetas_metodos)
    PRIMARY KEY (ticker, metodo)
);

CREATE TABLE notas (
    ticker TEXT, frecuencia TEXT, clave TEXT, texto TEXT   -- supuestos, notas y fuentes por periodo
);

CREATE TABLE estados (
    ticker TEXT NOT NULL REFERENCES emisoras(ticker),
    estado TEXT NOT NULL,        -- balance | flujo (el P&L está en cifras)
    orden INTEGER NOT NULL, concepto TEXT NOT NULL,
    formato TEXT,                -- num | pct | x | ps | seccion (título de sección, sin valores)
    negrita INTEGER, sangria INTEGER,
    periodo TEXT,                -- 2025A, 2026E; NULL en secciones
    valor REAL,
    PRIMARY KEY (ticker, estado, orden, periodo)
);

CREATE TABLE reportes (
    ticker TEXT NOT NULL REFERENCES emisoras(ticker),
    fecha TEXT NOT NULL, tipo TEXT, tipo_nombre TEXT, titulo TEXT,
    recomendacion TEXT, precio_objetivo REAL,
    archivo TEXT NOT NULL,       -- PDF publicado (ruta en el repositorio)
    PRIMARY KEY (ticker, archivo)
);

-- Simulación Montecarlo del PO (tools/modelo/montecarlo.py -> output/montecarlo.json)
CREATE TABLE montecarlo (
    ticker TEXT PRIMARY KEY REFERENCES emisoras(ticker),
    simulaciones INTEGER, descartadas INTEGER, semilla INTEGER, generado TEXT,
    precio REAL, po_base REAL, media REAL, desviacion REAL,
    p5 REAL, p10 REAL, p25 REAL, p50 REAL, p75 REAL, p90 REAL, p95 REAL,
    prob_compra REAL, prob_mantener REAL, prob_venta REAL, prob_po_sobre_precio REAL,
    rte_p10 REAL, rte_p50 REAL, rte_p90 REAL,
    compra_min_rendimiento REAL, venta_max_rendimiento REAL, rend_dividendo_ntm REAL,
    hist_desde REAL, hist_ancho REAL
);
CREATE TABLE montecarlo_hist (ticker TEXT, intervalo INTEGER, frecuencia INTEGER, PRIMARY KEY (ticker, intervalo));
CREATE TABLE montecarlo_motores (
    ticker TEXT, orden INTEGER, choque TEXT, etiqueta TEXT,
    correlacion REAL,            -- correlación del choque con el PO simulado
    participacion REAL,          -- correlación² normalizada: qué parte de la variación explica
    PRIMARY KEY (ticker, orden)
);
-- Percentiles por año de las proyecciones simuladas (solo choques operativos; output/montecarlo.json "proyecciones")
CREATE TABLE montecarlo_bandas (
    ticker TEXT, metrica TEXT, periodo TEXT,
    p10 REAL, p25 REAL, p50 REAL, p75 REAL, p90 REAL,
    PRIMARY KEY (ticker, metrica, periodo)
);
-- Múltiplos a precio actual del motor (hoja Ratios por año y NTM del resumen; periodo 'NTM'). En FIBRAs, los cap rates
-- van con clave 'cap_rate' y periodo 'implicito' (NOI NTM / VE a precio actual) u 'objetivo' (valuation.cap_rate del NAV)
CREATE TABLE multiplos (
    ticker TEXT, orden INTEGER, clave TEXT, etiqueta TEXT, formato TEXT, periodo TEXT, valor REAL,
    PRIMARY KEY (ticker, clave, periodo)
);

CREATE TABLE sin_cobertura (ticker TEXT PRIMARY KEY, nombre TEXT, sector TEXT, subsector TEXT);

CREATE VIEW v_cifras AS
    SELECT c.*, m.etiqueta, e.sector, e.tipo_modelo
    FROM cifras c JOIN emisoras e USING (ticker)
    LEFT JOIN metricas m ON m.tipo_modelo = COALESCE(e.perfil, e.tipo_modelo) AND m.metrica = c.metrica;

-- Historial oficial: copia de research/envios/*.json (fuente de verdad en git; aquí solo se lee)
CREATE TABLE envios (
    envio_id TEXT PRIMARY KEY, fecha_corte TEXT NOT NULL, generado TEXT NOT NULL, commit_sha TEXT,
    version_motor TEXT, version_prompts TEXT, hash_macro TEXT, n_emisoras INTEGER, archivo TEXT
);
CREATE TABLE envios_recomendaciones (
    envio_id TEXT NOT NULL REFERENCES envios(envio_id), fecha_corte TEXT NOT NULL, ticker TEXT NOT NULL,
    fecha_modelo TEXT, recomendacion TEXT, precio REAL, moneda_precio TEXT, fecha_precio TEXT,
    precio_objetivo REAL, fecha_objetivo TEXT, potencial REAL, rend_total_esperado REAL,
    costo_capital REAL, wacc REAL, g_terminal REAL,
    PRIMARY KEY (envio_id, ticker)
);
CREATE TABLE envios_estimados (
    envio_id TEXT NOT NULL REFERENCES envios(envio_id), fecha_corte TEXT NOT NULL, ticker TEXT NOT NULL,
    anio INTEGER NOT NULL, metrica TEXT NOT NULL,   -- nombres del esquema v1: revenue, ebitda, net_income, eps...
    valor REAL, moneda TEXT, unidades TEXT,
    PRIMARY KEY (envio_id, ticker, anio, metrica)
);
CREATE INDEX ix_env_est ON envios_estimados (ticker, metrica, anio);

-- Cambios de recomendación o PO entre envíos consecutivos de cada emisora
CREATE VIEW v_historial_po AS
    SELECT r.ticker, r.fecha_corte, e.generado, r.envio_id, r.recomendacion, r.precio_objetivo, r.precio,
           r.potencial, r.fecha_modelo,
           LAG(r.recomendacion) OVER w AS recomendacion_previa, LAG(r.precio_objetivo) OVER w AS po_previo
    FROM envios_recomendaciones r JOIN envios e USING (envio_id)
    WINDOW w AS (PARTITION BY r.ticker ORDER BY e.generado);

CREATE VIEW v_tablero AS
    SELECT e.ticker, e.nombre_corto, e.sector, v.recomendacion, v.precio, v.precio_objetivo,
           v.potencial, v.rend_total_esperado, v.fecha_modelo, e.moneda_precio
    FROM valuacion v JOIN emisoras e USING (ticker);
"""

ESQUEMA_HISTORIAL = """
CREATE TABLE IF NOT EXISTS fotos (
    foto_id INTEGER PRIMARY KEY,
    fecha_corte TEXT UNIQUE NOT NULL,   -- una foto por día (la última del día reemplaza a la anterior)
    motivo TEXT, creada TEXT
);
CREATE TABLE IF NOT EXISTS fotos_cifras (
    fecha_corte TEXT NOT NULL, ticker TEXT NOT NULL, frecuencia TEXT NOT NULL, periodo TEXT NOT NULL,
    metrica TEXT NOT NULL, es_estimado INTEGER, valor REAL,
    PRIMARY KEY (fecha_corte, ticker, frecuencia, periodo, metrica)
);
-- Migración a historial unificado: la valuación y lo anual viven en los envíos de consenso
DROP TABLE IF EXISTS fotos_valuacion;
"""

COLS_HIST = {
    "fotos": ["fecha_corte", "motivo", "creada"],
    "fotos_cifras": ["fecha_corte", "ticker", "frecuencia", "periodo", "metrica", "es_estimado", "valor"],
}
ENVIOS_DIR = REPO_ROOT / "research" / "envios"


def _info_periodo(p: str, frecuencia: str) -> tuple[int, int | None, int]:
    est = int(p.endswith("E"))
    if frecuencia == "anual":
        return int(p[:4]), None, est
    t, yy = p.rstrip("E").split("T")
    return 2000 + int(yy), int(t), est


def _filas_cifras(e: dict) -> list[tuple]:
    filas = []
    fuente_estimado = f"Estimado {casa()['nombre']}"
    motor = {tuple(x) for x in e.get("_del_motor", [])}
    con_fila = {c for c, _, fila in METRICAS[e["model_type"]] if fila} | {c for c, _ in ratios_de(e["model_type"])}
    for frec in ("anual", "trimestral"):
        b = e[frec]
        for m in e["metricas"]:
            c = m["clave"]
            if m.get("formato") and frec == "trimestral":   # los ratios del motor son solo anuales
                continue
            serie = b["datos"].get(c, {})
            for p in b["periodos"]:
                anio, trim, est = _info_periodo(p, frec)
                v = serie.get(p)
                if m.get("formula"):
                    origen = "derivada"
                elif frec == "anual" and ((c, p) in motor or (v is None and c in con_fila)):
                    origen = "motor"
                else:
                    origen = "financieros"
                if est:
                    fuente = fuente_estimado
                elif origen == "motor":
                    fuente = f"Modelo de la casa ({e['carpeta']}/modelo.yaml; fuentes.md)"
                else:
                    fuente = b["fuentes"].get(p)
                filas.append((e["ticker"], frec, p, anio, trim, est, c, v, e["currency"], e["units"], origen,
                              fuente))
    return filas


def _cargar_vigente(con: sqlite3.Connection, datos: dict) -> None:
    con.executescript(ESQUEMA_VIGENTE)
    con.executemany("INSERT INTO meta VALUES (?, ?)", [
        ("casa", datos["casa"]), ("casa_corta", datos.get("casa_corta") or datos["casa"]), ("generado", datos["generado"]),
        ("fuente", "Generada por tools/dashboard desde modelos y financieros.yaml aprobados. No editar a mano."),
    ])
    for tipo, perfil in [(t, None) for t in METRICAS] + [(pf["tipo"], k) for k, pf in PERFILES.items()]:
        filas = [(c, et, f, None) for c, et, _, f in metricas_de(tipo, perfil)] + \
                [(c, et, None, "pct") for c, et in ratios_de(tipo)]
        con.executemany("INSERT INTO metricas VALUES (?, ?, ?, ?, ?, ?)",
                        [(perfil or tipo, c, et, i, f, fm) for i, (c, et, f, fm) in enumerate(filas, 1)])
    for e in datos["emisoras"]:
        con.execute("INSERT INTO emisoras VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            e["ticker"], e["name"], e["nombre_corto"], e["sector"], e["subsector"], e["model_type"], e["perfil"],
            e["analyst"], e["currency"], e["price_currency"], e["units"], str(e["last_update"]),
            e["carpeta"], int(e["tiene_financieros"])))
        con.executemany("INSERT INTO cifras VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", _filas_cifras(e))
        con.execute("INSERT INTO valuacion VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            e["ticker"], str(e["last_update"]), e["rating"], e["price"], str(e["price_date"]),
            e["target_price"], str(e["target_date"]), e["upside"], e["dividend_yield_ntm"],
            e["expected_total_return"], e["cost_of_equity"], e["wacc"], e["terminal_growth"], e["market_cap"],
            e["pe_ntm"], e["ev_ebitda_ntm"], e["pbv_current"], e["roe_next"], e["p_ffo_ntm"],
            e["affo_yield_ntm"], e["ltv_last"], e["net_debt_ebitda_last"], e.get("eps_cagr_fwd"), e.get("eps_cagr_fwd_periodo"), e.get("conviccion")))
        pesos, etq = e.get("weights") or {}, e.get("etiquetas_metodos") or {}
        con.executemany("INSERT INTO valuacion_metodos VALUES (?,?,?,?,?)",
                        [(e["ticker"], k, v, pesos.get(k), etq.get(k, k))
                         for k, v in (e.get("target_by_method") or {}).items()])
        est_rows = []
        for est, filas in (e.get("estados") or {}).items():
            for i, f in enumerate(filas, 1):
                base = (e["ticker"], est, i, f["concepto"], f["formato"], int(f["negrita"]), f["sangria"])
                est_rows += [base + (p, v) for p, v in f["valores"].items()] if f["formato"] != "seccion" \
                    else [base + (None, None)]
        con.executemany("INSERT INTO estados VALUES (?,?,?,?,?,?,?,?,?)", est_rows)
        con.executemany("INSERT INTO reportes VALUES (?,?,?,?,?,?,?,?)",
                        [(e["ticker"], r["fecha"], r["tipo"], r["tipo_nombre"], r["titulo"], r["recomendacion"],
                          r["precio_objetivo"], r["archivo"]) for r in e.get("reportes") or []])
        mc = e.get("montecarlo")
        if mc:
            pc, pr, rt, um = mc["percentiles"], mc["prob_recomendacion"], mc["rte_percentiles"], mc["umbrales"]
            con.execute("INSERT INTO montecarlo VALUES (" + ",".join("?" * 28) + ")", (
                e["ticker"], mc["simulaciones"], mc["descartadas"], mc["semilla"], mc["generado"], mc["precio"],
                mc["po_base"], mc["media"], mc["desviacion"], *(pc[f"p{q}"] for q in (5, 10, 25, 50, 75, 90, 95)),
                pr["COMPRA"], pr["MANTENER"], pr["VENTA"], mc["prob_po_sobre_precio"], rt["p10"], rt["p50"], rt["p90"],
                um["compra"], um["venta"], mc.get("rend_dividendo_ntm"),
                mc["histograma"]["desde"], mc["histograma"]["ancho"]))
            con.executemany("INSERT INTO montecarlo_hist VALUES (?,?,?)",
                            [(e["ticker"], i, f) for i, f in enumerate(mc["histograma"]["frecuencias"])])
            con.executemany("INSERT INTO montecarlo_motores VALUES (?,?,?,?,?,?)",
                            [(e["ticker"], i, m["choque"], m["etiqueta"], m["correlacion"], m["participacion"])
                             for i, m in enumerate(mc["motores"], 1)])
            con.executemany("INSERT INTO montecarlo_bandas VALUES (?,?,?,?,?,?,?,?)",
                            [(e["ticker"], c, p, *v) for c, ser in (mc.get("bandas") or {}).items()
                             for p, v in ser.items()])
        mu = e.get("multiplos")
        if mu:
            filas_mu = [(e["ticker"], i, f["clave"], f["etiqueta"], f["formato"], p, v)
                        for i, f in enumerate(mu["filas"]) for p, v in [*f["valores"].items(), ("NTM", f["ntm"])]]
            filas_mu += [(e["ticker"], 99, "cap_rate", "Cap rate", "pct", k, v) for k, v in mu["cap_rate"].items()]
            con.executemany("INSERT INTO multiplos VALUES (?,?,?,?,?,?,?)", filas_mu)
        nts = []
        for frec in ("anual", "trimestral"):
            b = e[frec]
            if b.get("supuestos"):
                nts.append((e["ticker"], frec, "supuestos", str(b["supuestos"])))
            nts += [(e["ticker"], frec, f"fuente_{p}", f) for p, f in (b.get("fuentes") or {}).items()]
        nts += [(e["ticker"], None, k, v) for k, v in (e.get("notas") or {}).items()]
        con.executemany("INSERT INTO notas VALUES (?,?,?,?)", nts)
    con.executemany("INSERT INTO sin_cobertura VALUES (?,?,?,?)",
                    [(s["ticker"], s["nombre"], s["sector"], s.get("subsector")) for s in datos["sin_cobertura"]])


def _cargar_envios(con: sqlite3.Connection, envios_dir: Path | None = None) -> int:
    """Importa los envíos de consenso (JSON en git) como historial oficial anual y de valuación."""
    import json

    n = 0
    for p in sorted((envios_dir or ENVIOS_DIR).glob("*.json")):
        env = json.loads(p.read_text(encoding="utf-8"))
        c, eid = env["corrida"], env["id"]
        fc = c["fecha_corte"]
        con.execute("INSERT OR IGNORE INTO envios VALUES (?,?,?,?,?,?,?,?,?)", (
            eid, fc, c["generado"], c.get("commit"), c.get("version_motor"), c.get("version_prompts"),
            c.get("hash_macro"), len(env["emisoras"]), p.name))
        for e in env["emisoras"]:
            con.execute("INSERT OR IGNORE INTO envios_recomendaciones VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                eid, fc, e["ticker"], e.get("last_update"), e["rating"], e.get("price"), e.get("price_currency"),
                e.get("price_date"), e["target_price"], e.get("target_date"), e.get("upside"),
                e.get("expected_total_return"), e.get("cost_of_equity"), e.get("wacc"), e.get("terminal_growth")))
            con.executemany("INSERT OR IGNORE INTO envios_estimados VALUES (?,?,?,?,?,?,?,?)",
                            [(eid, fc, e["ticker"], x["fiscal_year"], x["metric"], x["value"], e.get("currency"),
                              e.get("units")) for x in e.get("estimates") or []])
        n += 1
    return n


def _csv(tabla: str) -> Path:
    return HIST_DIR / f"{tabla}.csv"


def _recargar_historial(con: sqlite3.Connection) -> None:
    """Si la base no tiene historial pero hay CSV, lo recarga (la base es reconstruible)."""
    con.executescript(ESQUEMA_HISTORIAL)
    if con.execute("SELECT COUNT(*) FROM fotos").fetchone()[0]:
        _solo_trimestral(con)
        return
    for tabla, cols in COLS_HIST.items():
        p = _csv(tabla)
        if not p.exists():
            continue
        with open(p, encoding="utf-8", newline="") as fh:
            filas = [[None if x == "" else x for x in (r[c] for c in cols)] for r in csv.DictReader(fh)]
        con.executemany(f"INSERT OR REPLACE INTO {tabla} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                        filas)
    _solo_trimestral(con)


def _solo_trimestral(con: sqlite3.Connection) -> None:
    con.execute("DELETE FROM fotos_cifras WHERE frecuencia <> 'trimestral'")


def _exportar_historial(con: sqlite3.Connection) -> None:
    HIST_DIR.mkdir(parents=True, exist_ok=True)
    orden = {"fotos": "fecha_corte", "fotos_cifras": "fecha_corte, ticker, frecuencia, metrica, periodo"}
    viejo = _csv("fotos_valuacion")  # historial unificado: la valuación vive en research/envios/
    if viejo.exists():
        viejo.unlink()
    for tabla, cols in COLS_HIST.items():
        with open(_csv(tabla), "w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(cols)
            for r in con.execute(f"SELECT {','.join(cols)} FROM {tabla} ORDER BY {orden[tabla]}"):
                w.writerow(["" if x is None else (repr(x) if isinstance(x, float) else x) for x in r])


def construir_db(db_path: Path | None = None, envios_dir: Path | None = None) -> Path:
    db_path = db_path or DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        with con:
            _cargar_vigente(con, datos_casa())
            _cargar_envios(con, envios_dir)
            _recargar_historial(con)
        con.execute("VACUUM")
    finally:
        con.close()
    return db_path


def foto(motivo: str, fecha: str | None = None, db_path: Path | None = None) -> tuple[str, int]:
    """Guarda una foto fechada de las cifras TRIMESTRALES vigentes (reportadas y estimadas). Regresa (fecha, n).

    Lo anual, el PO y la recomendación no se fotografían aquí: su historial oficial son los envíos de consenso
    (`python -m tools.modelo exportar`)."""
    db_path = construir_db(db_path)
    fecha = fecha or dt.date.today().isoformat()
    con = sqlite3.connect(db_path)
    try:
        with con:
            for t in COLS_HIST:
                con.execute(f"DELETE FROM {t} WHERE fecha_corte = ?", (fecha,))
            con.execute("INSERT INTO fotos (fecha_corte, motivo, creada) VALUES (?, ?, ?)",
                        (fecha, motivo, dt.datetime.now().strftime("%Y-%m-%d %H:%M")))
            con.execute("""INSERT INTO fotos_cifras
                           SELECT ?, ticker, frecuencia, periodo, metrica, es_estimado, valor FROM cifras
                           WHERE frecuencia = 'trimestral'""", (fecha,))
            n = con.execute("SELECT COUNT(*) FROM fotos_cifras WHERE fecha_corte = ?", (fecha,)).fetchone()[0]
            if db_path == DB_PATH:
                _exportar_historial(con)
    finally:
        con.close()
    return fecha, n


# --------------------------------------------------------------------------- lectura (la usa la página web)
FUENTE_MODELO = "Modelo de la casa (tools/modelo), output/resumen.json"


def _orden_periodo(frecuencia: str):
    return lambda r: (r["anio"], r["trimestre"] or 0)


def _montecarlo_db(con: sqlite3.Connection, tk: str) -> dict | None:
    r = con.execute("SELECT * FROM montecarlo WHERE ticker=?", (tk,)).fetchone()
    if not r:
        return None
    return {
        "simulaciones": r["simulaciones"], "descartadas": r["descartadas"], "semilla": r["semilla"],
        "generado": r["generado"], "precio": r["precio"], "po_base": r["po_base"],
        "media": r["media"], "desviacion": r["desviacion"],
        "percentiles": {f"p{q}": r[f"p{q}"] for q in (5, 10, 25, 50, 75, 90, 95)},
        "prob_recomendacion": {"COMPRA": r["prob_compra"], "MANTENER": r["prob_mantener"], "VENTA": r["prob_venta"]},
        "prob_po_sobre_precio": r["prob_po_sobre_precio"],
        "rte_percentiles": {"p10": r["rte_p10"], "p50": r["rte_p50"], "p90": r["rte_p90"]},
        "umbrales": {"compra": r["compra_min_rendimiento"], "venta": r["venta_max_rendimiento"]},
        "rend_dividendo_ntm": r["rend_dividendo_ntm"],
        "histograma": {"desde": r["hist_desde"], "ancho": r["hist_ancho"],
                       "frecuencias": [h[0] for h in con.execute(
                           "SELECT frecuencia FROM montecarlo_hist WHERE ticker=? ORDER BY intervalo", (tk,))]},
        "motores": [{"choque": m["choque"], "etiqueta": m["etiqueta"], "correlacion": m["correlacion"],
                     "participacion": m["participacion"]}
                    for m in con.execute("SELECT * FROM montecarlo_motores WHERE ticker=? ORDER BY orden", (tk,))],
        "bandas": _bandas_db(con, tk),
    }


def _multiplos_db(con: sqlite3.Connection, tk: str) -> dict | None:
    filas: dict[str, dict] = {}
    cap: dict[str, float] = {}
    periodos: list[str] = []
    for m in con.execute("SELECT * FROM multiplos WHERE ticker=? ORDER BY orden, periodo", (tk,)):
        if m["clave"] == "cap_rate":
            if m["valor"] is not None:
                cap[m["periodo"]] = m["valor"]
            continue
        f = filas.setdefault(m["clave"], {"clave": m["clave"], "etiqueta": m["etiqueta"], "formato": m["formato"],
                                          "valores": {}, "ntm": None})
        if m["periodo"] == "NTM":
            f["ntm"] = m["valor"]
        else:
            f["valores"][m["periodo"]] = m["valor"]
            if m["periodo"] not in periodos:
                periodos.append(m["periodo"])
    if not filas and not cap:
        return None
    periodos.sort(key=lambda p: (p[:4], p[4:]))
    return {"periodos": periodos, "filas": list(filas.values()), "cap_rate": cap}


def _bandas_db(con: sqlite3.Connection, tk: str) -> dict:
    out: dict[str, dict[str, list]] = {}
    for b in con.execute("SELECT * FROM montecarlo_bandas WHERE ticker=? ORDER BY metrica, periodo", (tk,)):
        out.setdefault(b["metrica"], {})[b["periodo"]] = [b["p10"], b["p25"], b["p50"], b["p75"], b["p90"]]
    return out


def _estados_db(con: sqlite3.Connection, tk: str) -> dict:
    out: dict[str, list] = {}
    filas: dict[tuple, dict] = {}
    for r in con.execute("SELECT * FROM estados WHERE ticker=? ORDER BY estado, orden", (tk,)):
        k = (r["estado"], r["orden"])
        if k not in filas:
            filas[k] = {"concepto": r["concepto"], "formato": r["formato"], "negrita": bool(r["negrita"]),
                        "sangria": r["sangria"], "valores": {}}
            out.setdefault(r["estado"], []).append(filas[k])
        if r["periodo"] is not None:
            filas[k]["valores"][r["periodo"]] = r["valor"]
    return out


def datos_desde_db(db_path: Path | None = None) -> dict:
    """Arma, solo con consultas a la base SQLite, la estructura que consume la página web."""
    from . import BASE_MARGEN

    con = sqlite3.connect(db_path or DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        meta = {r["clave"]: r["valor"] for r in con.execute("SELECT clave, valor FROM meta")}
        metricas: dict[str, list[dict]] = {}
        for r in con.execute("SELECT tipo_modelo, metrica, etiqueta, formula, formato FROM metricas ORDER BY tipo_modelo, orden"):
            metricas.setdefault(r["tipo_modelo"], []).append(
                {"clave": r["metrica"], "etiqueta": r["etiqueta"], **({"formula": r["formula"]} if r["formula"] else {}),
                 **({"formato": r["formato"]} if r["formato"] else {})})

        emisoras = []
        for e in con.execute("SELECT * FROM emisoras e JOIN valuacion v USING (ticker) ORDER BY e.carpeta"):
            tk, tipo, perfil = e["ticker"], e["tipo_modelo"], e["perfil"]
            metodos = con.execute("SELECT metodo, precio_objetivo, peso, etiqueta FROM valuacion_metodos WHERE ticker=?",
                                  (tk,)).fetchall()
            notas_rows = con.execute("SELECT frecuencia, clave, texto FROM notas WHERE ticker=?", (tk,)).fetchall()
            # historial oficial (envíos de consenso): solo cuando cambia la recomendación o el PO
            hist_po = []
            for r in con.execute("""SELECT fecha_corte, generado, recomendacion, precio_objetivo, precio, po_previo,
                                           recomendacion_previa FROM v_historial_po WHERE ticker=? ORDER BY generado""",
                                 (tk,)):
                if r["po_previo"] is None or r["recomendacion"] != r["recomendacion_previa"] \
                        or round(r["precio_objetivo"], 2) != round(r["po_previo"], 2):
                    hist_po.append({"fecha": r["fecha_corte"], "rating": r["recomendacion"],
                                    "po": r["precio_objetivo"], "precio": r["precio"], "po_previo": r["po_previo"]})
            bloques = {}
            for frec in ("anual", "trimestral"):
                filas = con.execute("""SELECT periodo, anio, trimestre, es_estimado, metrica, valor, origen FROM cifras
                                       WHERE ticker=? AND frecuencia=?""", (tk, frec)).fetchall()
                pers = {}
                for r in filas:
                    pers[r["periodo"]] = r
                periodos = [p for p, _ in sorted(pers.items(), key=lambda kv: _orden_periodo(frec)(kv[1]))]
                datos: dict[str, dict] = {}
                if periodos:
                    datos = {m["clave"]: {p: None for p in periodos} for m in metricas[perfil or tipo]
                             if frec == "anual" or not m.get("formato")}   # ratios: solo anuales
                    for r in filas:
                        datos.setdefault(r["metrica"], {})[r["periodo"]] = r["valor"]
                fuentes = {n["clave"][len("fuente_"):]: n["texto"] for n in notas_rows
                           if n["frecuencia"] == frec and n["clave"].startswith("fuente_")}
                sup = next((n["texto"] for n in notas_rows if n["frecuencia"] == frec and n["clave"] == "supuestos"),
                           None)
                # origen por cifra (m = motor, f = financieros.yaml, d = derivada): la página elige la fuente correcta
                origen: dict[str, dict] = {}
                for r in filas:
                    if r["valor"] is not None:
                        origen.setdefault(r["metrica"], {})[r["periodo"]] = (r["origen"] or "f")[0]
                bloques[frec] = {"periodos": periodos, "datos": datos, "fuentes": fuentes, "supuestos": sup,
                                 "origen": origen}
            bloques["anual"]["n_hist"] = sum(1 for p in bloques["anual"]["periodos"] if not p.endswith("E"))
            bloques["anual"]["fuente_modelo"] = FUENTE_MODELO
            emisoras.append({
                "ticker": tk, "name": e["nombre"], "nombre_corto": e["nombre_corto"], "sector": e["sector"],
                "subsector": e["subsector"], "model_type": tipo, "analyst": e["analista"],
                "currency": e["moneda"], "price_currency": e["moneda_precio"], "units": e["unidades"],
                "last_update": e["fecha_modelo"], "price": e["precio"], "price_date": e["fecha_precio"],
                "target_price": e["precio_objetivo"], "target_date": e["fecha_objetivo"], "upside": e["potencial"],
                "dividend_yield_ntm": e["rend_dividendo_ntm"], "expected_total_return": e["rend_total_esperado"],
                "rating": e["recomendacion"], "cost_of_equity": e["costo_capital"], "wacc": e["wacc"],
                "terminal_growth": e["g_terminal"], "market_cap": e["valor_mercado"], "pe_ntm": e["pu_ntm"],
                "ev_ebitda_ntm": e["ve_ebitda_ntm"], "pbv_current": e["pvl"], "roe_next": e["roe_siguiente"],
                "p_ffo_ntm": e["p_ffo_ntm"], "affo_yield_ntm": e["rend_affo_ntm"], "ltv_last": e["ltv"],
                "net_debt_ebitda_last": e["deuda_neta_ebitda"], "eps_cagr_fwd": e["cagr_upa_5a"], "eps_cagr_fwd_periodo": e["cagr_upa_periodo"],
                "target_by_method": {m["metodo"]: m["precio_objetivo"] for m in metodos},
                "weights": {m["metodo"]: m["peso"] for m in metodos if m["peso"] is not None},
                "etiquetas_metodos": {m["metodo"]: m["etiqueta"] for m in metodos},
                "conviccion": e["conviccion"],
                "perfil": perfil, "metricas": metricas[perfil or tipo],
                "base_margen": PERFILES[perfil]["base_margen"] if perfil else BASE_MARGEN[tipo],
                "anual": bloques["anual"], "trimestral": bloques["trimestral"],
                "notas": {n["clave"]: n["texto"] for n in notas_rows if n["frecuencia"] is None},
                "tiene_financieros": bool(e["trimestral_aprobado"]),
                "historial_po": hist_po,
                "estados": _estados_db(con, tk),
                "montecarlo": _montecarlo_db(con, tk),
                "multiplos": _multiplos_db(con, tk),
                "reportes": [dict(r) for r in con.execute(
                    """SELECT fecha, tipo, tipo_nombre, titulo, recomendacion, precio_objetivo, archivo FROM reportes
                       WHERE ticker=? ORDER BY fecha DESC, archivo DESC""", (tk,))],
            })
        sin = [dict(r) for r in con.execute("SELECT ticker, nombre, sector, subsector FROM sin_cobertura")]
    finally:
        con.close()
    return {"casa": meta.get("casa"), "casa_corta": meta.get("casa_corta") or meta.get("casa"),
            "generado": meta.get("generado"), "fuente": "research/base/arquimedes.db",
            "emisoras": emisoras, "sin_cobertura": sin}
