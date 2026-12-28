"""Revisión post-resultados (regla de la casa del 2026-12-14; docs/manual_de_research.md, sección 5.1).

Después de cada reporte trimestral se evalúa:
  1. la varianza de las principales métricas del estado de resultados contra NUESTRO estimado del trimestre,
     tomado de la última foto fechada ANTERIOR a la fecha del reporte (estimados congelados: el estimado vigente
     ya puede estar sobrescrito por el real);
  2. el precio de la acción desde el último cambio de recomendación (historial oficial: los envíos de consenso);
  3. la recomendación mecánica al precio actual, como insumo de la decisión (cambiar o mantener), que se documenta
     en el reporte trimestral y en research/calendario_resultados.yaml.

    python -m tools.dashboard revision TICKER --periodo 4T26 --fecha-reporte AAAA-MM-DD --precio 00.00 \
        [--fecha-precio AAAA-MM-DD] [--foto AAAA-MM-DD] [--ipc-desde N --ipc-hoy N]

Todo sale de la base SQLite (que se regenera desde el repositorio); nada se captura aquí.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

import yaml

from . import REPO_ROOT, metricas_de

CONFIG = REPO_ROOT / "research" / "config.yaml"
CALENDARIO = REPO_ROOT / "research" / "calendario_resultados.yaml"

# Márgenes que se revisan en puntos base (numerador, denominador); solo si ambas métricas existen.
MARGENES = {"margen_ebitda": ("ebitda", "ingresos", "Margen EBITDA"),
            "margen_neto": ("utilidad_neta", "ingresos", "Margen neto")}


def _config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def _var(real, est):
    """Varianza relativa real vs estimado; None si no es significativa (estimado <= 0 o falta un dato)."""
    if real is None or est is None or est <= 0:
        return None
    return real / est - 1


def recomendacion_mecanica(rte: float, cfg: dict) -> str:
    c = cfg["calificaciones"]
    return "COMPRA" if rte >= c["compra_min_rendimiento"] else "VENTA" if rte < c["venta_max_rendimiento"] else "MANTENER"


def ultimo_cambio(con: sqlite3.Connection, tk: str) -> dict | None:
    """Primer envío de la racha vigente de la misma recomendación (= fecha del último cambio o del inicio)."""
    filas = con.execute("""SELECT r.recomendacion, r.precio, r.fecha_precio, r.fecha_corte, r.precio_objetivo
                           FROM envios_recomendaciones r JOIN envios e USING (envio_id)
                           WHERE r.ticker = ? ORDER BY e.generado""", (tk,)).fetchall()
    if not filas:
        return None
    vigente, inicio = filas[-1]["recomendacion"], len(filas) - 1
    while inicio > 0 and filas[inicio - 1]["recomendacion"] == vigente:
        inicio -= 1
    f = filas[inicio]
    return {"recomendacion": vigente, "es_inicio": inicio == 0, "precio": f["precio"],
            "fecha": f["fecha_precio"] or f["fecha_corte"], "precio_objetivo": f["precio_objetivo"],
            "recomendacion_previa": filas[inicio - 1]["recomendacion"] if inicio else None}


def revision(tk: str, periodo: str, fecha_reporte: str, precio: float, fecha_precio: str | None = None,
             foto: str | None = None, ipc_desde: float | None = None, ipc_hoy: float | None = None,
             db_path: Path | None = None) -> dict:
    from .basedatos import DB_PATH, construir_db
    db_path = db_path or DB_PATH
    if not db_path.exists():
        construir_db(db_path)
    cfg = _config()
    rr = cfg.get("revision_resultados", {})
    umbral = rr.get("umbrales", {})
    periodo = periodo.upper().rstrip("E")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        em = con.execute("SELECT * FROM emisoras WHERE ticker = ?", (tk,)).fetchone()
        if not em:
            raise ValueError(f"{tk}: no está en la base (¿cobertura aprobada?)")
        if foto is None:
            r = con.execute("SELECT MAX(fecha_corte) FROM fotos WHERE fecha_corte < ?", (fecha_reporte,)).fetchone()
            foto = r[0]
        if not foto:
            raise ValueError(f"no hay foto de estimados anterior a {fecha_reporte}: sin estimado congelado no hay revisión")
        real = {r["metrica"]: r["valor"] for r in con.execute(
            """SELECT metrica, valor FROM cifras WHERE ticker=? AND frecuencia='trimestral' AND periodo=?
               AND es_estimado=0""", (tk, periodo))}
        if not any(v is not None for v in real.values()):
            raise ValueError(f"{tk} {periodo}: el real no está capturado (financieros.yaml aprobado y construir)")
        est = {r["metrica"]: r["valor"] for r in con.execute(
            """SELECT metrica, valor FROM fotos_cifras WHERE fecha_corte=? AND ticker=? AND frecuencia='trimestral'
               AND periodo=?""", (foto, tk, periodo + "E"))}
        if not est:
            raise ValueError(f"{tk}: la foto {foto} no tiene estimado de {periodo}E")
        filas = []
        for clave, etiqueta, _, _ in metricas_de(em["tipo_modelo"], em["perfil"]):
            if clave not in real and clave not in est:
                continue
            v = _var(real.get(clave), est.get(clave))
            u = umbral.get(clave, umbral.get("otras"))
            filas.append({"clave": clave, "etiqueta": etiqueta, "real": real.get(clave), "estimado": est.get(clave),
                          "varianza": v, "umbral": u, "relevante": v is not None and u is not None and abs(v) > u})
        for clave, (num, den, etiqueta) in MARGENES.items():
            if em["tipo_modelo"] == "banco":
                break
            mr = (real[num] / real[den]) if real.get(num) is not None and real.get(den) else None
            me = (est[num] / est[den]) if est.get(num) is not None and est.get(den) else None
            if mr is None and me is None:
                continue
            pb = (mr - me) * 1e4 if mr is not None and me is not None else None
            u = umbral.get("margen_pb")
            filas.append({"clave": clave, "etiqueta": etiqueta, "real": mr, "estimado": me, "varianza_pb": pb,
                          "umbral_pb": u, "relevante": pb is not None and u is not None and abs(pb) > u})
        val = con.execute("SELECT * FROM valuacion WHERE ticker = ?", (tk,)).fetchone()
        cambio = ultimo_cambio(con, tk)
    finally:
        con.close()
    po, div = val["precio_objetivo"], val["rend_dividendo_ntm"] or 0.0
    rte = po / precio - 1 + div
    mec = recomendacion_mecanica(rte, cfg)
    out = {
        "ticker": tk, "periodo": periodo, "fecha_reporte": fecha_reporte, "foto": foto, "moneda": em["moneda"],
        "unidades": em["unidades"], "filas": filas,
        "precio": precio, "fecha_precio": fecha_precio or fecha_reporte, "moneda_precio": em["moneda_precio"],
        "recomendacion": val["recomendacion"], "precio_objetivo": po, "fecha_modelo": val["fecha_modelo"],
        "rend_dividendo_ntm": div, "rte_precio_actual": rte, "recomendacion_mecanica": mec,
        "cambio": cambio,
        "desde_cambio": (precio / cambio["precio"] - 1) if cambio and cambio["precio"] else None,
        "ipc": (ipc_hoy / ipc_desde - 1) if ipc_desde and ipc_hoy else None,
    }
    out["relativo_ipc"] = (out["desde_cambio"] - out["ipc"]) if out["desde_cambio"] is not None and out["ipc"] is not None else None
    out["decision_obligatoria"] = mec != val["recomendacion"] or any(f["relevante"] for f in filas)
    return out


def _n(v, d=1):
    return "—" if v is None else f"{v:,.{d}f}"


def _p(v, d=1, signo=True):
    return "—" if v is None else f"{'+' if signo and v > 0 else ''}{v * 100:.{d}f}%"


def markdown(r: dict) -> str:
    L = [f"### Revisión post-resultados: {r['ticker']} {r['periodo']} (reporte {r['fecha_reporte']})", "",
         f"Estimado de la casa congelado en la foto del {r['foto']} (`python -m tools.dashboard foto`). "
         f"Cifras en {r['moneda']} {r['unidades']}.", "",
         "| Métrica | Real | Nuestro estimado | Varianza | Umbral | ¿Relevante? |", "|---|---|---|---|---|---|"]
    for f in r["filas"]:
        if "varianza_pb" in f:
            L.append(f"| {f['etiqueta']} | {_p(f['real'], 1, False)} | {_p(f['estimado'], 1, False)} | "
                     f"{_n(f['varianza_pb'], 0)} pb | {_n(f['umbral_pb'], 0)} pb | {'**sí**' if f['relevante'] else 'no'} |")
        else:
            L.append(f"| {f['etiqueta']} | {_n(f['real'])} | {_n(f['estimado'])} | "
                     f"{_p(f['varianza']) if f['varianza'] is not None else 'n.s.'} | {_p(f['umbral'], 0, False)} | "
                     f"{'**sí**' if f['relevante'] else 'no'} |")
    ind = "IPC" if r["moneda_precio"] == "MXN" else "índice"
    c = r["cambio"]
    desde = ("inicio de cobertura" if c and c["es_inicio"] else
             f"cambio de {c['recomendacion_previa']} a {c['recomendacion']}") if c else "sin historial"
    L += ["", "| Precio y recomendación | |", "|---|---|",
          f"| Recomendación vigente | {r['recomendacion']} (PO {r['moneda_precio']} {_n(r['precio_objetivo'], 2)}, modelo del {r['fecha_modelo']}) |",
          f"| Último cambio de recomendación | {desde}, {c['fecha'] if c else '—'}, precio {r['moneda_precio']} {_n(c['precio'] if c else None, 2)} |",
          f"| Precio actual ({r['fecha_precio']}) | {r['moneda_precio']} {_n(r['precio'], 2)} |",
          f"| Variación desde el último cambio | {_p(r['desde_cambio'])} |",
          f"| {ind} en el mismo periodo | {_p(r['ipc']) if r['ipc'] is not None else '[DATO PENDIENTE]'} |",
          f"| Relativo al {ind} | {_p(r['relativo_ipc']) if r['relativo_ipc'] is not None else '[DATO PENDIENTE]'} |",
          f"| RTE al precio actual (PO vigente + dividendo NTM {_p(r['rend_dividendo_ntm'], 1, False)}) | {_p(r['rte_precio_actual'])} |",
          f"| Recomendación mecánica al precio actual | {r['recomendacion_mecanica']} |", "",
          ("**Decisión obligatoria documentada:** hay varianzas relevantes o la recomendación mecánica difiere de la "
           "vigente. Explica si se CAMBIA o se MANTIENE la recomendación y por qué."
           if r["decision_obligatoria"] else
           "Sin varianzas relevantes y la recomendación mecánica coincide con la vigente: documenta la decisión de MANTENER "
           "en una línea.")]
    return "\n".join(L)


# --------------------------------------------------------------------------- calendario
def calendario() -> dict:
    return yaml.safe_load(CALENDARIO.read_text(encoding="utf-8")) if CALENDARIO.exists() else {}


def dias_habiles(desde: dt.date, hasta: dt.date) -> int:
    """Días hábiles (lunes a viernes) en (desde, hasta]; aproximado, sin feriados."""
    n, d = 0, desde
    while d < hasta:
        d += dt.timedelta(days=1)
        n += d.weekday() < 5
    return n


def alertas_calendario(hoy: dt.date | None = None) -> list[str]:
    """Avisos para el arranque de sesión: reportes próximos, revisiones vencidas y fechas faltantes."""
    hoy = hoy or dt.date.today()
    cal = calendario()
    if not cal:
        return []
    cfg = (_config().get("revision_resultados") or {})
    ventana, plazo = cfg.get("alerta_dias_previos", 7), cfg.get("plazo_dias_habiles", 2)
    out = []
    for per, b in (cal.get("periodos") or {}).items():
        em = b.get("emisoras") or {}
        prox, venc, sin_fecha, pend = [], [], [], 0
        for tk, x in em.items():
            x = x or {}
            f = x.get("fecha")
            f = dt.date.fromisoformat(str(f)) if f else None
            if x.get("estado") == "revisado":
                continue
            pend += 1
            if f is None:
                sin_fecha.append(tk)
            elif hoy <= f <= hoy + dt.timedelta(days=ventana):
                prox.append(f"{tk} {f.isoformat()}{'' if x.get('tipo_fecha') == 'confirmada' else ' (estimada)'}")
            elif f < hoy and dias_habiles(f, hoy) > plazo:
                venc.append(f"{tk} (reportó {f.isoformat()})")
        cierre = dt.date.fromisoformat(str(b["cierre"])) if b.get("cierre") else None
        if not pend:
            continue
        for tk, x in em.items():      # año fiscal distinto: trae su propio cierre y su propia foto
            x = x or {}
            if x.get("cierre") and x.get("estado") != "revisado" and not x.get("foto_previa") \
                    and hoy >= dt.date.fromisoformat(str(x["cierre"])) - dt.timedelta(days=21):
                out.append(f"- **{per} de {tk}: falta congelar sus estimados** (cierra el {x['cierre']}; anota `foto_previa` en su renglón de "
                           "research/calendario_resultados.yaml).")
        comunes = [x for x in em.values() if not (x or {}).get("cierre") and (x or {}).get("estado") != "revisado"]
        if comunes and cierre and hoy >= cierre - dt.timedelta(days=21) and not b.get("foto_previa"):
            out.append(f"- **{per}: falta congelar los estimados** antes del primer reporte "
                       f"(`python -m tools.dashboard foto --motivo \"Estimados previos a resultados {per}\"` y anota "
                       "`foto_previa` en research/calendario_resultados.yaml).")
        if prox:
            out.append(f"- **{per}: reportes en los próximos {ventana} días:** " + ", ".join(sorted(prox, key=lambda s: s.split()[1])))
        if venc:
            out.append(f"- **{per}: revisiones post-resultados vencidas (> {plazo} días hábiles):** " + ", ".join(venc))
        if sin_fecha and cierre and hoy >= cierre - dt.timedelta(days=21):
            out.append(f"- {per}: {len(sin_fecha)} de {len(em)} emisoras sin fecha de reporte en el calendario.")
    return out
