"""Salidas del modelo: Excel, resumen.json (consumido por Head y Strategist) y resumen.md (para reportes)."""
from __future__ import annotations

from .formato import fmt_pct
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .core import KV, Result, Row, Section

FMT = {"num": '#,##0.0;(#,##0.0);"-"', "pct": '0.0%;(0.0%);"-"', "x": '0.0"x";(0.0"x");"-"',
       "ps": '#,##0.00;(#,##0.00);"-"', "int": '#,##0', "text": "@"}
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
PROJ_FILL = PatternFill("solid", fgColor="EAF1FB")
SECTION_FONT = Font(bold=True, color="1F3864", size=11)


def year_labels(res: Result) -> list[str]:
    return [f"{y}A" for y in res.hist_years] + [f"{y}E" for y in res.proj_years]


def write_xlsx(res: Result, path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    _write_summary_sheet(ws, res)
    for name, rows in res.sheets.items():
        _write_grid(wb.create_sheet(name[:31]), res, rows)
    if res.sensitivity:
        _write_sensitivity(wb.create_sheet("Sensibilidad"), res)
    if res.warnings:
        wsw = wb.create_sheet("Alertas")
        wsw["A1"] = "Alertas del motor (revisar antes de publicar)"
        wsw["A1"].font = SECTION_FONT
        for i, w in enumerate(res.warnings, start=2):
            wsw.cell(row=i, column=1, value=f"- {w}")
        wsw.column_dimensions["A"].width = 120
    wb.save(path)


def _write_summary_sheet(ws, res: Result) -> None:
    s = res.summary
    ws["A1"] = f"{s['ticker']} - {s.get('name') or ''}"
    ws["A1"].font = Font(bold=True, size=14, color="1F3864")
    ws["A2"] = (f"Sector: {s.get('sector')} | Modelo: {s.get('model_type')} | Moneda: {s['currency']} "
                f"({s['units']}) | Analista: {s.get('analyst')}")
    items = [
        ("Precio", s["price"], "ps"), ("Fecha de precio", s["price_date"], "text"),
        ("Precio objetivo 12m", s["target_price"], "ps"), ("Fecha objetivo", s["target_date"], "text"),
        ("Potencial", s["upside"], "pct"), ("Rendimiento por dividendo NTM", s["dividend_yield_ntm"], "pct"),
        ("Rendimiento total esperado", s["expected_total_return"], "pct"), ("Recomendación", s["rating"], "text"),
        ("Valor intrínseco hoy (método principal)", s["fair_value_today"], "ps"),
        ("Costo de capital (Ke)", s["cost_of_equity"], "pct"),
    ]
    if "wacc" in s:
        items.append(("WACC", s["wacc"], "pct"))
    for k, v in s["target_by_method"].items():
        items.append((f"PO por {k} (peso {s['weights'].get(k, 0):.0%})", v, "ps"))
    for i, (label, value, fmt) in enumerate(items, start=4):
        ws.cell(row=i, column=1, value=label)
        c = ws.cell(row=i, column=2, value=value)
        c.number_format = FMT[fmt]
        if label in ("Precio objetivo 12m", "Recomendación"):
            ws.cell(row=i, column=1).font = Font(bold=True)
            c.font = Font(bold=True)
    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 18


def _write_grid(ws, res: Result, rows: list) -> None:
    labels = year_labels(res)
    nh = len(res.hist_years)
    ws.cell(row=1, column=1, value=f"{res.summary['ticker']} | {res.summary['currency']} {res.summary['units']}")
    for j, lab in enumerate(labels, start=2):
        c = ws.cell(row=1, column=j, value=lab)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center")
    ws.cell(row=1, column=1).font = Font(bold=True, color="FFFFFF")
    ws.cell(row=1, column=1).fill = HEADER_FILL
    r = 2
    for item in rows:
        if isinstance(item, Section):
            r += 1
            ws.cell(row=r, column=1, value=item.title).font = SECTION_FONT
        elif isinstance(item, Row):
            ws.cell(row=r, column=1, value=item.label).font = Font(bold=item.bold)
            for j, v in enumerate(item.values, start=2):
                c = ws.cell(row=r, column=j, value=v)
                c.number_format = FMT[item.fmt]
                c.font = Font(bold=item.bold)
                if j - 2 >= nh:
                    c.fill = PROJ_FILL
        elif isinstance(item, KV):
            ws.cell(row=r, column=1, value=item.label).font = Font(bold=item.bold)
            c = ws.cell(row=r, column=2, value=item.value)
            c.number_format = FMT[item.fmt]
            c.font = Font(bold=item.bold)
        r += 1
    ws.column_dimensions["A"].width = 44
    for j in range(2, len(labels) + 2):
        ws.column_dimensions[get_column_letter(j)].width = 12
    ws.freeze_panes = "B2"


def _write_sensitivity(ws, res: Result) -> None:
    s = res.sensitivity
    ws["A1"] = f"Valor por acción hoy ({res.summary['price_currency']}): {s['row_label']} (filas) vs {s['col_label']} (columnas)"
    ws["A1"].font = SECTION_FONT
    for j, cv in enumerate(s["cols"], start=2):
        c = ws.cell(row=3, column=j, value=cv)
        c.number_format = FMT["pct"]
        c.font = Font(bold=True)
    for i, (rv, vals) in enumerate(zip(s["rows"], s["values"]), start=4):
        c = ws.cell(row=i, column=1, value=rv)
        c.number_format = FMT["pct"]
        c.font = Font(bold=True)
        for j, v in enumerate(vals, start=2):
            ws.cell(row=i, column=j, value=v).number_format = FMT["ps"]
    ws.column_dimensions["A"].width = 14


# --------------------------------------------------------------------------- markdown
def _fmt(v, fmt: str) -> str:
    if v is None:
        return "-"
    if isinstance(v, str):
        return v
    if fmt == "pct":
        return fmt_pct(v)
    if fmt == "x":
        return f"{v:.1f}x"
    if fmt == "ps":
        return f"{v:,.2f}"
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}"


def summary_markdown(res: Result) -> str:
    s = res.summary
    labels = year_labels(res)
    keep = list(range(max(0, len(res.hist_years) - 2), len(labels)))  # 2 históricos + proyección
    out = [f"# {s['ticker']} - resumen del modelo", "",
           f"*Generado automáticamente por `tools/modelo` el {s['generated_at']}. No editar a mano.*", "",
           "| Concepto | Valor |", "|---|---|",
           f"| Recomendación | **{s['rating']}** |",
           f"| Precio ({s['price_date']}) | {s['price_currency']} {s['price']:,.2f} |",
           f"| Precio objetivo 12m ({s['target_date']}) | **{s['price_currency']} {s['target_price']:,.2f}** |",
           f"| Potencial | {_fmt(s['upside'], 'pct')} |",
           f"| Rendimiento por dividendo NTM | {_fmt(s['dividend_yield_ntm'], 'pct')} |",
           f"| Rendimiento total esperado | {_fmt(s['expected_total_return'], 'pct')} |",
           f"| Ke | {_fmt(s['cost_of_equity'], 'pct')} |"]
    if "wacc" in s:
        out.append(f"| WACC / g | {_fmt(s['wacc'], 'pct')} / {_fmt(s['terminal_growth'], 'pct')} |")
    if s.get("terminal_value_weight") is not None:
        out.append(f"| Peso del valor terminal en el método de flujos | {_fmt(s['terminal_value_weight'], 'pct')} |")
    for k, v in s["target_by_method"].items():
        out.append(f"| PO {k} (peso {s['weights'].get(k, 0):.0%}) | {v:,.2f} |")
    out += ["", f"## Estimados ({s['currency']} {s['units']})", ""]
    out.append("| Concepto | " + " | ".join(labels[i] for i in keep) + " |")
    out.append("|---|" + "---|" * len(keep))
    for name in [n for n in ("Resultados", "Ratios", "Balance") if n in res.sheets]:
        for item in res.sheets[name]:
            if isinstance(item, Row) and (item.bold or item.fmt in ("pct", "x")):
                out.append(f"| {item.label.strip()} | " + " | ".join(_fmt(item.values[i], item.fmt) for i in keep) + " |")
    if res.sensitivity:
        sv = res.sensitivity
        out += ["", f"## Sensibilidad del valor por acción hoy: {sv['row_label']} vs {sv['col_label']}", "",
                f"| {sv['row_label']} \\ {sv['col_label']} | " + " | ".join(_fmt(c, "pct") for c in sv["cols"]) + " |",
                "|---|" + "---|" * len(sv["cols"])]
        for rv, vals in zip(sv["rows"], sv["values"]):
            out.append(f"| {_fmt(rv, 'pct')} | " + " | ".join(_fmt(v, "ps") for v in vals) + " |")
    if res.warnings:
        out += ["", "## Alertas del motor", ""] + [f"- {w}" for w in res.warnings]
    return "\n".join(out) + "\n"


def write_outputs(res: Result, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    t = res.summary["ticker"]
    paths = {"xlsx": out_dir / f"modelo_{t}.xlsx", "json": out_dir / "resumen.json", "md": out_dir / "resumen.md"}
    write_xlsx(res, paths["xlsx"])
    series = {name: {item.label.strip(): item.values for item in rows if isinstance(item, Row)}
              for name, rows in res.sheets.items() if name in ("Resultados", "Operacion", "Balance", "Flujo", "Ratios")}
    # Orden y formato de los estados financieros (Balance, Flujo) para presentarlos fila por fila (dashboard):
    # [etiqueta, formato, negrita, sangría]; las secciones van como [título, "seccion", False, 0].
    filas = {name: [[it.title, "seccion", False, 0] if isinstance(it, Section) else
                    [it.label.strip(), it.fmt, bool(it.bold), len(it.label) - len(it.label.lstrip())]
                    for it in rows if isinstance(it, (Row, Section))]
             for name, rows in res.sheets.items() if name in ("Balance", "Flujo")}
    payload = dict(res.summary, warnings=res.warnings,
                   series={"years": year_labels(res), "n_hist": len(res.hist_years), "sheets": series,
                           "filas": filas},
                   sensitivity=res.sensitivity)
    paths["json"].write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    paths["md"].write_text(summary_markdown(res), encoding="utf-8")
    return paths
