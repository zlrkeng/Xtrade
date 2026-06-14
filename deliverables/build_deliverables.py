"""Build PDF + DOCX deliverables from XTRADE_UPGRADE_REPORT.md.

NotebookLM accepts all three (md, pdf, docx) as sources. The PDF is
produced via ReportLab Platypus with custom paragraph/code styles; the
DOCX is produced via python-docx. Both renderers parse the markdown
line-by-line — sufficient for the report's structure (headings, tables,
fenced code blocks, simple emphasis).
"""
from __future__ import annotations

import re
from pathlib import Path

# ─── ReportLab (PDF) ────────────────────────────────────────────────────────
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, Preformatted,
    PageBreak, KeepTogether,
)

# ─── python-docx (DOCX) ─────────────────────────────────────────────────────
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.shared import Pt, RGBColor, Inches


HERE = Path(__file__).parent
SRC_MD = HERE / "XTRADE_UPGRADE_REPORT.md"


# ─── Markdown -> structured blocks ──────────────────────────────────────────

def parse_markdown(text: str) -> list[dict]:
    """Yield a list of structured blocks: heading, para, table, code, hr.

    Block schema:
      {"type": "heading", "level": int, "text": str}
      {"type": "para",    "text": str}
      {"type": "table",   "rows": list[list[str]]}
      {"type": "code",    "lang": str, "lines": list[str]}
      {"type": "hr"}
      {"type": "bullet",  "text": str}
    """
    blocks: list[dict] = []
    lines = text.splitlines()
    i = 0
    n = len(lines)

    def flush_para(buf):
        if buf:
            blocks.append({"type": "para", "text": " ".join(buf).strip()})

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # Horizontal rule
        if re.fullmatch(r"-{3,}|_{3,}|\*{3,}", stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Headings
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            blocks.append({"type": "heading", "level": len(m.group(1)),
                            "text": m.group(2).strip()})
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # skip closing ```
            blocks.append({"type": "code", "lang": lang, "lines": code_lines})
            continue

        # Table (line starts with `|` and the next line is a `|---|...|` separator)
        if stripped.startswith("|") and i + 1 < n and re.fullmatch(
                r"\|[\s:|\-]+\|", lines[i + 1].strip()):
            header = _split_row(stripped)
            rows = [header]
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                rows.append(_split_row(lines[i].strip()))
                i += 1
            blocks.append({"type": "table", "rows": rows})
            continue

        # Bullets
        if re.match(r"^\s*[-*]\s+", line):
            text = re.sub(r"^\s*[-*]\s+", "", line)
            blocks.append({"type": "bullet", "text": text.strip()})
            i += 1
            continue

        # Numbered list — rendered as bullet for simplicity
        if re.match(r"^\s*\d+\.\s+", line):
            text = re.sub(r"^\s*\d+\.\s+", "", line)
            blocks.append({"type": "bullet", "text": text.strip()})
            i += 1
            continue

        # Paragraph (collect until blank line)
        if stripped:
            buf = [stripped]
            i += 1
            while i < n and lines[i].strip() and not _is_break(lines[i]):
                buf.append(lines[i].strip())
                i += 1
            flush_para(buf)
            continue

        # Blank
        i += 1

    return blocks


def _split_row(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    return [c.strip() for c in cells]


def _is_break(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    return (s.startswith(("#", "```", "|", "-", "*"))
            or re.match(r"^\d+\.\s", s) is not None)


# ─── Inline markdown -> ReportLab markup ────────────────────────────────────

def _rl_inline(text: str) -> str:
    # Escape XML-special chars first
    text = (text.replace("&", "&amp;")
                  .replace("<", "&lt;")
                  .replace(">", "&gt;"))
    # Bold, italic, code
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r'<font name="Courier" size="9">\1</font>', text)
    text = re.sub(r"(?<!\*)\*([^*\s][^*]*)\*", r"<i>\1</i>", text)
    return text


# ─── PDF builder ────────────────────────────────────────────────────────────

def build_pdf(blocks: list[dict], out_path: Path) -> None:
    doc = SimpleDocTemplate(
        str(out_path), pagesize=LETTER,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.6 * inch, bottomMargin=0.6 * inch,
        title="XTrade Risk-Management Upgrade Report",
        author="XTrade",
    )
    styles = getSampleStyleSheet()
    base_font = "Helvetica"

    heading_styles = {
        1: ParagraphStyle("H1", parent=styles["Heading1"], fontName=f"{base_font}-Bold",
                            fontSize=20, leading=24, spaceBefore=18, spaceAfter=10,
                            textColor=colors.HexColor("#1a365d")),
        2: ParagraphStyle("H2", parent=styles["Heading2"], fontName=f"{base_font}-Bold",
                            fontSize=15, leading=18, spaceBefore=14, spaceAfter=8,
                            textColor=colors.HexColor("#2c5282")),
        3: ParagraphStyle("H3", parent=styles["Heading3"], fontName=f"{base_font}-Bold",
                            fontSize=12, leading=15, spaceBefore=10, spaceAfter=6,
                            textColor=colors.HexColor("#2d3748")),
        4: ParagraphStyle("H4", parent=styles["Heading4"], fontName=f"{base_font}-Bold",
                            fontSize=10.5, leading=13, spaceBefore=8, spaceAfter=4),
    }
    body = ParagraphStyle("body", parent=styles["BodyText"], fontName=base_font,
                            fontSize=10, leading=13, spaceAfter=6)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=18,
                              bulletIndent=6, spaceAfter=3)
    code_style = ParagraphStyle("code", parent=styles["Code"], fontName="Courier",
                                  fontSize=8, leading=10,
                                  textColor=colors.HexColor("#1a202c"),
                                  backColor=colors.HexColor("#f7fafc"),
                                  borderWidth=0, leftIndent=6, rightIndent=6,
                                  spaceAfter=8)

    story = []
    for blk in blocks:
        if blk["type"] == "heading":
            lvl = min(blk["level"], 4)
            story.append(Paragraph(_rl_inline(blk["text"]), heading_styles[lvl]))
        elif blk["type"] == "para":
            story.append(Paragraph(_rl_inline(blk["text"]), body))
        elif blk["type"] == "bullet":
            story.append(Paragraph(_rl_inline(blk["text"]), bullet,
                                     bulletText="•"))
        elif blk["type"] == "hr":
            story.append(Spacer(1, 6))
            story.append(Table([[""]], colWidths=[7 * inch], rowHeights=[1],
                                 style=TableStyle([
                                     ("LINEABOVE", (0, 0), (-1, -1), 0.5,
                                      colors.HexColor("#cbd5e0")),
                                 ])))
            story.append(Spacer(1, 6))
        elif blk["type"] == "code":
            story.append(Preformatted("\n".join(blk["lines"]) or " ", code_style))
        elif blk["type"] == "table":
            rows = blk["rows"]
            # Wrap each cell in a Paragraph for word-wrap
            wrapped = [[Paragraph(_rl_inline(c), body) for c in row] for row in rows]
            n_cols = len(rows[0])
            avail = 7 * inch
            col_w = [avail / n_cols] * n_cols
            tbl = Table(wrapped, colWidths=col_w, repeatRows=1)
            tbl.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c5282")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), f"{base_font}-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e0")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.white, colors.HexColor("#edf2f7")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]))
            story.append(tbl)
            story.append(Spacer(1, 8))

    doc.build(story)


# ─── DOCX builder ──────────────────────────────────────────────────────────

_DOCX_HEADING_SIZE = {1: 22, 2: 16, 3: 13, 4: 11}


def _docx_runs(paragraph, text: str) -> None:
    """Render inline markdown (bold/italic/code) into a paragraph as runs."""
    # Tokenize: **bold**, *italic*, `code`, plain
    pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)")
    last = 0
    for m in pattern.finditer(text):
        if m.start() > last:
            paragraph.add_run(text[last:m.start()])
        tok = m.group(0)
        if tok.startswith("**"):
            run = paragraph.add_run(tok[2:-2])
            run.bold = True
        elif tok.startswith("`"):
            run = paragraph.add_run(tok[1:-1])
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        else:  # italic
            run = paragraph.add_run(tok[1:-1])
            run.italic = True
        last = m.end()
    if last < len(text):
        paragraph.add_run(text[last:])


def build_docx(blocks: list[dict], out_path: Path) -> None:
    doc = Document()

    # Sensible defaults
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    for blk in blocks:
        if blk["type"] == "heading":
            lvl = min(blk["level"], 4)
            h = doc.add_heading(level=lvl)
            run = h.add_run(blk["text"])
            run.bold = True
            run.font.size = Pt(_DOCX_HEADING_SIZE[lvl])
            if lvl == 1:
                run.font.color.rgb = RGBColor(0x1A, 0x36, 0x5D)
            elif lvl == 2:
                run.font.color.rgb = RGBColor(0x2C, 0x55, 0x82)
        elif blk["type"] == "para":
            p = doc.add_paragraph()
            _docx_runs(p, blk["text"])
        elif blk["type"] == "bullet":
            p = doc.add_paragraph(style="List Bullet")
            _docx_runs(p, blk["text"])
        elif blk["type"] == "hr":
            p = doc.add_paragraph()
            p.add_run("─" * 60).font.color.rgb = RGBColor(0xCB, 0xD5, 0xE0)
        elif blk["type"] == "code":
            for ln in (blk["lines"] or [" "]):
                p = doc.add_paragraph()
                run = p.add_run(ln if ln else " ")
                run.font.name = "Consolas"
                run.font.size = Pt(8.5)
                run.font.color.rgb = RGBColor(0x1A, 0x20, 0x2C)
        elif blk["type"] == "table":
            rows = blk["rows"]
            n_cols = len(rows[0])
            tbl = doc.add_table(rows=len(rows), cols=n_cols)
            tbl.style = "Light Grid Accent 1"
            for r_idx, row in enumerate(rows):
                for c_idx, cell_text in enumerate(row):
                    cell = tbl.rows[r_idx].cells[c_idx]
                    cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                    # First paragraph already exists in a fresh cell
                    p = cell.paragraphs[0]
                    p.text = ""
                    _docx_runs(p, cell_text)
                    if r_idx == 0:
                        for run in p.runs:
                            run.bold = True

    doc.save(str(out_path))


# ─── Main ───────────────────────────────────────────────────────────────────

def main() -> None:
    text = SRC_MD.read_text(encoding="utf-8")
    blocks = parse_markdown(text)

    pdf_path = HERE / "XTRADE_UPGRADE_REPORT.pdf"
    docx_path = HERE / "XTRADE_UPGRADE_REPORT.docx"

    build_pdf(blocks, pdf_path)
    print(f"PDF  written: {pdf_path}")

    build_docx(blocks, docx_path)
    print(f"DOCX written: {docx_path}")


if __name__ == "__main__":
    main()
