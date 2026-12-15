"""PDF rendering of an AnalyticalReport.

Built from the report's structured sections (not by parsing its Markdown), so
tables and code blocks are typeset properly. Uses only ReportLab's built-in
fonts so it renders identically everywhere without bundled font files.
"""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.core.formatting import format_number
from app.reports.analytical_report import METHODOLOGY, AnalyticalReport

INK = colors.HexColor("#18181B")
MUTED = colors.HexColor("#71717A")
RULE = colors.HexColor("#E4E4E7")
SURFACE = colors.HexColor("#F4F4F5")
ACCENT = colors.HexColor("#0F766E")

_BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=9.5, leading=14, textColor=INK, alignment=TA_LEFT)
STYLES = {
    "title": ParagraphStyle("title", parent=_BASE, fontName="Helvetica-Bold", fontSize=22, leading=27),
    "meta": ParagraphStyle("meta", parent=_BASE, fontSize=9, textColor=MUTED, spaceBefore=4),
    "h2": ParagraphStyle(
        "h2", parent=_BASE, fontName="Helvetica-Bold", fontSize=13, leading=17, spaceBefore=16, spaceAfter=6
    ),
    "h3": ParagraphStyle(
        "h3", parent=_BASE, fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=3
    ),
    "body": ParagraphStyle("body", parent=_BASE, spaceAfter=6),
    "bullet": ParagraphStyle("bullet", parent=_BASE, leftIndent=10, bulletIndent=0, spaceAfter=3),
    "cell": ParagraphStyle("cell", parent=_BASE, fontSize=8.5, leading=11),
    "cell_head": ParagraphStyle("cell_head", parent=_BASE, fontName="Helvetica-Bold", fontSize=8.5, leading=11),
    "code": ParagraphStyle(
        "code",
        parent=_BASE,
        fontName="Courier",
        fontSize=7.8,
        leading=10,
        textColor=INK,
        backColor=SURFACE,
        borderPadding=6,
        spaceBefore=2,
        spaceAfter=10,
    ),
}


def _p(text: object, style: str = "body") -> Paragraph:
    return Paragraph(escape(str(text if text is not None else "")), STYLES[style])


def _table(
    header: list[str], rows: list[list[object]], widths: list[float], numeric_cols: tuple[int, ...] = ()
) -> Table:
    def cell(value: object, col: int, head: bool = False) -> Paragraph:
        style = STYLES["cell_head" if head else "cell"]
        if col in numeric_cols:
            style = ParagraphStyle(f"{style.name}_r", parent=style, alignment=TA_RIGHT)
        return Paragraph(escape(str(value if value is not None else "")), style)

    data = [[cell(h, i, head=True) for i, h in enumerate(header)]]
    data += [[cell(v, i) for i, v in enumerate(row)] for row in rows]
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, RULE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 12 * mm, doc.title)
    canvas.drawRightString(A4[0] - doc.rightMargin, 12 * mm, f"Page {doc.page}")
    canvas.restoreState()


def render_report_pdf(report: AnalyticalReport) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=22 * mm,
        title=report.display_title,
        author="Veridex",
    )
    width = A4[0] - 40 * mm
    s = report.sections
    ov, dq, stats = s.get("overview", {}), s.get("data_quality", {}), s.get("descriptive_statistics", {})
    qa_list = s.get("questions_answered", [])

    story: list = [
        _p(report.display_title, "title"),
        _p(f"{report.project_name}  ·  {report.dataset_name}  ·  Generated {report.generated_at}", "meta"),
        Spacer(1, 8),
        HRFlowable(width="100%", thickness=1.2, color=ACCENT, spaceAfter=4),
        _p("Summary", "h2"),
        _p(ov.get("summary", "")),
    ]
    for qa in [q for q in qa_list if q.get("success") and q.get("insight")][:5]:
        story.append(Paragraph(escape(qa["insight"]), STYLES["bullet"], bulletText="•"))

    story.append(_p("Questions answered", "h2"))
    if not qa_list:
        story.append(_p("No questions have been answered for this dataset yet."))
    for qa in qa_list:
        block = [_p(qa.get("question"), "h3"), _p(qa.get("insight") or "No answer was produced.")]
        if qa.get("sql"):
            block.append(Preformatted(qa["sql"], STYLES["code"], maxLineLength=110))
        story.append(KeepTogether(block))

    story += [
        _p("Dataset overview", "h2"),
        _table(
            ["Property", "Value"],
            [
                ["Rows", format_number(ov.get("row_count"))],
                ["Columns", format_number(ov.get("column_count"))],
                ["Primary key candidate", ov.get("primary_key") or "None detected"],
                ["Likely target variables", ", ".join(ov.get("target_variables", [])) or "None detected"],
            ],
            [width * 0.4, width * 0.6],
        ),
        _p("Data quality", "h2"),
        _p(dq.get("summary", "")),
    ]
    for w in dq.get("warnings", []):
        story.append(
            Paragraph(
                f"<b>{escape(str(w.get('severity', 'info')).capitalize())}:</b> {escape(str(w.get('message', '')))}",
                STYLES["bullet"],
                bulletText="•",
            )
        )

    columns = stats.get("columns", [])
    story += [_p("Numeric columns", "h2"), _p(stats.get("summary", ""))]
    if columns:
        story.append(
            _table(
                ["Column", "Mean", "Min", "Max", "Outliers"],
                [
                    [
                        c.get("name"),
                        format_number(c.get("mean")),
                        format_number(c.get("min")),
                        format_number(c.get("max")),
                        format_number(c.get("outliers", 0)),
                    ]
                    for c in columns[:25]
                ],
                [width * 0.32, width * 0.17, width * 0.17, width * 0.17, width * 0.17],
                numeric_cols=(1, 2, 3, 4),
            )
        )

    story += [
        _p("Trends", "h2"),
        _p(s.get("trends", {}).get("summary", "")),
        _p("Outliers", "h2"),
        _p(s.get("anomalies", {}).get("summary", "")),
        _p("Query audit trail", "h2"),
    ]
    queries = s.get("sql_queries", [])
    if queries:
        story.append(
            _table(
                ["Question", "Execution time", "Repairs"],
                [[q.get("question"), f"{q.get('execution_time_ms', 0)} ms", q.get("retry_count", 0)] for q in queries],
                [width * 0.64, width * 0.2, width * 0.16],
                numeric_cols=(1, 2),
            )
        )
    else:
        story.append(_p("No SQL queries were executed for this report."))

    story += [
        _p("Methodology and limitations", "h2"),
        _p(METHODOLOGY),
        _p(s.get("governance", {}).get("summary", "")),
    ]

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()
