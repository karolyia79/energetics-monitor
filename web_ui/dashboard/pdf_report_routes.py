import io
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Query, Response
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from core_engine.param_calibrator import get_db
from web_ui.dashboard.analysis_routes import get_building_energy_analysis
from web_ui.dashboard.charts_routes import build_charts_payload
from web_ui.dashboard.energy_costs_routes import build_energy_costs_report

router = APIRouter()

FONT_REGULAR = "LibSans"
FONT_BOLD = "LibSans-Bold"
FONT_ITALIC = "LibSans-Italic"
_FONTS_REGISTERED = False

C_NAVY = colors.HexColor("#0f172a")
C_SLATE = colors.HexColor("#334155")
C_MUTED = colors.HexColor("#64748b")
C_BORDER = colors.HexColor("#cbd5e1")
C_BG_LIGHT = colors.HexColor("#f8fafc")
C_BG_CARD = colors.HexColor("#f1f5f9")
C_ACCENT = colors.HexColor("#0284c7")
C_GREEN = colors.HexColor("#16a34a")
C_AMBER = colors.HexColor("#d97706")
C_RED = colors.HexColor("#dc2626")
C_PURPLE = colors.HexColor("#7c3aed")
C_ORANGE = colors.HexColor("#ea580c")
C_TEAL = colors.HexColor("#0d9488")
C_BLUE = colors.HexColor("#2563eb")


def _register_hungarian_fonts() -> None:
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return

    global FONT_REGULAR, FONT_BOLD, FONT_ITALIC
    candidates_regular = [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    candidates_bold = [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ]
    candidates_italic = [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Italic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        "C:/Windows/Fonts/ariali.ttf",
        "C:/Windows/Fonts/segoeuii.ttf",
    ]

    reg = next((p for p in candidates_regular if os.path.exists(p)), None)
    bld = next((p for p in candidates_bold if os.path.exists(p)), reg)
    itl = next((p for p in candidates_italic if os.path.exists(p)), reg)

    if reg:
        pdfmetrics.registerFont(TTFont(FONT_REGULAR, reg))
        pdfmetrics.registerFont(TTFont(FONT_BOLD, bld or reg))
        pdfmetrics.registerFont(TTFont(FONT_ITALIC, itl or reg))
        pdfmetrics.registerFontFamily(
            FONT_REGULAR,
            normal=FONT_REGULAR,
            bold=FONT_BOLD,
            italic=FONT_ITALIC,
            boldItalic=FONT_BOLD,
        )
    else:
        FONT_REGULAR = "Helvetica"
        FONT_BOLD = "Helvetica-Bold"
        FONT_ITALIC = "Helvetica-Oblique"
    _FONTS_REGISTERED = True


def _esc(val: Any) -> str:
    return xml_escape(str(val if val is not None else "")).replace("\n", "<br/>")


def _fmt_num(val: Any, digits: int = 1, suffix: str = "") -> str:
    if val is None:
        return "—"
    try:
        num = float(val)
        s = f"{num:,.{digits}f}".replace(",", " ").replace(".", ",")
        return f"{s}{suffix}"
    except (TypeError, ValueError):
        return "—"


def _fmt_ft(val: Any) -> str:
    if val is None:
        return "—"
    try:
        return f"{int(round(float(val))):,} Ft".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


def _get_building_address() -> str:
    conn = get_db()
    try:
        row = conn.execute("SELECT address FROM building_settings LIMIT 1").fetchone()
        return str(row["address"]).strip() if (row and row["address"]) else "Lakóépület"
    except Exception:
        return "Lakóépület"
    finally:
        conn.close()


class NumberedCanvas(pdf_canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(total_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, total_pages: int):
        self.saveState()
        self.setStrokeColor(C_BORDER)
        self.setLineWidth(0.5)
        self.line(15 * mm, 13 * mm, A4[0] - 15 * mm, 13 * mm)
        self.setFont(FONT_REGULAR, 7.5)
        self.setFillColor(C_MUTED)
        now_str = datetime.now().strftime("%Y.%m.%d. %H:%M")
        self.drawString(15 * mm, 9 * mm, f"Energetics Monitor • Automatikus mérnöki riport • Generálva: {now_str}")
        self.drawRightString(A4[0] - 15 * mm, 9 * mm, f"{self._pageNumber}. / {total_pages}. oldal")
        self.restoreState()


def _build_styles() -> Dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "h1": ParagraphStyle("H1Hu", parent=base["Normal"], fontName=FONT_BOLD, fontSize=15, leading=19, textColor=colors.white),
        "sub": ParagraphStyle("SubHu", parent=base["Normal"], fontName=FONT_REGULAR, fontSize=8.5, leading=12, textColor=colors.HexColor("#cbd5e1")),
        "sec": ParagraphStyle("SecHu", parent=base["Normal"], fontName=FONT_BOLD, fontSize=11, leading=14, textColor=C_NAVY, spaceBefore=8, spaceAfter=4),
        "body": ParagraphStyle("BodyHu", parent=base["Normal"], fontName=FONT_REGULAR, fontSize=8.3, leading=11.5, textColor=C_SLATE),
        "small": ParagraphStyle("SmallHu", parent=base["Normal"], fontName=FONT_REGULAR, fontSize=7.4, leading=10, textColor=C_MUTED),
        "bold": ParagraphStyle("BoldHu", parent=base["Normal"], fontName=FONT_BOLD, fontSize=8.3, leading=11.5, textColor=C_NAVY),
        "kpi_lbl": ParagraphStyle("KpiLbl", parent=base["Normal"], fontName=FONT_REGULAR, fontSize=7.4, leading=9.5, textColor=C_MUTED),
        "kpi_val": ParagraphStyle("KpiVal", parent=base["Normal"], fontName=FONT_BOLD, fontSize=12.5, leading=15, textColor=C_NAVY),
    }


def _header_banner(title: str, subtitle: str, st: Dict[str, ParagraphStyle]) -> Table:
    tbl = Table(
        [[Paragraph(_esc(title), st["h1"])], [Paragraph(_esc(subtitle), st["sub"])]],
        colWidths=[180 * mm],
    )
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (0, 0), 10),
        ("BOTTOMPADDING", (0, 0), (0, 0), 2),
        ("TOPPADDING", (0, 1), (0, 1), 0),
        ("BOTTOMPADDING", (0, 1), (0, 1), 10),
        ("LINEBELOW", (0, 1), (-1, 1), 2.5, C_ACCENT),
    ]))
    return tbl


def _kpi_strip(cards: List[Dict[str, str]], st: Dict[str, ParagraphStyle]) -> Table:
    col_w = (180.0 / max(1, len(cards))) * mm
    row_cells = []
    for c in cards:
        cell_html = (
            f'<font name="{FONT_REGULAR}" size="7.3" color="#64748b">{_esc(c["label"])}</font><br/>'
            f'<font name="{FONT_BOLD}" size="11.5" color="#0f172a">{_esc(c["value"])}</font><br/>'
            f'<font name="{FONT_REGULAR}" size="7.0" color="#475569">{_esc(c.get("sub", ""))}</font>'
        )
        row_cells.append(Paragraph(cell_html, st["body"]))
    tbl = Table([row_cells], colWidths=[col_w] * len(cards))
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_BG_CARD),
        ("BOX", (0, 0), (-1, -1), 0.6, C_BORDER),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return tbl


def _bar_chart_drawing(
    title: str,
    labels: List[str],
    series_list: List[List[float]],
    series_names: List[str],
    series_colors: List[Any],
    unit: str = "kWh",
    width_mm: float = 180.0,
    height_mm: float = 58.0,
    stacked: bool = False,
) -> Drawing:
    w = width_mm * mm
    h = height_mm * mm
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, fillColor=C_BG_LIGHT, strokeColor=C_BORDER, strokeWidth=0.5, rx=4, ry=4))
    d.add(String(8 * mm, h - 7 * mm, title, fontName=FONT_BOLD, fontSize=8.8, fillColor=C_NAVY))

    # Jelmagyarázat a jobb felső sarokban
    lx = w - 8 * mm
    for name, col in reversed(list(zip(series_names, series_colors))):
        txt_w = pdfmetrics.stringWidth(name, FONT_REGULAR, 7.0)
        lx -= txt_w
        d.add(String(lx, h - 6.8 * mm, name, fontName=FONT_REGULAR, fontSize=7.0, fillColor=C_SLATE))
        lx -= 4.2 * mm
        d.add(Rect(lx, h - 7.1 * mm, 3 * mm, 3 * mm, fillColor=col, strokeColor=None))
        lx -= 4 * mm

    if not labels or not series_list:
        d.add(String(w / 2.0 - 25 * mm, h / 2.0, "Nincs megjeleníthető adat az időszakra.", fontName=FONT_REGULAR, fontSize=8, fillColor=C_MUTED))
        return d

    # Ha túl sok oszlop van (pl. 30 nap), ritkítjuk a feliratokat az olvashatóságért
    step = 1 if len(labels) <= 14 else (2 if len(labels) <= 24 else 3)
    disp_labels = [lbl if (i % step == 0 or i == len(labels) - 1) else "" for i, lbl in enumerate(labels)]

    if stacked and series_list:
        col_sums = [
            sum(max(0.0, float(s[i] or 0.0)) for s in series_list if i < len(s))
            for i in range(len(labels))
        ]
        max_v = max(col_sums) if col_sums else 10.0
    else:
        all_vals = [float(v) for s in series_list for v in s if v is not None]
        max_v = max(all_vals) if all_vals else 10.0
    if max_v <= 0.1:
        max_v = 10.0

    bc = VerticalBarChart()
    if stacked:
        bc.categoryAxis.style = "stacked"
    bc.x = 14 * mm
    bc.y = 9 * mm
    bc.width = w - 20 * mm
    bc.height = h - 21 * mm
    bc.data = series_list
    bc.categoryAxis.categoryNames = disp_labels
    bc.categoryAxis.labels.fontName = FONT_REGULAR
    bc.categoryAxis.labels.fontSize = 6.5
    bc.categoryAxis.labels.fillColor = C_SLATE
    bc.categoryAxis.strokeColor = C_BORDER

    bc.valueAxis.valueMin = 0
    bc.valueAxis.valueMax = round(max_v * 1.15, 1)
    bc.valueAxis.labels.fontName = FONT_REGULAR
    bc.valueAxis.labels.fontSize = 6.8
    bc.valueAxis.labels.fillColor = C_MUTED
    bc.valueAxis.strokeColor = C_BORDER
    bc.valueAxis.visibleGrid = True
    bc.valueAxis.gridStrokeColor = colors.HexColor("#e2e8f0")
    bc.barSpacing = 1.5
    bc.groupSpacing = 6

    for idx, col in enumerate(series_colors):
        bc.bars[idx].fillColor = col
        bc.bars[idx].strokeColor = None

    d.add(bc)
    d.add(String(3 * mm, h - 13 * mm, unit, fontName=FONT_REGULAR, fontSize=6.5, fillColor=C_MUTED))
    return d


def _energy_scale_drawing(rating: Dict[str, Any]) -> Drawing:
    w = 180 * mm
    h = 62 * mm
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, fillColor=C_BG_LIGHT, strokeColor=C_BORDER, strokeWidth=0.5, rx=4, ry=4))
    d.add(String(6 * mm, h - 6.5 * mm, "Magyar energetikai minősítési skála (kWh / m²·év primer energia)", fontName=FONT_BOLD, fontSize=8.5, fillColor=C_NAVY))

    scale = rating.get("scale") or []
    ov_code = (rating.get("overall") or {}).get("code")
    env_code = (rating.get("envelope_only") or {}).get("code")
    ov_val = rating.get("specific_primary_kwh_m2y")
    env_val = rating.get("envelope_only_kwh_m2y")

    row_h = 4.0 * mm
    top_y = h - 12.5 * mm
    for idx, tier in enumerate(scale):
        y = top_y - idx * (row_h + 0.35 * mm)
        bar_w = (36 + idx * 5.2) * mm
        col = colors.HexColor(tier["color"])
        is_ov = tier["code"] == ov_code
        is_env = tier["code"] == env_code
        d.add(Rect(6 * mm, y, bar_w, row_h, fillColor=col, strokeColor=C_NAVY if is_ov else None, strokeWidth=1.2 if is_ov else 0))
        txt_col = C_NAVY if 4 <= idx <= 6 else colors.white
        d.add(String(8 * mm, y + 1.1 * mm, str(tier["code"]), fontName=FONT_BOLD, fontSize=7.0, fillColor=txt_col))
        max_txt = f"≤ {int(tier['max_kwh_m2y'])}" if tier["max_kwh_m2y"] < 90000 else "> 500"
        d.add(String(6 * mm + bar_w - 13 * mm, y + 1.1 * mm, max_txt, fontName=FONT_REGULAR, fontSize=6.4, fillColor=txt_col))

        marker_x = 6 * mm + bar_w + 3 * mm
        if is_ov:
            d.add(String(marker_x, y + 1.1 * mm, f"◀ ÖSSZESÍTETT: {_fmt_num(ov_val, 1)} kWh/m²év", fontName=FONT_BOLD, fontSize=7.3, fillColor=C_NAVY))
            marker_x += 55 * mm
        if is_env and not is_ov:
            d.add(String(marker_x, y + 1.1 * mm, f"◀ Csak épületburok: {_fmt_num(env_val, 1)} kWh/m²év", fontName=FONT_REGULAR, fontSize=7.0, fillColor=C_SLATE))

    return d


@router.get("/reports/charts.pdf")
def export_charts_pdf(period: str = Query("weekly")) -> Response:
    _register_hungarian_fonts()
    data = build_charts_payload(period=period)
    s = data.get("summary") or {}
    series = data.get("series") or []
    address = _get_building_address()
    st = _build_styles()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=f"Energetikai Riport - {data.get('period_label', '')}",
    )

    story: List[Any] = []
    story.append(_header_banner(
        f"Energetikai Üzemi Riport — {data.get('period_label', '')}",
        f"{address}  •  Mérési pontok: {s.get('points_count', 0)}  •  Készült: {data.get('generated_at', '')}",
        st,
    ))
    story.append(Spacer(1, 5 * mm))

    delta_pct_str = f"{s['delta_pct']:+.1f}%" if s.get("delta_pct") is not None else "—"
    story.append(_kpi_strip([
        {
            "label": "TERVEZETT (MODELL) VESZTESÉG",
            "value": _fmt_num(s.get("planned_loss_kwh"), 1, " kWh"),
            "sub": f"Szezonális terv: {_fmt_num(s.get('seasonal_plan_kwh'), 1, ' kWh')}",
        },
        {
            "label": "TÉNYLEGES BEVITT FŰTÉS",
            "value": _fmt_num(s.get("actual_heat_kwh"), 1, " kWh"),
            "sub": f"Eltérés: {_fmt_num(s.get('delta_kwh'), 1, ' kWh')} ({delta_pct_str})",
        },
        {
            "label": "PUFFER TARTALÉK & ÜTEM",
            "value": _fmt_num(s.get("current_buffer_kwh"), 1, " kWh"),
            "sub": f"Átlag ürítés: {_fmt_num(s.get('avg_discharge_kw'), 2, ' kW')} • Üzemidő: {_fmt_num(s.get('autonomy_hours'), 1, ' óra')}",
        },
        {
            "label": "NAPELEM (PV) & ÖNELLÁTÁS",
            "value": _fmt_num(s.get("self_sufficiency_pct"), 1, "%"),
            "sub": f"PV: {_fmt_num(s.get('pv_kwh'), 1, ' kWh')} • Import: {_fmt_num(s.get('grid_import_kwh'), 1, ' kWh')}",
        },
    ], st))
    story.append(Spacer(1, 5 * mm))

    labels = [p["label"] for p in series]
    story.append(_bar_chart_drawing(
        title="Tervezett (Modell) hőveszteség vs. Ténylegesen bevitt hőenergia",
        labels=labels,
        series_list=[
            [p["planned_loss_kwh"] for p in series],
            [p["actual_heat_kwh"] for p in series],
        ],
        series_names=["Tervezett (Modell)", "Tény bevitt hő"],
        series_colors=[C_ACCENT, C_AMBER],
        unit="kWh",
    ))
    story.append(Spacer(1, 4 * mm))

    story.append(_bar_chart_drawing(
        title="Puffer átlagos tartalék hő és Napelem (PV) termelés / Házfogyasztás",
        labels=labels,
        series_list=[
            [p["buffer_stored_kwh"] or 0.0 for p in series],
            [p["pv_kwh"] for p in series],
            [p["house_kwh"] for p in series],
        ],
        series_names=["Puffer átlag (kWh)", "PV termelés", "Házfogyasztás"],
        series_colors=[C_RED, C_GREEN, C_PURPLE],
        unit="kWh",
    ))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph("Részletes Terv vs. Tény bontás és tartalék-kihasználás", st["sec"]))
    tbl_data = [[
        Paragraph("<b>Időszak</b>", st["bold"]),
        Paragraph("<b>Terv (kWh)</b>", st["bold"]),
        Paragraph("<b>Tény (kWh)</b>", st["bold"]),
        Paragraph("<b>Eltérés</b>", st["bold"]),
        Paragraph("<b>Fa / Klíma / Dir.</b>", st["bold"]),
        Paragraph("<b>Puffer (kWh)</b>", st["bold"]),
        Paragraph("<b>Ütem (kW)</b>", st["bold"]),
        Paragraph("<b>Kinti °C</b>", st["bold"]),
        Paragraph("<b>PV / Imp.</b>", st["bold"]),
    ]]
    for p in series:
        d_str = f"{p['delta_kwh']:+.1f}" + (f" ({p['delta_pct']:+.0f}%)" if p.get("delta_pct") is not None else "")
        mix_str = f"{_fmt_num(p['wood_heat_kwh'], 1)} / {_fmt_num(p['ac_heat_kwh'], 1)} / {_fmt_num(p['direct_elec_kwh'], 1)}"
        tbl_data.append([
            Paragraph(_esc(p["label"]), st["small"]),
            Paragraph(_fmt_num(p["planned_loss_kwh"], 1), st["small"]),
            Paragraph(_fmt_num(p["actual_heat_kwh"], 1), st["small"]),
            Paragraph(_esc(d_str), st["small"]),
            Paragraph(_esc(mix_str), st["small"]),
            Paragraph(_fmt_num(p["buffer_stored_kwh"], 1), st["small"]),
            Paragraph(_fmt_num(p["discharge_rate_kw"], 2), st["small"]),
            Paragraph(_fmt_num(p["outdoor_temp"], 1, "°"), st["small"]),
            Paragraph(f"{_fmt_num(p['pv_kwh'], 1)} / {_fmt_num(p['grid_import_kwh'], 1)}", st["small"]),
        ])

    tbl_data.append([
        Paragraph("<b>ÖSSZ / ÁTL.</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('planned_loss_kwh'), 1)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('actual_heat_kwh'), 1)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('delta_kwh'), 1)} ({delta_pct_str})</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('wood_heat_kwh'), 1)} / {_fmt_num(s.get('ac_heat_kwh'), 1)} / {_fmt_num(s.get('direct_elec_kwh'), 1)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('avg_buffer_kwh'), 1)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('avg_discharge_kw'), 2)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('avg_outdoor_temp'), 1, '°')}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('pv_kwh'), 1)} / {_fmt_num(s.get('grid_import_kwh'), 1)}</b>", st["bold"]),
    ])

    t = Table(
        tbl_data,
        colWidths=[19 * mm, 17 * mm, 17 * mm, 24 * mm, 32 * mm, 18 * mm, 16 * mm, 14 * mm, 23 * mm],
        repeatRows=1,
    )
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t)

    doc.build(story, canvasmaker=NumberedCanvas)
    pdf_bytes = buf.getvalue()
    fname = f"energetics_riport_{data.get('period', 'weekly')}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/reports/analysis.pdf")
def export_analysis_pdf() -> Response:
    _register_hungarian_fonts()
    d = get_building_energy_analysis(recalc=False)
    rat = d.get("rating") or {}
    ov = rat.get("overall") or {}
    env = rat.get("envelope_only") or {}
    bm = d.get("building_metrics") or {}
    econ = d.get("economics") or rat.get("economics") or {}
    smp = d.get("sampling") or {}
    audit = d.get("envelope_audit") or []
    rooms = d.get("room_ranking") or []
    recs = d.get("recommendations") or []
    address = _get_building_address()
    st = _build_styles()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title="Épületenergetikai Elemzés és Audit Riport",
    )

    story: List[Any] = []
    story.append(_header_banner(
        "Épületenergetikai Elemzés & Fejlesztési Audit",
        f"{address}  •  Fűtött alapterület: {_fmt_num(bm.get('heated_area_m2'), 1, ' m²')} ({_fmt_num(bm.get('heated_volume_m3'), 1, ' m³')})  •  {rat.get('heating_mix_label', '')}",
        st,
    ))
    story.append(Spacer(1, 5 * mm))

    story.append(_kpi_strip([
        {
            "label": "ENERGETIKAI BESOROLÁS",
            "value": f"{ov.get('code', '—')} ({_fmt_num(rat.get('specific_primary_kwh_m2y'), 1)})",
            "sub": f"{ov.get('label', '')} • Burok: {env.get('code', '—')}",
        },
        {
            "label": "HŐVESZTESÉG (H_eff)",
            "value": _fmt_num(bm.get("h_effective_wk"), 1, " W/K"),
            "sub": f"Modell: {_fmt_num(bm.get('h_model_wk'), 1)} • Mért: {_fmt_num(smp.get('measured_h_wk'), 1, ' W/K')}",
        },
        {
            "label": "ÉVES HŐIGÉNY & KÖLTSÉG",
            "value": _fmt_num(rat.get("annual_net_heat_kwh"), 0, " kWh/év"),
            "sub": f"Becsült fűtési díj: {_fmt_ft(econ.get('annual_heating_cost_ft'))}/év",
        },
        {
            "label": "IDŐÁLLANDÓ (τ) & CSÚCS",
            "value": _fmt_num(bm.get("building_time_constant_h"), 1, " óra"),
            "sub": f"-15 °C méretezési csúcs: {_fmt_num(bm.get('design_loss_kw'), 2, ' kW')}",
        },
    ], st))
    story.append(Spacer(1, 5 * mm))

    story.append(_energy_scale_drawing(rat))
    story.append(Spacer(1, 4 * mm))

    # 1. Fűtési rendszerek szerinti energia-, primer- és költségbontás
    story.append(Paragraph("1. Fűtési Rendszerek Szerinti Energia- és Költségbontás", st["sec"]))
    breakdown = econ.get("system_breakdown") or []
    b_rows = [[
        Paragraph("<b>Fűtési rendszer</b>", st["bold"]),
        Paragraph("<b>Arány</b>", st["bold"]),
        Paragraph("<b>Hasznos hő</b>", st["bold"]),
        Paragraph("<b>Tüzelő / Villamos igény</b>", st["bold"]),
        Paragraph("<b>Primer</b>", st["bold"]),
        Paragraph("<b>Hőár</b>", st["bold"]),
        Paragraph("<b>Éves díj</b>", st["bold"]),
    ]]
    for item in breakdown:
        b_rows.append([
            Paragraph(_esc(item.get("name")), st["small"]),
            Paragraph(_fmt_num(item.get("share_pct"), 1, "%"), st["bold"]),
            Paragraph(_fmt_num(item.get("heat_kwh"), 0, " kWh"), st["small"]),
            Paragraph(_esc(item.get("input_detail")), st["small"]),
            Paragraph(_fmt_num(item.get("primary_kwh"), 0, " kWh"), st["small"]),
            Paragraph(_fmt_num(item.get("unit_price_ft_kwh"), 1, " Ft"), st["small"]),
            Paragraph(_fmt_ft(item.get("annual_cost_ft")), st["bold"]),
        ])
    b_rows.append([
        Paragraph("<b>ÖSSZESEN (Fűtés)</b>", st["bold"]),
        Paragraph("<b>100%</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(rat.get('annual_net_heat_kwh'), 0, ' kWh')}</b>", st["bold"]),
        Paragraph(f"<b>PV fedezet: {_fmt_num(econ.get('pv_used_heating_elec_kwh'), 0, ' kWh vill.')} ({_esc(econ.get('pv_mode_label', ''))})</b>", st["small"]),
        Paragraph(f"<b>{_fmt_num(econ.get('heating_primary_kwh'), 0, ' kWh')}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(econ.get('blended_ft_per_kwh'), 1, ' Ft')}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_ft(econ.get('annual_heating_cost_ft'))}</b>", st["bold"]),
    ])
    t_mix = Table(b_rows, colWidths=[45 * mm, 14 * mm, 21 * mm, 44 * mm, 19 * mm, 15 * mm, 22 * mm], repeatRows=1)
    t_mix.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_mix)
    story.append(Paragraph(
        f"Mintavételi bázis: {smp.get('samples_count', 0)} minta ({_fmt_num(smp.get('hours_sampled'), 1, ' óra')}) • "
        f"Mix forrása: {'Automatikus telemetria' if econ.get('mix_source') == 'telemetry_auto' else 'Manuális beállítás'}.",
        st["small"],
    ))
    story.append(Spacer(1, 4 * mm))

    # 2. Épületszerkezeti Audit táblázat
    story.append(Paragraph("2. Épületszerkezeti Audit (KNE Referencia)", st["sec"]))
    r_rows = [[
        Paragraph("<b>Helyiség</b>", st["bold"]),
        Paragraph("<b>Alapterület</b>", st["bold"]),
        Paragraph("<b>Fajlagos</b>", st["bold"]),
        Paragraph("<b>Össz veszteség</b>", st["bold"]),
        Paragraph("<b>-15 °C igény</b>", st["bold"]),
        Paragraph("<b>Fő veszteség</b>", st["bold"]),
    ]]
    for rm in rooms:
        r_rows.append([
            Paragraph(_esc(rm.get("name")), st["body"]),
            Paragraph(_fmt_num(rm.get("area_m2"), 1, " m²"), st["body"]),
            Paragraph(_fmt_num(rm.get("specific_wk_m2"), 2, " W/m²K"), st["bold"]),
            Paragraph(f"{_fmt_num(rm.get('h_total_wk'), 1, ' W/K')} ({_fmt_num(rm.get('share_pct'), 1, '%')})", st["body"]),
            Paragraph(_fmt_num(rm.get("design_loss_w"), 0, " W"), st["body"]),
            Paragraph(_esc(rm.get("dominant_loss")), st["small"]),
        ])
    t_rooms = Table(r_rows, colWidths=[42 * mm, 24 * mm, 28 * mm, 36 * mm, 25 * mm, 25 * mm], repeatRows=1)
    t_rooms.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t_rooms)
    story.append(Spacer(1, 5 * mm))

    # 3. Javaslatok és Megtérülés (ROI)
    story.append(Paragraph("3. Energetikai Fejlesztési Javaslatok & Megtérülési (ROI) Összesítő", st["sec"]))
    prio_hu = {"high": "Magas", "medium": "Közepes", "low": "Alacsony"}
    rec_rows = [[
        Paragraph("<b>Prioritás / Kategória</b>", st["bold"]),
        Paragraph("<b>Javaslat és műszaki tartalom</b>", st["bold"]),
        Paragraph("<b>Megtakarítás / év</b>", st["bold"]),
        Paragraph("<b>Beruházás / ROI</b>", st["bold"]),
    ]]
    for rec in recs:
        roi = rec.get("roi") or {}
        net_cost = roi.get("net_cost_ft") or 0
        pb = roi.get("payback_years")
        roi_str = (
            f"<b>{_fmt_ft(net_cost)}</b><br/>Megtérülés: <b>{_fmt_num(pb, 1, ' év')}</b>"
            if (net_cost > 0 and pb is not None)
            else ("—" if not rec.get("investable") else "Ár nincs megadva")
        )
        save_ft = rec.get("annual_saving_ft") or 0
        save_kwh = rec.get("saved_kwh_y") or 0
        save_txt = (
            f"<b>{_fmt_ft(save_ft)}</b><br/>~{_fmt_num(save_kwh, 0, ' kWh')}"
            if save_ft > 0
            else _esc(rec.get("saving_label", "—"))
        )
        desc_html = (
            f"<b>{_esc(rec.get('title'))}</b><br/>"
            f"<font color='#475569'>{_esc(rec.get('problem'))}</font><br/>"
            f"<b>Lépés:</b> {_esc(rec.get('action'))}"
        )
        rec_rows.append([
            Paragraph(f"<b>{prio_hu.get(rec.get('priority', ''), '—')}</b><br/><font color='#64748b'>{_esc(rec.get('category'))}</font>", st["small"]),
            Paragraph(desc_html, st["small"]),
            Paragraph(save_txt, st["small"]),
            Paragraph(roi_str, st["small"]),
        ])

    t_recs = Table(rec_rows, colWidths=[30 * mm, 92 * mm, 29 * mm, 29 * mm], repeatRows=1)
    t_recs.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(t_recs)

    doc.build(story, canvasmaker=NumberedCanvas)
    pdf_bytes = buf.getvalue()
    fname = f"energetics_elemzes_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
@router.get("/reports/energy-costs.pdf")
def export_energy_costs_pdf(
    granularity: str = Query("monthly"),
    anchor_date: Optional[str] = Query(None),
) -> Response:
    """Generálja az Energiaköltségek & Rezsi Kimutatás PDF-et napi/heti/havi/éves bontásban."""
    _register_hungarian_fonts()
    rep = build_energy_costs_report(granularity=granularity, anchor_date_str=anchor_date)
    tot = rep.get("totals") or {}
    series = rep.get("series") or []
    snap = rep.get("settings_snapshot") or {}
    nar = rep.get("narrative") or {}
    p_sum = rep.get("period_summary") or {}
    bp = rep.get("billing_period") or {}
    address = _get_building_address()
    st = _build_styles()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=f"Energiaköltségek Kimutatás - {rep.get('granularity_label', '')}",
    )

    story: List[Any] = []
    story.append(_header_banner(
        f"Energiaköltségek & Rezsi Kimutatás — {rep.get('granularity_label', '')}",
        f"{address}  •  Időszak: {rep.get('window_label', '')}  •  Elszámolási év: {bp.get('label', '')}  •  Készült: {rep.get('generated_at', '')}",
        st,
    ))
    story.append(Spacer(1, 5 * mm))

    pv_lbl = "Szaldó" if snap.get("elec_pv_billing_mode") == "net" else "Bruttó"
    elec_sub = (
        f"Be: {_fmt_num(tot.get('elec_import_kwh'), 1)} • Ki: {_fmt_num(tot.get('elec_export_kwh'), 1, ' kWh')} (jóváírás: {_fmt_ft(tot.get('elec_export_credit_ft'))})"
        if snap.get("elec_export_enabled")
        else f"Fogyasztás: {_fmt_num(tot.get('elec_import_kwh'), 1, ' kWh')}"
    )
    sew_mode_short = "külön mérő" if snap.get("sewage_mode") == "separate_meter" else "vízóra alapján"

    story.append(_kpi_strip([
        {
            "label": "ÖSSZESÍTETT REZSI (IDŐSZAK)",
            "value": _fmt_ft(tot.get("grand_total_ft")),
            "sub": f"Átlag / aktív egység: {_fmt_ft(tot.get('avg_per_bucket_ft'))}",
        },
        {
            "label": "FÖLDGÁZ & TŰZIFA",
            "value": _fmt_ft((tot.get("gas_cost_ft") or 0) + (tot.get("wood_cost_ft") or 0)),
            "sub": f"Gáz: {_fmt_num(tot.get('gas_m3'), 1, ' m³')} • Fa: {_fmt_num(tot.get('wood_q'), 1, ' q')}",
        },
        {
            "label": f"VILLAMOS ENERGIA ({pv_lbl.upper()})",
            "value": _fmt_ft(tot.get("elec_cost_ft")),
            "sub": elec_sub,
        },
        {
            "label": "VÍZ & SZENNYVÍZ",
            "value": _fmt_ft((tot.get("water_cost_ft") or 0) + (tot.get("sewage_cost_ft") or 0)),
            "sub": f"Víz: {_fmt_num(tot.get('water_m3'), 1, ' m³')} • Szennyvíz ({sew_mode_short}): {_fmt_num(tot.get('sewage_m3'), 1, ' m³')}",
        },
    ], st))
    story.append(Spacer(1, 5 * mm))

    # 1. Szöveges kiértékelés
    story.append(Paragraph("1. Szöveges kiértékelés és fő megállapítások", st["sec"]))
    nar_lines: List[str] = [f"{_esc(p)}" for p in (nar.get("paragraphs") or []) if p]
    hl_items = nar.get("highlights") or []
    if hl_items:
        nar_lines.append(
            "<b>Kiemelések:</b> " + " &nbsp;•&nbsp; ".join(_esc(h) for h in hl_items)
        )
    nar_box = Table(
        [[Paragraph("<br/>".join(nar_lines) or "Nincs szöveges kiértékelés.", st["body"])]],
        colWidths=[180 * mm],
    )
    nar_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), C_BG_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.6, C_BORDER),
        ("LINEBEFORE", (0, 0), (0, -1), 3.0, C_ACCENT),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(nar_box)
    story.append(Spacer(1, 4 * mm))

    # 2. Diagramok
    labels = [p["label"] for p in series]

    cost_series_data: List[List[float]] = []
    cost_series_names: List[str] = []
    cost_series_colors: List[Any] = []
    for enabled_key, field_key, lbl, col in (
        ("gas_enabled", "gas_cost_ft", "Gáz", C_ORANGE),
        ("elec_enabled", "elec_cost_ft", "Villany", C_ACCENT),
        ("wood_enabled", "wood_cost_ft", "Tűzifa", C_GREEN),
        ("water_enabled", "water_cost_ft", "Víz", C_BLUE),
        ("sewage_enabled", "sewage_cost_ft", "Szennyvíz", C_TEAL),
    ):
        if snap.get(enabled_key):
            vals = [float(p.get(field_key) or 0.0) for p in series]
            cost_series_data.append(vals)
            cost_series_names.append(lbl)
            cost_series_colors.append(col)

    if not cost_series_data:
        cost_series_data = [[float(p.get("total_cost_ft") or 0.0) for p in series]]
        cost_series_names = ["Összes rezsi"]
        cost_series_colors = [C_ACCENT]

    story.append(_bar_chart_drawing(
        title="Időszaki energiaköltségek alakulása közművenként (Ft)",
        labels=labels,
        series_list=cost_series_data,
        series_names=cost_series_names,
        series_colors=cost_series_colors,
        unit="Ft",
        height_mm=54.0,
        stacked=True,
    ))
    story.append(Spacer(1, 4 * mm))

    if snap.get("elec_enabled"):
        if snap.get("elec_export_enabled"):
            story.append(_bar_chart_drawing(
                title=f"Villamos energia: Bejövő vételezés vs. Kimenő PV visszatáplálás ({pv_lbl}, kWh)",
                labels=labels,
                series_list=[
                    [float(p.get("elec_import_kwh") or 0.0) for p in series],
                    [float(p.get("elec_export_kwh") or 0.0) for p in series],
                ],
                series_names=["Bejövő (vételezett)", "Kimenő (PV export)"],
                series_colors=[C_ACCENT, C_GREEN],
                unit="kWh",
                height_mm=50.0,
            ))
        else:
            story.append(_bar_chart_drawing(
                title="Villamos energia fogyasztás alakulása (kWh)",
                labels=labels,
                series_list=[[float(p.get("elec_import_kwh") or 0.0) for p in series]],
                series_names=["Villany (bejövő)"],
                series_colors=[C_ACCENT],
                unit="kWh",
                height_mm=46.0,
            ))
        story.append(Spacer(1, 4 * mm))

    vol_series_data: List[List[float]] = []
    vol_series_names: List[str] = []
    vol_series_colors: List[Any] = []
    for enabled_key, field_key, lbl, col in (
        ("gas_enabled", "gas_m3", "Földgáz", C_ORANGE),
        ("water_enabled", "water_m3", "Víz", C_BLUE),
        ("sewage_enabled", "sewage_m3", "Szennyvíz", C_TEAL),
    ):
        if snap.get(enabled_key):
            vals = [float(p.get(field_key) or 0.0) for p in series]
            if any(v > 0.001 for v in vals):
                vol_series_data.append(vals)
                vol_series_names.append(lbl)
                vol_series_colors.append(col)

    if vol_series_data:
        story.append(_bar_chart_drawing(
            title="Térfogat alapú közművek alakulása (m³)",
            labels=labels,
            series_list=vol_series_data,
            series_names=vol_series_names,
            series_colors=vol_series_colors,
            unit="m³",
            height_mm=46.0,
        ))
        story.append(Spacer(1, 4 * mm))

    # 3. Elszámolási év kedvezményes keretei és hibrid források összesítése
    story.append(Paragraph(f"2. Aktuális elszámolási év ({bp.get('label', '—')}) keretei és mérési forrásai", st["sec"]))
    q_rows = [[
        Paragraph("<b>Közmű</b>", st["bold"]),
        Paragraph("<b>Aktív forrás</b>", st["bold"]),
        Paragraph("<b>Előzetes + Kézi + HA</b>", st["bold"]),
        Paragraph("<b>Összesen</b>", st["bold"]),
        Paragraph("<b>Kedvezményes keret / Mód</b>", st["bold"]),
        Paragraph("<b>Éves költség</b>", st["bold"]),
    ]]

    gas_s = p_sum.get("gas") or {}
    if gas_s.get("enabled"):
        g_quota = (
            f"{_fmt_num(gas_s.get('quota_used_pct'), 1, '%')} ({_fmt_num(gas_s.get('total_m3'), 1)} / {_fmt_num(gas_s.get('limit_m3'), 0, ' m³')})"
            if gas_s.get("tier_active")
            else f"Fix ár ({_fmt_num(gas_s.get('price_tier1_ft_per_m3'), 0, ' Ft/m³')})"
        )
        q_rows.append([
            Paragraph("<b>Földgáz</b>", st["small"]),
            Paragraph(_esc(gas_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(gas_s.get('pre_used_m3'), 1)} + {_fmt_num(gas_s.get('manual_part_m3'), 1)} + {_fmt_num(gas_s.get('ha_part_m3'), 1)} m³", st["small"]),
            Paragraph(f"<b>{_fmt_num(gas_s.get('total_m3'), 1, ' m³')}</b>", st["small"]),
            Paragraph(_esc(g_quota), st["small"]),
            Paragraph(f"<b>{_fmt_ft(gas_s.get('total_cost_ft'))}</b>", st["small"]),
        ])

    elec_s = p_sum.get("elec") or {}
    if elec_s.get("enabled"):
        e_quota = (
            f"{_fmt_num(elec_s.get('quota_used_pct'), 1, '%')} ({_fmt_num(elec_s.get('billable_kwh'), 0)} / {_fmt_num(elec_s.get('limit_kwh'), 0, ' kWh')})"
            if elec_s.get("tier_active")
            else f"Fix ár ({_fmt_num(elec_s.get('price_tier1_ft_per_kwh'), 1, ' Ft/kWh')})"
        )
        q_rows.append([
            Paragraph("<b>Villany (bejövő)</b>", st["small"]),
            Paragraph(_esc(elec_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(elec_s.get('pre_used_kwh'), 0)} + {_fmt_num(elec_s.get('manual_part_kwh'), 0)} + {_fmt_num(elec_s.get('ha_part_kwh'), 0)} kWh", st["small"]),
            Paragraph(f"<b>{_fmt_num(elec_s.get('import_total_kwh'), 0, ' kWh')}</b>", st["small"]),
            Paragraph(_esc(e_quota), st["small"]),
            Paragraph(f"<b>{_fmt_ft(elec_s.get('total_cost_ft'))}</b>", st["small"]),
        ])
        exp_s = elec_s.get("export") or {}
        if exp_s.get("enabled"):
            q_rows.append([
                Paragraph("<b>Villany (kimenő PV)</b>", st["small"]),
                Paragraph(_esc(exp_s.get("active_source") or "—"), st["small"]),
                Paragraph(f"{_fmt_num(exp_s.get('pre_used_kwh'), 0)} + {_fmt_num(exp_s.get('manual_part_kwh'), 0)} + {_fmt_num(exp_s.get('ha_part_kwh'), 0)} kWh", st["small"]),
                Paragraph(f"<b>{_fmt_num(exp_s.get('total_kwh'), 0, ' kWh')}</b>", st["small"]),
                Paragraph(f"{pv_lbl} • {_fmt_num(elec_s.get('export_price_ft_per_kwh'), 1, ' Ft/kWh')}", st["small"]),
                Paragraph(f"-{_fmt_ft(elec_s.get('export_credit_ft'))}", st["small"]),
            ])

    wood_s = p_sum.get("wood") or {}
    if wood_s.get("enabled"):
        q_rows.append([
            Paragraph("<b>Tűzifa / Biomassza</b>", st["small"]),
            Paragraph(_esc(wood_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(wood_s.get('pre_used_q'), 1)} + {_fmt_num(wood_s.get('measured_q'), 1)} q", st["small"]),
            Paragraph(f"<b>{_fmt_num(wood_s.get('total_q'), 1, ' q')}</b>", st["small"]),
            Paragraph(f"{_fmt_num(wood_s.get('price_ft_per_q'), 0, ' Ft/q')} • {_fmt_num(wood_s.get('ft_per_kwh'), 1, ' Ft/kWh')}", st["small"]),
            Paragraph(f"<b>{_fmt_ft(wood_s.get('total_cost_ft'))}</b>", st["small"]),
        ])

    water_s = p_sum.get("water") or {}
    if water_s.get("enabled"):
        q_rows.append([
            Paragraph("<b>Víz</b>", st["small"]),
            Paragraph(_esc(water_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(water_s.get('pre_used_m3'), 1)} + {_fmt_num(water_s.get('manual_part_m3'), 1)} + {_fmt_num(water_s.get('ha_part_m3'), 1)} m³", st["small"]),
            Paragraph(f"<b>{_fmt_num(water_s.get('total_m3'), 1, ' m³')}</b>", st["small"]),
            Paragraph(f"{_fmt_num(water_s.get('water_price_ft_per_m3'), 0, ' Ft/m³')}", st["small"]),
            Paragraph(f"<b>{_fmt_ft(water_s.get('total_cost_ft'))}</b>", st["small"]),
        ])

    sew_s = p_sum.get("sewage") or {}
    if sew_s.get("enabled"):
        q_rows.append([
            Paragraph("<b>Szennyvíz</b>", st["small"]),
            Paragraph(_esc(sew_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(sew_s.get('pre_used_m3'), 1)} + {_fmt_num(sew_s.get('manual_part_m3'), 1)} + {_fmt_num(sew_s.get('ha_part_m3'), 1)} m³", st["small"]),
            Paragraph(f"<b>{_fmt_num(sew_s.get('total_m3'), 1, ' m³')}</b>", st["small"]),
            Paragraph(f"{_esc(sew_s.get('mode_label'))} • {_fmt_num(sew_s.get('price_ft_per_m3'), 0, ' Ft/m³')}", st["small"]),
            Paragraph(f"<b>{_fmt_ft(sew_s.get('total_cost_ft'))}</b>", st["small"]),
        ])

    t_quota = Table(q_rows, colWidths=[27 * mm, 39 * mm, 33 * mm, 21 * mm, 38 * mm, 22 * mm], repeatRows=1)
    t_quota.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_quota)
    story.append(Spacer(1, 5 * mm))

    # 4. Részletes idősoros táblázat
    story.append(Paragraph(f"3. Részletes költség- és fogyasztási táblázat ({rep.get('granularity_label', '')})", st["sec"]))
    tbl_data = [[
        Paragraph("<b>Időszak</b>", st["bold"]),
        Paragraph("<b>Gáz (m³ / Ft)</b>", st["bold"]),
        Paragraph("<b>Villany be / ki</b>", st["bold"]),
        Paragraph("<b>Villany (Ft)</b>", st["bold"]),
        Paragraph("<b>Tűzifa (q / Ft)</b>", st["bold"]),
        Paragraph("<b>Víz (m³ / Ft)</b>", st["bold"]),
        Paragraph("<b>Szennyvíz</b>", st["bold"]),
        Paragraph("<b>Összesen</b>", st["bold"]),
        Paragraph("<b>Forrás</b>", st["bold"]),
    ]]

    for p in series:
        gas_cell = f"{_fmt_num(p['gas_m3'], 1)} m³<br/>{_fmt_ft(p['gas_cost_ft'])}" if snap.get("gas_enabled") else "—"
        if snap.get("elec_enabled"):
            elec_kwh_cell = (
                f"{_fmt_num(p['elec_import_kwh'], 1)} / {_fmt_num(p['elec_export_kwh'], 1)} kWh"
                if snap.get("elec_export_enabled")
                else f"{_fmt_num(p['elec_import_kwh'], 1, ' kWh')}"
            )
            elec_ft_cell = _fmt_ft(p["elec_cost_ft"])
        else:
            elec_kwh_cell = "—"
            elec_ft_cell = "—"
        wood_cell = f"{_fmt_num(p['wood_q'], 1)} q<br/>{_fmt_ft(p['wood_cost_ft'])}" if snap.get("wood_enabled") else "—"
        water_cell = f"{_fmt_num(p['water_m3'], 1)} m³<br/>{_fmt_ft(p['water_cost_ft'])}" if snap.get("water_enabled") else "—"
        sew_cell = f"{_fmt_num(p['sewage_m3'], 1)} m³<br/>{_fmt_ft(p['sewage_cost_ft'])}" if snap.get("sewage_enabled") else "—"

        tbl_data.append([
            Paragraph(_esc(p["label"]), st["small"]),
            Paragraph(gas_cell, st["small"]),
            Paragraph(elec_kwh_cell, st["small"]),
            Paragraph(elec_ft_cell, st["small"]),
            Paragraph(wood_cell, st["small"]),
            Paragraph(water_cell, st["small"]),
            Paragraph(sew_cell, st["small"]),
            Paragraph(f"<b>{_fmt_ft(p['total_cost_ft'])}</b>", st["small"]),
            Paragraph(_esc(p.get("source_tag") or "—"), st["small"]),
        ])

    tbl_data.append([
        Paragraph("<b>ÖSSZESEN</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(tot.get('gas_m3'), 1)} m³<br/>{_fmt_ft(tot.get('gas_cost_ft'))}</b>" if snap.get("gas_enabled") else "—", st["small"]),
        Paragraph(
            f"<b>{_fmt_num(tot.get('elec_import_kwh'), 1)} / {_fmt_num(tot.get('elec_export_kwh'), 1)} kWh</b>"
            if (snap.get("elec_enabled") and snap.get("elec_export_enabled"))
            else (f"<b>{_fmt_num(tot.get('elec_import_kwh'), 1, ' kWh')}</b>" if snap.get("elec_enabled") else "—"),
            st["small"],
        ),
        Paragraph(f"<b>{_fmt_ft(tot.get('elec_cost_ft'))}</b>" if snap.get("elec_enabled") else "—", st["small"]),
        Paragraph(f"<b>{_fmt_num(tot.get('wood_q'), 1)} q<br/>{_fmt_ft(tot.get('wood_cost_ft'))}</b>" if snap.get("wood_enabled") else "—", st["small"]),
        Paragraph(f"<b>{_fmt_num(tot.get('water_m3'), 1)} m³<br/>{_fmt_ft(tot.get('water_cost_ft'))}</b>" if snap.get("water_enabled") else "—", st["small"]),
        Paragraph(f"<b>{_fmt_num(tot.get('sewage_m3'), 1)} m³<br/>{_fmt_ft(tot.get('sewage_cost_ft'))}</b>" if snap.get("sewage_enabled") else "—", st["small"]),
        Paragraph(f"<b>{_fmt_ft(tot.get('grand_total_ft'))}</b>", st["bold"]),
        Paragraph("", st["small"]),
    ])

    t_det = Table(
        tbl_data,
        colWidths=[19 * mm, 21 * mm, 24 * mm, 19 * mm, 20 * mm, 20 * mm, 21 * mm, 22 * mm, 14 * mm],
        repeatRows=1,
    )
    t_det.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), 2.8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2.8),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_det)

    doc.build(story, canvasmaker=NumberedCanvas)
    pdf_bytes = buf.getvalue()
    fname = f"energetics_rezsi_{rep.get('granularity', 'monthly')}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
