"""Render a printable invoice with ReportLab."""

from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, Table

from .models import Invoice, decimal_text

INK = colors.HexColor("#17253B")
MUTED = colors.HexColor("#475569")
LINE = colors.HexColor("#D9E2ED")
ACCENT = colors.HexColor("#EAF3F8")
BODY = ParagraphStyle("Body", fontName="Helvetica", fontSize=10, leading=14, textColor=INK)
LABEL = ParagraphStyle("Label", parent=BODY, fontName="Helvetica-Bold", fontSize=9, textColor=MUTED)
TITLE = ParagraphStyle("Title", parent=BODY, fontName="Helvetica-Bold", fontSize=29, leading=34)


def _text(value: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(value), style)


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.line(42, 43, A4[0] - 42, 43)
    canvas.setFont("Helvetica", 9)
    canvas.setFillColor(MUTED)
    canvas.drawString(42, 29, doc.title)
    canvas.drawRightString(A4[0] - 42, 29, f"Page {doc.page}")
    canvas.restoreState()


def invoice_pdf(invoice: Invoice, as_of: date) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(
        output, pagesize=A4, title=f"Invoice {invoice.number}", author=invoice.seller,
        leftMargin=36, rightMargin=36, topMargin=42, bottomMargin=57,
    )
    width = document.width - 12  # Default frame padding on both sides.
    parties = Table(
        [
            [_text("FROM", LABEL), _text("BILL TO", LABEL)],
            [_text(invoice.seller), _text(invoice.customer)],
            [_text("ISSUED", LABEL), _text("DUE", LABEL)],
            [_text(invoice.issued.isoformat()), _text(invoice.due.isoformat())],
        ],
        colWidths=[width / 2] * 2,
        style=[("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)],
    )
    items = [["Description", "Quantity", "Unit price", f"Amount ({invoice.currency})"]]
    items.extend(
        [_text(item.description), decimal_text(item.quantity),
         f"{item.unit_price:,.2f}", f"{item.total:,.2f}"]
        for item in invoice.items
    )
    rate = decimal_text(invoice.tax_rate)
    amounts = [
        ("Subtotal", invoice.subtotal), (f"Tax ({rate}%)", invoice.tax),
        ("Total", invoice.total), (f"Paid through {as_of.isoformat()}", invoice.paid(as_of)),
        ("Balance due", invoice.balance(as_of)),
    ]
    totals = Table(
        [[label, f"{invoice.currency} {amount:,.2f}"] for label, amount in amounts],
        colWidths=[146, 150], hAlign="RIGHT",
        style=[
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), ACCENT),
        ],
    )
    items.append([totals, "", "", ""])
    lines = LongTable(
        items, colWidths=[width - 245, 63, 78, 104], repeatRows=1,
        style=[
            ("BACKGROUND", (0, 0), (-1, 0), INK),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LINEBELOW", (0, 1), (-1, -2), 0.5, LINE),
            ("SPAN", (0, -1), (-1, -1)),
            ("ALIGN", (0, -1), (-1, -1), "RIGHT"),
            ("RIGHTPADDING", (0, -1), (-1, -1), 0),
            ("TOPPADDING", (0, -1), (-1, -1), 16),
            ("NOSPLIT", (0, -2), (-1, -1)),
        ],
    )
    story = [
        _text("Invoice", TITLE), _text(invoice.number, LABEL), Spacer(1, 19),
        parties, Spacer(1, 18), lines,
    ]
    document.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return output.getvalue()
