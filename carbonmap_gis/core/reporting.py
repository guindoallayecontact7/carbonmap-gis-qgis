# -*- coding: utf-8 -*-
"""Tabular and HTML reporting (CSV, Excel, HTML).

PDF output is produced from the HTML by the QGIS layer (Qt printing) and
maps by QGIS print layouts; see processing_provider/layout.py.
"""

import csv
import datetime
import html
import os

from .mrv import DISCLAIMER


def write_csv(rows, path, columns=None, sep=";"):
    """Write a list of dicts to CSV (UTF-8 with BOM, opens in Excel)."""
    if not rows:
        rows = []
    columns = columns or _columns(rows)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=sep)
        w.writerow(columns)
        for r in rows:
            w.writerow([_fmt_csv(r.get(c)) for c in columns])
    return path


def read_csv(path):
    """Read a CSV with automatic delimiter detection; returns list of dicts."""
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,\t")
        except csv.Error:
            dialect = csv.excel
            dialect.delimiter = ";" if sample.count(";") > sample.count(",") else ","
        return [dict(r) for r in csv.DictReader(f, dialect=dialect)]


def write_xlsx(sheets, path, notes=None):
    """Write several tables to an Excel workbook.

    ``sheets`` is an ordered list of (sheet name, rows, columns or None).
    Falls back to one CSV per sheet when openpyxl is missing.
    Returns the list of written paths.
    """
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        base = os.path.splitext(path)[0]
        return [write_csv(rows, "{}_{}.csv".format(base, _safe(name)), cols) for name, rows, cols in sheets]
    wb = Workbook()
    wb.remove(wb.active)
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1B7837")
    for name, rows, cols in sheets:
        ws = wb.create_sheet(_safe(name)[:31])
        cols = cols or _columns(rows)
        ws.append(cols)
        for c in ws[1]:
            c.font = head_font
            c.fill = head_fill
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for r in rows:
            ws.append([_fmt_xlsx(r.get(c)) for c in cols])
        for i, c in enumerate(cols, start=1):
            width = max([len(str(c))] + [len(str(_fmt_xlsx(r.get(c)) or "")) for r in rows[:200]])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, width + 2), 60)
        ws.freeze_panes = "A2"
    ws = wb.create_sheet("Avertissement")
    ws.append(["CARBONMAP GIS", datetime.datetime.now().strftime("%Y-%m-%d %H:%M")])
    ws.append([DISCLAIMER])
    for n in notes or []:
        ws.append([n])
    ws.column_dimensions["A"].width = 120
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)
    return [path]


def html_table(rows, columns=None, labels=None, number_format="{:,.2f}"):
    columns = columns or _columns(rows)
    labels = labels or {}
    out = ["<table><thead><tr>"]
    out += ["<th>{}</th>".format(html.escape(str(labels.get(c, c)))) for c in columns]
    out.append("</tr></thead><tbody>")
    for r in rows:
        out.append("<tr>")
        for c in columns:
            v = r.get(c)
            if isinstance(v, float):
                s = number_format.format(v).replace(",", " ")
                out.append('<td class="num">{}</td>'.format(s))
            elif isinstance(v, int) and not isinstance(v, bool):
                out.append('<td class="num">{}</td>'.format(v))
            else:
                out.append("<td>{}</td>".format(html.escape("" if v is None else str(v))))
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


CSS = """
body{font-family:'Segoe UI',Arial,sans-serif;color:#222;margin:24px;font-size:10.5pt}
h1{color:#1b7837;border-bottom:3px solid #1b7837;padding-bottom:4px}
h2{color:#1b7837;margin-top:22px}
table{border-collapse:collapse;margin:8px 0 14px 0}
th{background:#1b7837;color:#fff;padding:4px 8px;text-align:left}
td{border-bottom:1px solid #ddd;padding:3px 8px}
td.num{text-align:right}
.avert{background:#fff3cd;border-left:4px solid #e0a800;padding:8px 12px;margin:12px 0}
.meta{color:#555;font-size:9pt}
img{max-width:100%}
"""


def html_report(title, sections, meta=None):
    """Build an HTML report. ``sections`` = list of (heading, html body)."""
    parts = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>{}</title><style>{}</style></head><body>".format(
        html.escape(title), CSS)]
    parts.append("<h1>{}</h1>".format(html.escape(title)))
    parts.append("<p class='meta'>Produit par CARBONMAP GIS le {}</p>".format(datetime.datetime.now().strftime("%d/%m/%Y à %H:%M")))
    if meta:
        parts.append(html_table([{"Élément": k, "Valeur": v} for k, v in meta.items()]))
    parts.append("<div class='avert'>{}</div>".format(html.escape(DISCLAIMER)))
    for heading, body in sections:
        parts.append("<h2>{}</h2>".format(html.escape(heading)))
        parts.append(body)
    parts.append("</body></html>")
    return "".join(parts)


def _columns(rows):
    cols = []
    for r in rows:
        for k in r.keys():
            if k not in cols:
                cols.append(k)
    return cols


def _fmt_csv(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return ("{:.6g}".format(v) if abs(v) < 1e6 else "{:.2f}".format(v)).replace(".", ",")
    if isinstance(v, (list, tuple)):
        return " | ".join(str(x) for x in v)
    return v


def _fmt_xlsx(v):
    if isinstance(v, (list, tuple, dict)):
        return str(v)
    return v


def _safe(name):
    return "".join(ch if ch.isalnum() or ch in " _-" else "_" for ch in str(name))
