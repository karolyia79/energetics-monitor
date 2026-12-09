import io
import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Query, Request, Response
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
from web_ui.i18n import get_currency, get_request_lang, translate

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


def _fmt_num(val: Any, digits: int = 1, suffix: str = "", lang: str = "hu") -> str:
    if val is None:
        return "—"
    try:
        num = float(val)
        if str(lang).lower().startswith("hu"):
            s = f"{num:,.{digits}f}".replace(",", " ").replace(".", ",")
        else:
            s = f"{num:,.{digits}f}"
        return f"{s}{suffix}"
    except (TypeError, ValueError):
        return "—"


def _cur_digits(default_ft: int = 1) -> int:
    c = get_currency().lower()
    return default_ft if c in ("ft", "huf", "jpy", "krw") else 2


def _fmt_ft(val: Any, lang: str = "hu") -> str:
    if val is None:
        return "—"
    try:
        sep = " " if str(lang).lower().startswith("hu") else ","
        return f"{int(round(float(val))):,} {get_currency()}".replace(",", sep)
    except (TypeError, ValueError):
        return "—"


def _get_building_address(lang: str = "hu") -> str:
    default_addr = translate("pdf.default_address", lang)
    conn = get_db()
    try:
        row = conn.execute("SELECT address FROM building_settings LIMIT 1").fetchone()
        return str(row["address"]).strip() if (row and row["address"]) else default_addr
    except Exception:
        return default_addr
    finally:
        conn.close()


class NumberedCanvas(pdf_canvas.Canvas):
    lang = "hu"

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
        now_fmt = "%Y.%m.%d. %H:%M" if str(self.lang).lower().startswith("hu") else "%Y-%m-%d %H:%M"
        now_str = datetime.now().strftime(now_fmt)
        self.drawString(15 * mm, 9 * mm, translate("pdf.footer_left", self.lang, now=now_str))
        self.drawRightString(
            A4[0] - 15 * mm,
            9 * mm,
            translate("pdf.footer_page", self.lang, page=self._pageNumber, total=total_pages),
        )
        self.restoreState()


def _make_numbered_canvas(lang: str):
    class _LocalizedCanvas(NumberedCanvas):
        pass

    _LocalizedCanvas.lang = lang
    return _LocalizedCanvas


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
    lang: str = "hu",
) -> Drawing:
    w = width_mm * mm
    h = height_mm * mm
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, fillColor=C_BG_LIGHT, strokeColor=C_BORDER, strokeWidth=0.5, rx=4, ry=4))
    d.add(String(8 * mm, h - 7 * mm, title, fontName=FONT_BOLD, fontSize=8.8, fillColor=C_NAVY))

    lx = w - 8 * mm
    for name, col in reversed(list(zip(series_names, series_colors))):
        txt_w = pdfmetrics.stringWidth(name, FONT_REGULAR, 7.0)
        lx -= txt_w
        d.add(String(lx, h - 6.8 * mm, name, fontName=FONT_REGULAR, fontSize=7.0, fillColor=C_SLATE))
        lx -= 4.2 * mm
        d.add(Rect(lx, h - 7.1 * mm, 3 * mm, 3 * mm, fillColor=col, strokeColor=None))
        lx -= 4 * mm

    if not labels or not series_list:
        d.add(String(w / 2.0 - 25 * mm, h / 2.0, translate("pdf.chart_empty", lang), fontName=FONT_REGULAR, fontSize=8, fillColor=C_MUTED))
        return d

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


def _energy_scale_drawing(rating: Dict[str, Any], lang: str = "hu") -> Drawing:
    w = 180 * mm
    h = 62 * mm
    d = Drawing(w, h)
    d.add(Rect(0, 0, w, h, fillColor=C_BG_LIGHT, strokeColor=C_BORDER, strokeWidth=0.5, rx=4, ry=4))
    d.add(String(6 * mm, h - 6.5 * mm, translate("pdf.scale.title", lang), fontName=FONT_BOLD, fontSize=8.5, fillColor=C_NAVY))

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
            d.add(String(marker_x, y + 1.1 * mm, translate("pdf.scale.overall", lang, val=_fmt_num(ov_val, 1, lang=lang)), fontName=FONT_BOLD, fontSize=7.3, fillColor=C_NAVY))
            marker_x += 55 * mm
        if is_env and not is_ov:
            d.add(String(marker_x, y + 1.1 * mm, translate("pdf.scale.envelope", lang, val=_fmt_num(env_val, 1, lang=lang)), fontName=FONT_REGULAR, fontSize=7.0, fillColor=C_SLATE))

    return d


@router.get("/reports/charts.pdf")
def export_charts_pdf(request: Request, period: str = Query("weekly")) -> Response:
    _register_hungarian_fonts()
    lang = get_request_lang(request)
    t = lambda k, **kw: translate(k, lang, **kw)
    data = build_charts_payload(period=period, lang=lang)
    s = data.get("summary") or {}
    series = data.get("series") or []
    address = _get_building_address(lang)
    st = _build_styles()
    period_lbl = data.get("period_label") or t(f"charts.period.{period}")
    u_hr = t("pdf.unit_hour")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=t("pdf.charts.doc_title", period=period_lbl),
    )

    story: List[Any] = []
    story.append(_header_banner(
        t("pdf.charts.banner_title", period=period_lbl),
        t("pdf.charts.banner_sub", addr=address, pts=s.get("points_count", 0), gen=data.get("generated_at", "")),
        st,
    ))
    story.append(Spacer(1, 5 * mm))

    delta_pct_str = f"{s['delta_pct']:+.1f}%" if s.get("delta_pct") is not None else "—"
    story.append(_kpi_strip([
        {
            "label": t("pdf.charts.kpi1_lbl"),
            "value": _fmt_num(s.get("planned_loss_kwh"), 1, " kWh", lang),
            "sub": t("pdf.charts.kpi1_sub", val=_fmt_num(s.get("seasonal_plan_kwh"), 1, " kWh", lang)),
        },
        {
            "label": t("pdf.charts.kpi2_lbl"),
            "value": _fmt_num(s.get("actual_heat_kwh"), 1, " kWh", lang),
            "sub": t("pdf.charts.kpi2_sub", delta=_fmt_num(s.get("delta_kwh"), 1, " kWh", lang), pct=delta_pct_str),
        },
        {
            "label": t("pdf.charts.kpi3_lbl"),
            "value": _fmt_num(s.get("current_buffer_kwh"), 1, " kWh", lang),
            "sub": t("pdf.charts.kpi3_sub", rate=_fmt_num(s.get("avg_discharge_kw"), 2, " kW", lang), auto=_fmt_num(s.get("autonomy_hours"), 1, u_hr, lang)),
        },
        {
            "label": t("pdf.charts.kpi4_lbl"),
            "value": _fmt_num(s.get("self_sufficiency_pct"), 1, "%", lang),
            "sub": t("pdf.charts.kpi4_sub", pv=_fmt_num(s.get("pv_kwh"), 1, " kWh", lang), imp=_fmt_num(s.get("grid_import_kwh"), 1, " kWh", lang)),
        },
    ], st))
    story.append(Spacer(1, 5 * mm))

    labels = [p["label"] for p in series]
    story.append(_bar_chart_drawing(
        title=t("pdf.charts.ch1_title"),
        labels=labels,
        series_list=[
            [p["planned_loss_kwh"] for p in series],
            [p["actual_heat_kwh"] for p in series],
        ],
        series_names=[t("pdf.charts.ch1_s1"), t("pdf.charts.ch1_s2")],
        series_colors=[C_ACCENT, C_AMBER],
        unit="kWh",
        lang=lang,
    ))
    story.append(Spacer(1, 4 * mm))

    story.append(_bar_chart_drawing(
        title=t("pdf.charts.ch2_title"),
        labels=labels,
        series_list=[
            [p["buffer_stored_kwh"] or 0.0 for p in series],
            [p["pv_kwh"] for p in series],
            [p["house_kwh"] for p in series],
        ],
        series_names=[t("pdf.charts.ch2_s1"), t("pdf.charts.ch2_s2"), t("pdf.charts.ch2_s3")],
        series_colors=[C_RED, C_GREEN, C_PURPLE],
        unit="kWh",
        lang=lang,
    ))
    story.append(Spacer(1, 5 * mm))

    story.append(Paragraph(t("pdf.charts.sec_table"), st["sec"]))
    tbl_data = [[
        Paragraph(f"<b>{_esc(t('pdf.charts.col_period'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_plan'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_actual'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_delta'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_mix'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_buf'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_rate'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_out'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.charts.col_pv_imp'))}</b>", st["bold"]),
    ]]
    for p in series:
        d_str = f"{p['delta_kwh']:+.1f}" + (f" ({p['delta_pct']:+.0f}%)" if p.get("delta_pct") is not None else "")
        mix_str = f"{_fmt_num(p['wood_heat_kwh'], 1, lang=lang)} / {_fmt_num(p['ac_heat_kwh'], 1, lang=lang)} / {_fmt_num(p['direct_elec_kwh'], 1, lang=lang)}"
        tbl_data.append([
            Paragraph(_esc(p["label"]), st["small"]),
            Paragraph(_fmt_num(p["planned_loss_kwh"], 1, lang=lang), st["small"]),
            Paragraph(_fmt_num(p["actual_heat_kwh"], 1, lang=lang), st["small"]),
            Paragraph(_esc(d_str), st["small"]),
            Paragraph(_esc(mix_str), st["small"]),
            Paragraph(_fmt_num(p["buffer_stored_kwh"], 1, lang=lang), st["small"]),
            Paragraph(_fmt_num(p["discharge_rate_kw"], 2, lang=lang), st["small"]),
            Paragraph(_fmt_num(p["outdoor_temp"], 1, "°", lang), st["small"]),
            Paragraph(f"{_fmt_num(p['pv_kwh'], 1, lang=lang)} / {_fmt_num(p['grid_import_kwh'], 1, lang=lang)}", st["small"]),
        ])

    tbl_data.append([
        Paragraph(f"<b>{_esc(t('pdf.charts.sum_avg'))}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('planned_loss_kwh'), 1, lang=lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('actual_heat_kwh'), 1, lang=lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('delta_kwh'), 1, lang=lang)} ({delta_pct_str})</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('wood_heat_kwh'), 1, lang=lang)} / {_fmt_num(s.get('ac_heat_kwh'), 1, lang=lang)} / {_fmt_num(s.get('direct_elec_kwh'), 1, lang=lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('avg_buffer_kwh'), 1, lang=lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('avg_discharge_kw'), 2, lang=lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('avg_outdoor_temp'), 1, '°', lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(s.get('pv_kwh'), 1, lang=lang)} / {_fmt_num(s.get('grid_import_kwh'), 1, lang=lang)}</b>", st["bold"]),
    ])

    t_tbl = Table(
        tbl_data,
        colWidths=[19 * mm, 17 * mm, 17 * mm, 24 * mm, 32 * mm, 18 * mm, 16 * mm, 14 * mm, 23 * mm],
        repeatRows=1,
    )
    t_tbl.setStyle(TableStyle([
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
    story.append(t_tbl)

    doc.build(story, canvasmaker=_make_numbered_canvas(lang))
    pdf_bytes = buf.getvalue()
    prefix = "energetics_report" if not str(lang).startswith("hu") else "energetics_riport"
    fname = f"{prefix}_{data.get('period', 'weekly')}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/reports/analysis.pdf")
def export_analysis_pdf(request: Request) -> Response:
    _register_hungarian_fonts()
    lang = get_request_lang(request)
    t = lambda k, **kw: translate(k, lang, **kw)
    d = get_building_energy_analysis(recalc=False, lang=lang)
    rat = d.get("rating") or {}
    ov = rat.get("overall") or {}
    env = rat.get("envelope_only") or {}
    bm = d.get("building_metrics") or {}
    econ = d.get("economics") or rat.get("economics") or {}
    smp = d.get("sampling") or {}
    rooms = d.get("room_ranking") or []
    recs = d.get("recommendations") or []
    address = _get_building_address(lang)
    st = _build_styles()
    u_hr = t("pdf.unit_hour")
    u_yr = t("pdf.unit_year")
    u_kwhy = t("pdf.unit_kwh_y")
    u_kwhe = t("pdf.unit_kwh_elec")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=t("pdf.analysis.doc_title"),
    )

    story: List[Any] = []
    story.append(_header_banner(
        t("pdf.analysis.banner_title"),
        t(
            "pdf.analysis.banner_sub",
            addr=address,
            area=_fmt_num(bm.get("heated_area_m2"), 1, " m²", lang),
            vol=_fmt_num(bm.get("heated_volume_m3"), 1, " m³", lang),
            mix=rat.get("heating_mix_label", ""),
        ),
        st,
    ))
    story.append(Spacer(1, 5 * mm))

    story.append(_kpi_strip([
        {
            "label": t("pdf.analysis.kpi1_lbl"),
            "value": f"{ov.get('code', '—')} ({_fmt_num(rat.get('specific_primary_kwh_m2y'), 1, lang=lang)})",
            "sub": t("pdf.analysis.kpi1_sub", lbl=ov.get("label", ""), env=env.get("code", "—")),
        },
        {
            "label": t("pdf.analysis.kpi2_lbl"),
            "value": _fmt_num(bm.get("h_effective_wk"), 1, " W/K", lang),
            "sub": t("pdf.analysis.kpi2_sub", model=_fmt_num(bm.get("h_model_wk"), 1, lang=lang), meas=_fmt_num(smp.get("measured_h_wk"), 1, " W/K", lang)),
        },
        {
            "label": t("pdf.analysis.kpi3_lbl"),
            "value": _fmt_num(rat.get("annual_net_heat_kwh"), 0, u_kwhy, lang),
            "sub": t("pdf.analysis.kpi3_sub", cost=_fmt_ft(econ.get("annual_heating_cost_ft"), lang)),
        },
        {
            "label": t("pdf.analysis.kpi4_lbl"),
            "value": _fmt_num(bm.get("building_time_constant_h"), 1, u_hr, lang),
            "sub": t("pdf.analysis.kpi4_sub", peak=_fmt_num(bm.get("design_loss_kw"), 2, " kW", lang)),
        },
    ], st))
    story.append(Spacer(1, 5 * mm))

    story.append(_energy_scale_drawing(rat, lang=lang))
    story.append(Spacer(1, 4 * mm))

    # 1. Fűtési rendszerek szerinti energia-, primer- és költségbontás
    story.append(Paragraph(t("pdf.analysis.sec1"), st["sec"]))
    breakdown = econ.get("system_breakdown") or []
    b_rows = [[
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_sys'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_share'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_heat'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_input'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_prim'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_price'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_cost'))}</b>", st["bold"]),
    ]]
    for item in breakdown:
        b_rows.append([
            Paragraph(_esc(item.get("name")), st["small"]),
            Paragraph(_fmt_num(item.get("share_pct"), 1, "%", lang), st["bold"]),
            Paragraph(_fmt_num(item.get("heat_kwh"), 0, " kWh", lang), st["small"]),
            Paragraph(_esc(item.get("input_detail")), st["small"]),
            Paragraph(_fmt_num(item.get("primary_kwh"), 0, " kWh", lang), st["small"]),
            Paragraph(_fmt_num(item.get("unit_price_ft_kwh"), _cur_digits(1), f" {get_currency()}", lang), st["small"]),
            Paragraph(_fmt_ft(item.get("annual_cost_ft"), lang), st["bold"]),
        ])
    b_rows.append([
        Paragraph(f"<b>{_esc(t('pdf.analysis.sum_heating'))}</b>", st["bold"]),
        Paragraph("<b>100%</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(rat.get('annual_net_heat_kwh'), 0, ' kWh', lang)}</b>", st["bold"]),
        Paragraph(
            f"<b>{_esc(t('pdf.analysis.pv_cover', val=_fmt_num(econ.get('pv_used_heating_elec_kwh'), 0, u_kwhe, lang), mode=econ.get('pv_mode_label', '')))}</b>",
            st["small"],
        ),
        Paragraph(f"<b>{_fmt_num(econ.get('heating_primary_kwh'), 0, ' kWh', lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_num(econ.get('blended_ft_per_kwh'), _cur_digits(1), f' {get_currency()}', lang)}</b>", st["bold"]),
        Paragraph(f"<b>{_fmt_ft(econ.get('annual_heating_cost_ft'), lang)}</b>", st["bold"]),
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
    mix_src_lbl = t("pdf.analysis.mix_auto") if econ.get("mix_source") == "telemetry_auto" else t("pdf.analysis.mix_manual")
    story.append(Paragraph(
        _esc(t("pdf.analysis.sampling_note", cnt=smp.get("samples_count", 0), hrs=_fmt_num(smp.get("hours_sampled"), 1, u_hr, lang), src=mix_src_lbl)),
        st["small"],
    ))
    story.append(Spacer(1, 4 * mm))

    # 2. Helyiségek hőveszteségi rangsora
    story.append(Paragraph(t("pdf.analysis.sec2"), st["sec"]))
    r_rows = [[
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_room'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_area'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_spec'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_tot_loss'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_design'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_dom'))}</b>", st["bold"]),
    ]]
    for rm in rooms:
        r_rows.append([
            Paragraph(_esc(rm.get("name")), st["body"]),
            Paragraph(_fmt_num(rm.get("area_m2"), 1, " m²", lang), st["body"]),
            Paragraph(_fmt_num(rm.get("specific_wk_m2"), 2, " W/m²K", lang), st["bold"]),
            Paragraph(f"{_fmt_num(rm.get('h_total_wk'), 1, ' W/K', lang)} ({_fmt_num(rm.get('share_pct'), 1, '%', lang)})", st["body"]),
            Paragraph(_fmt_num(rm.get("design_loss_w"), 0, " W", lang), st["body"]),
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
    story.append(Paragraph(t("pdf.analysis.sec3"), st["sec"]))
    prio_map = {
        "high": t("pdf.analysis.prio_high"),
        "medium": t("pdf.analysis.prio_med"),
        "low": t("pdf.analysis.prio_low"),
    }
    rec_rows = [[
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_prio'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_rec'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_save'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.analysis.col_roi'))}</b>", st["bold"]),
    ]]
    for rec in recs:
        roi = rec.get("roi") or {}
        net_cost = roi.get("net_cost_ft") or 0
        pb = roi.get("payback_years")
        roi_str = (
            f"<b>{_fmt_ft(net_cost, lang)}</b><br/>{_esc(t('pdf.analysis.payback_lbl'))} <b>{_fmt_num(pb, 1, u_yr, lang)}</b>"
            if (net_cost > 0 and pb is not None)
            else ("—" if not rec.get("investable") else _esc(t("pdf.analysis.no_price")))
        )
        save_ft = rec.get("annual_saving_ft") or 0
        save_kwh = rec.get("saved_kwh_y") or 0
        save_txt = (
            f"<b>{_fmt_ft(save_ft, lang)}</b><br/>~{_fmt_num(save_kwh, 0, ' kWh', lang)}"
            if save_ft > 0
            else _esc(rec.get("saving_label", "—"))
        )
        desc_html = (
            f"<b>{_esc(rec.get('title'))}</b><br/>"
            f"<font color='#475569'>{_esc(rec.get('problem'))}</font><br/>"
            f"<b>{_esc(t('pdf.analysis.step_lbl'))}</b> {_esc(rec.get('action'))}"
        )
        rec_rows.append([
            Paragraph(f"<b>{_esc(prio_map.get(rec.get('priority', ''), '—'))}</b><br/><font color='#64748b'>{_esc(rec.get('category'))}</font>", st["small"]),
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

    doc.build(story, canvasmaker=_make_numbered_canvas(lang))
    pdf_bytes = buf.getvalue()
    prefix = "energetics_analysis" if not str(lang).startswith("hu") else "energetics_elemzes"
    fname = f"{prefix}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/reports/energy-costs.pdf")
def export_energy_costs_pdf(
    request: Request,
    granularity: str = Query("monthly"),
    anchor_date: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    days: Optional[int] = Query(None),
) -> Response:
    """Generálja az Energiaköltségek & Rezsi Kimutatás PDF-et napi/heti/havi/éves vagy egyéni bontásban."""
    _register_hungarian_fonts()
    lang = get_request_lang(request)
    t = lambda k, **kw: translate(k, lang, **kw)
    rep = build_energy_costs_report(
        granularity=granularity,
        anchor_date_str=anchor_date,
        start_date_str=start_date,
        end_date_str=end_date,
        days=days,
        lang=lang,
    )
    tot = rep.get("totals") or {}
    series = rep.get("series") or []
    snap = rep.get("settings_snapshot") or {}
    nar = rep.get("narrative") or {}
    p_sum = rep.get("period_summary") or {}
    bp = rep.get("billing_period") or {}
    claims_sum = rep.get("export_claims_summary") or {}
    address = _get_building_address(lang)
    st = _build_styles()

    gran_key = rep.get("granularity") or granularity
    gran_lbl = t(f"charts.period.{gran_key}") if gran_key in ("daily", "weekly", "monthly", "yearly") else (rep.get("granularity_label") or "")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=18 * mm,
        title=t("pdf.ec.doc_title", gran=gran_lbl),
    )

    story: List[Any] = []
    story.append(_header_banner(
        t("pdf.ec.banner_title", gran=gran_lbl),
        t("pdf.ec.banner_sub", addr=address, win=rep.get("window_label", ""), bp=bp.get("label", ""), gen=rep.get("generated_at", "")),
        st,
    ))
    story.append(Spacer(1, 5 * mm))

    pv_mode = str(snap.get("elec_pv_billing_mode") or "gross")
    pv_lbl = t("pdf.ec.pv_net") if pv_mode == "net" else t("pdf.ec.pv_gross")
    is_gross_export = bool(snap.get("elec_enabled") and snap.get("elec_export_enabled") and pv_mode == "gross")

    elec_tot_kwh = float(tot.get("elec_total_kwh") if tot.get("elec_total_kwh") is not None else (tot.get("elec_import_kwh") or 0.0))
    elec_heat_kwh = float(tot.get("elec_heating_kwh") or 0.0)
    elec_cool_kwh = float(tot.get("elec_cooling_kwh") or 0.0)
    elec_heat_pct = float(tot.get("elec_heating_share_pct") or 0.0)
    elec_cool_pct = float(tot.get("elec_cooling_share_pct") or 0.0)

    if snap.get("elec_export_enabled"):
        elec_sub = t(
            "ec.rep.elec_sub_exp",
            tot=_fmt_num(elec_tot_kwh, 1, lang=lang),
            heat=_fmt_num(elec_heat_kwh, 1, lang=lang),
            cool=_fmt_num(elec_cool_kwh, 1, lang=lang),
            imp=_fmt_num(tot.get("elec_import_kwh"), 0, lang=lang),
            exp=_fmt_num(tot.get("elec_export_kwh"), 0, lang=lang),
        )
    else:
        elec_sub = t(
            "ec.rep.elec_sub_noexp",
            tot=_fmt_num(elec_tot_kwh, 1, " kWh", lang),
            heat=_fmt_num(elec_heat_kwh, 1, lang=lang),
            pct=_fmt_num(elec_heat_pct, 0, "%", lang),
            cool=_fmt_num(elec_cool_kwh, 1, " kWh", lang),
        )

    hvac_sub_parts = []
    if snap.get("elec_enabled"):
        hvac_sub_parts.append(t("ec.rep.hvac_elec_sub", val=_fmt_ft(tot.get("hvac_elec_cost_ft"), lang)))
    if snap.get("wood_enabled"):
        hvac_sub_parts.append(t("ec.rep.hvac_wood_sub", q=_fmt_num(tot.get("wood_q"), 1, " q", lang), ft=_fmt_ft(tot.get("wood_cost_ft"), lang)))
    if snap.get("gas_enabled"):
        hvac_sub_parts.append(t("ec.rep.hvac_gas_sub", val=_fmt_ft(tot.get("gas_heating_cost_ft"), lang)))
    hvac_sub = " • ".join(hvac_sub_parts) or t("ec.rep.kpi_hvac_none")

    sew_mode_short = t("pdf.ec.sew_sep") if snap.get("sewage_mode") == "separate_meter" else t("pdf.ec.sew_mir")
    ws_sub_parts = []
    if snap.get("water_enabled"):
        ws_sub_parts.append(t("ec.rep.ws_water", val=_fmt_num(tot.get("water_m3"), 1, " m³", lang)))
    if snap.get("sewage_enabled"):
        ws_sub_parts.append(f"{t('ec.util.sewage')} ({sew_mode_short}): {_fmt_num(tot.get('sewage_m3'), 1, ' m³', lang)}")
    ws_sub = " • ".join(ws_sub_parts) or t("ec.rep.kpi_water_none")

    story.append(_kpi_strip([
        {
            "label": t("pdf.ec.kpi1_lbl"),
            "value": _fmt_ft(tot.get("grand_total_ft"), lang),
            "sub": t("pdf.ec.kpi1_sub", val=_fmt_ft(tot.get("avg_per_bucket_ft"), lang)),
        },
        {
            "label": t("pdf.ec.kpi2_lbl"),
            "value": _fmt_ft(tot.get("hvac_total_cost_ft"), lang),
            "sub": hvac_sub,
        },
        {
            "label": t("pdf.ec.kpi3_lbl", mode=pv_lbl.upper()),
            "value": _fmt_ft(tot.get("elec_cost_ft"), lang),
            "sub": elec_sub,
        },
        {
            "label": t("pdf.ec.kpi4_lbl"),
            "value": _fmt_ft((tot.get("water_cost_ft") or 0) + (tot.get("sewage_cost_ft") or 0), lang),
            "sub": ws_sub,
        },
    ], st))
    story.append(Spacer(1, 5 * mm))

    # 1. Szöveges kiértékelés
    story.append(Paragraph(t("pdf.ec.sec1"), st["sec"]))
    nar_lines: List[str] = [f"{_esc(p)}" for p in (nar.get("paragraphs") or []) if p]
    hl_items = nar.get("highlights") or []
    if hl_items:
        nar_lines.append(
            f"<b>{_esc(t('pdf.ec.highlights_lbl'))}</b> " + " &nbsp;•&nbsp; ".join(_esc(h) for h in hl_items)
        )
    nar_box = Table(
        [[Paragraph("<br/>".join(nar_lines) or _esc(t("pdf.ec.no_narrative")), st["body"])]],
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
        ("gas_enabled", "gas_cost_ft", t("roi.lbl.gas"), C_ORANGE),
        ("elec_enabled", "elec_cost_ft", t("roi.lbl.elec"), C_ACCENT),
        ("wood_enabled", "wood_cost_ft", t("ec.util.wood"), C_GREEN),
        ("water_enabled", "water_cost_ft", t("ec.util.water"), C_BLUE),
        ("sewage_enabled", "sewage_cost_ft", t("ec.util.sewage"), C_TEAL),
    ):
        if snap.get(enabled_key):
            vals = [float(p.get(field_key) or 0.0) for p in series]
            cost_series_data.append(vals)
            cost_series_names.append(lbl)
            cost_series_colors.append(col)

    if not cost_series_data:
        cost_series_data = [[float(p.get("total_cost_ft") or 0.0) for p in series]]
        cost_series_names = [t("ec.rep.leg_total")]
        cost_series_colors = [C_ACCENT]

    story.append(_bar_chart_drawing(
        title=t("pdf.ec.ch_costs_title"),
        labels=labels,
        series_list=cost_series_data,
        series_names=cost_series_names,
        series_colors=cost_series_colors,
        unit=get_currency(),
        height_mm=54.0,
        stacked=True,
        lang=lang,
    ))
    story.append(Spacer(1, 4 * mm))

    if snap.get("elec_enabled"):
        elec_total_series = [
            float(p.get("elec_total_kwh") if p.get("elec_total_kwh") is not None else (p.get("elec_import_kwh") or 0.0))
            for p in series
        ]
        elec_heat_series = [float(p.get("elec_heating_kwh") or 0.0) for p in series]
        elec_cool_series = [float(p.get("elec_cooling_kwh") or 0.0) for p in series]
        has_cooling = any(v > 0.05 for v in elec_cool_series)

        elec_series_list = [elec_total_series, elec_heat_series]
        elec_names = [t("ec.rep.leg_all_elec"), t("ec.rep.leg_heat_elec")]
        elec_colors = [C_ACCENT, C_AMBER]
        if has_cooling:
            elec_series_list.append(elec_cool_series)
            elec_names.append(t("ec.rep.leg_cool_elec"))
            elec_colors.append(C_PURPLE)
        if snap.get("elec_export_enabled"):
            elec_series_list.append([float(p.get("elec_export_kwh") or 0.0) for p in series])
            elec_names.append(t("ec.rep.leg_pv_out"))
            elec_colors.append(C_GREEN)

        story.append(_bar_chart_drawing(
            title=t("pdf.ec.ch_elec_title", mode=pv_lbl),
            labels=labels,
            series_list=elec_series_list,
            series_names=elec_names,
            series_colors=elec_colors,
            unit="kWh",
            height_mm=50.0,
            lang=lang,
        ))
        story.append(Spacer(1, 4 * mm))

    vol_series_data: List[List[float]] = []
    vol_series_names: List[str] = []
    vol_series_colors: List[Any] = []
    for enabled_key, field_key, lbl, col in (
        ("gas_enabled", "gas_m3", t("ec.util.gas"), C_ORANGE),
        ("water_enabled", "water_m3", t("ec.util.water"), C_BLUE),
        ("sewage_enabled", "sewage_m3", t("ec.util.sewage"), C_TEAL),
    ):
        if snap.get(enabled_key):
            vals = [float(p.get(field_key) or 0.0) for p in series]
            if any(v > 0.001 for v in vals):
                vol_series_data.append(vals)
                vol_series_names.append(lbl)
                vol_series_colors.append(col)

    if vol_series_data:
        story.append(_bar_chart_drawing(
            title=t("pdf.ec.ch_vol_title"),
            labels=labels,
            series_list=vol_series_data,
            series_names=vol_series_names,
            series_colors=vol_series_colors,
            unit="m³",
            height_mm=46.0,
            lang=lang,
        ))
        story.append(Spacer(1, 4 * mm))

    # 3. Elszámolási év kedvezményes keretei és hibrid források összesítése
    story.append(Paragraph(t("pdf.ec.sec2", bp=bp.get("label", "—")), st["sec"]))
    q_rows = [[
        Paragraph(f"<b>{_esc(t('pdf.ec.q_util'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.ec.q_src'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.ec.q_parts'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.ec.q_total'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.ec.q_quota'))}</b>", st["bold"]),
        Paragraph(f"<b>{_esc(t('pdf.ec.q_cost'))}</b>", st["bold"]),
    ]]

    gas_s = p_sum.get("gas") or {}
    if gas_s.get("enabled"):
        g_quota = (
            f"{_fmt_num(gas_s.get('quota_used_pct'), 1, '%', lang)} ({_fmt_num(gas_s.get('total_m3'), 1, lang=lang)} / {_fmt_num(gas_s.get('limit_m3'), 0, ' m³', lang)})"
            if gas_s.get("tier_active")
            else t("pdf.ec.flat_price", price=_fmt_num(gas_s.get("price_tier1_ft_per_m3"), _cur_digits(0), f" {get_currency()}/m³", lang))
        )
        q_rows.append([
            Paragraph(f"<b>{_esc(t('ec.util.gas'))}</b>", st["small"]),
            Paragraph(_esc(gas_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(gas_s.get('pre_used_m3'), 1, lang=lang)} + {_fmt_num(gas_s.get('manual_part_m3'), 1, lang=lang)} + {_fmt_num(gas_s.get('ha_part_m3'), 1, lang=lang)} m³", st["small"]),
            Paragraph(f"<b>{_fmt_num(gas_s.get('total_m3'), 1, ' m³', lang)}</b>", st["small"]),
            Paragraph(_esc(g_quota), st["small"]),
            Paragraph(f"<b>{_fmt_ft(gas_s.get('total_cost_ft'), lang)}</b>", st["small"]),
        ])

    elec_s = p_sum.get("elec") or {}
    if elec_s.get("enabled"):
        e_quota = (
            f"{_fmt_num(elec_s.get('quota_used_pct'), 1, '%', lang)} ({_fmt_num(elec_s.get('billable_kwh'), 0, lang=lang)} / {_fmt_num(elec_s.get('limit_kwh'), 0, ' kWh', lang)})"
            if elec_s.get("tier_active")
            else t("pdf.ec.flat_price", price=_fmt_num(elec_s.get("price_tier1_ft_per_kwh"), _cur_digits(1), f" {get_currency()}/kWh", lang))
        )
        q_rows.append([
            Paragraph(f"<b>{_esc(t('ec.util.elec'))}</b>", st["small"]),
            Paragraph(_esc(elec_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(elec_s.get('pre_used_kwh'), 0, lang=lang)} + {_fmt_num(elec_s.get('manual_part_kwh'), 0, lang=lang)} + {_fmt_num(elec_s.get('ha_part_kwh'), 0, lang=lang)} kWh", st["small"]),
            Paragraph(f"<b>{_fmt_num(elec_s.get('import_total_kwh'), 0, ' kWh', lang)}</b>", st["small"]),
            Paragraph(_esc(e_quota), st["small"]),
            Paragraph(f"<b>{_fmt_ft(elec_s.get('total_cost_ft'), lang)}</b>", st["small"]),
        ])
        exp_s = elec_s.get("export") or {}
        if exp_s.get("enabled"):
            exp_mode_desc = (
                f"{_esc(pv_lbl)} • {_fmt_num(elec_s.get('export_price_ft_per_kwh'), _cur_digits(1), f' {get_currency()}/kWh', lang)}<br/>"
                + _esc(t("pdf.ec.exp_claimed_line", cl=_fmt_num(elec_s.get("export_claimed_kwh"), 0, " kWh", lang), uncl=_fmt_num(elec_s.get("export_unclaimed_kwh"), 0, " kWh", lang)))
                if pv_mode == "gross"
                else f"{_esc(pv_lbl)} • {_fmt_num(elec_s.get('export_price_ft_per_kwh'), _cur_digits(1), f' {get_currency()}/kWh', lang)}"
            )
            q_rows.append([
                Paragraph(f"<b>{_esc(t('ec.util.elec_export'))}</b>", st["small"]),
                Paragraph(_esc(exp_s.get("active_source") or "—"), st["small"]),
                Paragraph(f"{_fmt_num(exp_s.get('pre_used_kwh'), 0, lang=lang)} + {_fmt_num(exp_s.get('manual_part_kwh'), 0, lang=lang)} + {_fmt_num(exp_s.get('ha_part_kwh'), 0, lang=lang)} kWh", st["small"]),
                Paragraph(f"<b>{_fmt_num(exp_s.get('total_kwh'), 0, ' kWh', lang)}</b>", st["small"]),
                Paragraph(exp_mode_desc, st["small"]),
                Paragraph(f"-{_fmt_ft(elec_s.get('export_credit_ft'), lang)}", st["small"]),
            ])

    wood_s = p_sum.get("wood") or {}
    if wood_s.get("enabled"):
        q_rows.append([
            Paragraph(f"<b>{_esc(t('ec.util.wood'))}</b>", st["small"]),
            Paragraph(_esc(wood_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(wood_s.get('pre_used_q'), 1, lang=lang)} + {_fmt_num(wood_s.get('measured_q'), 1, lang=lang)} q", st["small"]),
            Paragraph(f"<b>{_fmt_num(wood_s.get('total_q'), 1, ' q', lang)}</b>", st["small"]),
            Paragraph(f"{_fmt_num(wood_s.get('price_ft_per_q'), _cur_digits(0), f' {get_currency()}/q', lang)} • {_fmt_num(wood_s.get('ft_per_kwh'), _cur_digits(1), f' {get_currency()}/kWh', lang)}", st["small"]),
            Paragraph(f"<b>{_fmt_ft(wood_s.get('total_cost_ft'), lang)}</b>", st["small"]),
        ])

    water_s = p_sum.get("water") or {}
    if water_s.get("enabled"):
        q_rows.append([
            Paragraph(f"<b>{_esc(t('ec.util.water'))}</b>", st["small"]),
            Paragraph(_esc(water_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(water_s.get('pre_used_m3'), 1, lang=lang)} + {_fmt_num(water_s.get('manual_part_m3'), 1, lang=lang)} + {_fmt_num(water_s.get('ha_part_m3'), 1, lang=lang)} m³", st["small"]),
            Paragraph(f"<b>{_fmt_num(water_s.get('total_m3'), 1, ' m³', lang)}</b>", st["small"]),
            Paragraph(f"{_fmt_num(water_s.get('water_price_ft_per_m3'), _cur_digits(0), f' {get_currency()}/m³', lang)}", st["small"]),
            Paragraph(f"<b>{_fmt_ft(water_s.get('total_cost_ft'), lang)}</b>", st["small"]),
        ])

    sew_s = p_sum.get("sewage") or {}
    if sew_s.get("enabled"):
        q_rows.append([
            Paragraph(f"<b>{_esc(t('ec.util.sewage'))}</b>", st["small"]),
            Paragraph(_esc(sew_s.get("active_source") or "—"), st["small"]),
            Paragraph(f"{_fmt_num(sew_s.get('pre_used_m3'), 1, lang=lang)} + {_fmt_num(sew_s.get('manual_part_m3'), 1, lang=lang)} + {_fmt_num(sew_s.get('ha_part_m3'), 1, lang=lang)} m³", st["small"]),
            Paragraph(f"<b>{_fmt_num(sew_s.get('total_m3'), 1, ' m³', lang)}</b>", st["small"]),
            Paragraph(f"{_esc(sew_s.get('mode_label'))} • {_fmt_num(sew_s.get('price_ft_per_m3'), _cur_digits(0), f' {get_currency()}/m³', lang)}", st["small"]),
            Paragraph(f"<b>{_fmt_ft(sew_s.get('total_cost_ft'), lang)}</b>", st["small"]),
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
    story.append(Paragraph(t("pdf.ec.sec3", gran=gran_lbl), st["sec"]))

    if is_gross_export and float(claims_sum.get("total_export_kwh") or 0.0) > 0.05:
        claim_banner = Table(
            [[
                Paragraph(
                    t(
                        "pdf.ec.claim_banner_html",
                        ck=_fmt_num(claims_sum.get("claimed_kwh"), 1, " kWh", lang),
                        cf=_fmt_ft(claims_sum.get("claimed_ft"), lang),
                        uk=_fmt_num(claims_sum.get("unclaimed_kwh"), 1, " kWh", lang),
                        uf=_fmt_ft(claims_sum.get("unclaimed_ft"), lang),
                    ),
                    st["small"],
                )
            ]],
            colWidths=[180 * mm],
        )
        claim_banner.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), C_BG_CARD),
            ("BOX", (0, 0), (-1, -1), 0.4, C_BORDER),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(claim_banner)
        story.append(Spacer(1, 2.5 * mm))

    show_claimed_col = bool(is_gross_export and rep.get("granularity") == "monthly")

    col_specs: List[Dict[str, Any]] = [
        {"key": "label", "title": t("pdf.charts.col_period"), "weight": 15.0},
    ]
    if snap.get("gas_enabled"):
        col_specs.append({"key": "gas", "title": t("pdf.ec.col_gas"), "weight": 16.0})
    if snap.get("elec_enabled"):
        col_specs.append({
            "key": "elec_total",
            "title": t("pdf.ec.col_elec_exp") if snap.get("elec_export_enabled") else t("pdf.ec.col_elec"),
            "weight": 23.0,
        })
        col_specs.append({"key": "elec_heat", "title": t("pdf.ec.col_eheat"), "weight": 14.0})
        col_specs.append({"key": "elec_cool", "title": t("pdf.ec.col_ecool"), "weight": 13.0})
        col_specs.append({"key": "hvac_mech", "title": t("pdf.ec.col_mech"), "weight": 16.0})
        if show_claimed_col:
            col_specs.append({"key": "claimed", "title": t("pdf.ec.col_claimed"), "weight": 11.0})
    if snap.get("wood_enabled"):
        col_specs.append({"key": "wood", "title": t("pdf.ec.col_wood"), "weight": 16.0})
    if snap.get("water_enabled"):
        col_specs.append({"key": "water", "title": t("pdf.ec.col_water"), "weight": 15.0})
    if snap.get("sewage_enabled"):
        col_specs.append({"key": "sewage", "title": t("pdf.ec.col_sew"), "weight": 16.0})
    col_specs.append({"key": "hvac_total", "title": t("pdf.ec.col_hvac"), "weight": 17.0})
    col_specs.append({"key": "total", "title": t("pdf.ec.col_total"), "weight": 18.0})
    col_specs.append({"key": "source", "title": t("pdf.ec.col_source"), "weight": 11.0})

    total_w = sum(c["weight"] for c in col_specs)
    col_widths = [(180.0 * c["weight"] / total_w) * mm for c in col_specs]

    dense_tbl = len(col_specs) >= 11
    cell_st = ParagraphStyle(
        "DetCellHu",
        parent=st["small"],
        fontSize=6.3 if dense_tbl else 7.1,
        leading=8.2 if dense_tbl else 9.4,
    )
    hdr_st = ParagraphStyle(
        "DetHdrHu",
        parent=st["bold"],
        fontSize=6.5 if dense_tbl else 7.4,
        leading=8.4 if dense_tbl else 9.5,
    )

    tbl_data: List[List[Any]] = [
        [Paragraph(f"<b>{c['title']}</b>", hdr_st) for c in col_specs]
    ]

    for p in series:
        row_cells: List[Any] = []
        p_etot = float(p.get("elec_total_kwh") if p.get("elec_total_kwh") is not None else (p.get("elec_import_kwh") or 0.0))
        p_eheat = float(p.get("elec_heating_kwh") or 0.0)
        p_ecool = float(p.get("elec_cooling_kwh") or 0.0)
        p_hpct = float(p.get("elec_heating_share_pct") or 0.0)
        p_cpct = float(p.get("elec_cooling_share_pct") or 0.0)
        p_eout = float(p.get("elec_export_kwh") or 0.0)

        for c in col_specs:
            k = c["key"]
            if k == "label":
                row_cells.append(Paragraph(_esc(p["label"]), cell_st))
            elif k == "gas":
                row_cells.append(Paragraph(f"{_fmt_num(p['gas_m3'], 1, lang=lang)} m³<br/>{_fmt_ft(p['gas_cost_ft'], lang)}", cell_st))
            elif k == "elec_total":
                if snap.get("elec_export_enabled"):
                    cell_txt = (
                        f"<b>{_fmt_num(p_etot, 1, ' kWh', lang)}</b><br/>"
                        f"{_fmt_num(p['elec_import_kwh'], 1, lang=lang)} / {_fmt_num(p_eout, 1, lang=lang)}<br/>"
                        f"<font color='#475569'>{_fmt_ft(p['elec_cost_ft'], lang)}</font>"
                    )
                else:
                    cell_txt = (
                        f"<b>{_fmt_num(p_etot, 1, ' kWh', lang)}</b><br/>"
                        f"<font color='#475569'>{_fmt_ft(p['elec_cost_ft'], lang)}</font>"
                    )
                row_cells.append(Paragraph(cell_txt, cell_st))
            elif k == "elec_heat":
                pct_txt = f"<br/>({_fmt_num(p_hpct, 0, '%', lang)})" if p_eheat > 0.05 else ""
                row_cells.append(Paragraph(f"{_fmt_num(p_eheat, 1, ' kWh', lang)}{pct_txt}", cell_st))
            elif k == "elec_cool":
                pct_txt = f"<br/>({_fmt_num(p_cpct, 0, '%', lang)})" if p_ecool > 0.05 else ""
                row_cells.append(Paragraph(f"{_fmt_num(p_ecool, 1, ' kWh', lang)}{pct_txt}", cell_st))
            elif k == "hvac_mech":
                row_cells.append(Paragraph(
                    f"{_fmt_num(p.get('elec_mech_kwh', 0), 1, ' kWh', lang)}<br/>({_fmt_ft(p.get('mech_elec_cost_ft', 0), lang)})",
                    cell_st,
                ))
            elif k == "claimed":
                if p_eout <= 0.05:
                    row_cells.append(Paragraph("—", cell_st))
                elif p.get("export_claimed"):
                    row_cells.append(Paragraph(f"<font color='#16a34a'><b>{_esc(t('pdf.ec.yes'))}</b></font>", cell_st))
                else:
                    row_cells.append(Paragraph(f"<font color='#d97706'>{_esc(t('pdf.ec.no'))}</font>", cell_st))
            elif k == "wood":
                row_cells.append(Paragraph(f"{_fmt_num(p['wood_q'], 1, lang=lang)} q<br/>{_fmt_ft(p['wood_cost_ft'], lang)}", cell_st))
            elif k == "water":
                row_cells.append(Paragraph(f"{_fmt_num(p['water_m3'], 1, lang=lang)} m³<br/>{_fmt_ft(p['water_cost_ft'], lang)}", cell_st))
            elif k == "sewage":
                row_cells.append(Paragraph(f"{_fmt_num(p['sewage_m3'], 1, lang=lang)} m³<br/>{_fmt_ft(p['sewage_cost_ft'], lang)}", cell_st))
            elif k == "hvac_total":
                row_cells.append(Paragraph(f"<b>{_fmt_ft(p.get('hvac_total_cost_ft', 0), lang)}</b>", cell_st))
            elif k == "total":
                row_cells.append(Paragraph(f"<b>{_fmt_ft(p['total_cost_ft'], lang)}</b>", cell_st))
            elif k == "source":
                row_cells.append(Paragraph(_esc(p.get("source_tag") or "—"), cell_st))
        tbl_data.append(row_cells)

    sum_cells: List[Any] = []
    for c in col_specs:
        k = c["key"]
        if k == "label":
            sum_cells.append(Paragraph(f"<b>{_esc(t('ec.rep.sum_row'))}</b>", hdr_st))
        elif k == "gas":
            sum_cells.append(Paragraph(f"<b>{_fmt_num(tot.get('gas_m3'), 1, lang=lang)} m³<br/>{_fmt_ft(tot.get('gas_cost_ft'), lang)}</b>", cell_st))
        elif k == "elec_total":
            if snap.get("elec_export_enabled"):
                sum_cells.append(Paragraph(
                    f"<b>{_fmt_num(elec_tot_kwh, 1, ' kWh', lang)}<br/>{_fmt_num(tot.get('elec_import_kwh'), 1, lang=lang)} / {_fmt_num(tot.get('elec_export_kwh'), 1, lang=lang)}<br/>{_fmt_ft(tot.get('elec_cost_ft'), lang)}</b>",
                    cell_st,
                ))
            else:
                sum_cells.append(Paragraph(f"<b>{_fmt_num(elec_tot_kwh, 1, ' kWh', lang)}<br/>{_fmt_ft(tot.get('elec_cost_ft'), lang)}</b>", cell_st))
        elif k == "elec_heat":
            pct_txt = f"<br/>({_fmt_num(elec_heat_pct, 0, '%', lang)})" if elec_heat_kwh > 0.05 else ""
            sum_cells.append(Paragraph(f"<b>{_fmt_num(elec_heat_kwh, 1, ' kWh', lang)}{pct_txt}</b>", cell_st))
        elif k == "elec_cool":
            pct_txt = f"<br/>({_fmt_num(elec_cool_pct, 0, '%', lang)})" if elec_cool_kwh > 0.05 else ""
            sum_cells.append(Paragraph(f"<b>{_fmt_num(elec_cool_kwh, 1, ' kWh', lang)}{pct_txt}</b>", cell_st))
        elif k == "hvac_mech":
            sum_cells.append(Paragraph(
                f"<b>{_fmt_num(tot.get('elec_mech_kwh', 0), 1, ' kWh', lang)}<br/>({_fmt_ft(tot.get('mech_elec_cost_ft', 0), lang)})</b>",
                cell_st,
            ))
        elif k == "claimed":
            c_cnt = int(claims_sum.get("claimed_months_count") or 0)
            u_cnt = int(claims_sum.get("unclaimed_months_count") or 0)
            sum_cells.append(Paragraph(f"<b>{c_cnt}/{c_cnt + u_cnt}</b>", cell_st))
        elif k == "wood":
            sum_cells.append(Paragraph(f"<b>{_fmt_num(tot.get('wood_q'), 1, lang=lang)} q<br/>{_fmt_ft(tot.get('wood_cost_ft'), lang)}</b>", cell_st))
        elif k == "water":
            sum_cells.append(Paragraph(f"<b>{_fmt_num(tot.get('water_m3'), 1, lang=lang)} m³<br/>{_fmt_ft(tot.get('water_cost_ft'), lang)}</b>", cell_st))
        elif k == "sewage":
            sum_cells.append(Paragraph(f"<b>{_fmt_num(tot.get('sewage_m3'), 1, lang=lang)} m³<br/>{_fmt_ft(tot.get('sewage_cost_ft'), lang)}</b>", cell_st))
        elif k == "hvac_total":
            sum_cells.append(Paragraph(f"<b>{_fmt_ft(tot.get('hvac_total_cost_ft', 0), lang)}</b>", hdr_st))
        elif k == "total":
            sum_cells.append(Paragraph(f"<b>{_fmt_ft(tot.get('grand_total_ft'), lang)}</b>", hdr_st))
        elif k == "source":
            sum_cells.append(Paragraph("", cell_st))
    tbl_data.append(sum_cells)

    pad_h = 2.0 if dense_tbl else 2.6
    t_det = Table(tbl_data, colWidths=col_widths, repeatRows=1)
    t_det.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), C_BG_CARD),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e2e8f0")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, C_BG_LIGHT]),
        ("GRID", (0, 0), (-1, -1), 0.35, C_BORDER),
        ("LEFTPADDING", (0, 0), (-1, -1), pad_h),
        ("RIGHTPADDING", (0, 0), (-1, -1), pad_h),
        ("TOPPADDING", (0, 0), (-1, -1), 3.0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.0),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(t_det)

    doc.build(story, canvasmaker=_make_numbered_canvas(lang))
    pdf_bytes = buf.getvalue()
    prefix = "energetics_costs" if not str(lang).startswith("hu") else "energetics_rezsi"
    fname = f"{prefix}_{rep.get('granularity', 'monthly')}_{datetime.now().strftime('%Y%m%d')}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
