"""Generate README_BUSINESS.pdf from README_BUSINESS.md using fpdf2."""
import pathlib
import re
import markdown
from fpdf import FPDF

# ── Colour palette ────────────────────────────────────────────────────────────
DARK_BLUE  = (26,  58,  92)   # headings / table headers
MID_BLUE   = (44,  95, 138)   # h3
ROW_TINT   = (244, 247, 251)  # even table row background
BORDER     = (204, 205, 221)  # table borders
TEXT       = (26,  26,  26)   # body text
MUTED      = (80,  80,  80)   # small captions / rules

MARGIN_L   = 20
MARGIN_R   = 20
MARGIN_T   = 20
PAGE_W     = 210  # A4
USE_W      = PAGE_W - MARGIN_L - MARGIN_R  # 170 mm

# ── Helper: strip inline markdown (bold, code, italic, links) ─────────────────
_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD        = re.compile(r"\*\*(.+?)\*\*")
_ITALIC      = re.compile(r"\*(.+?)\*")
_LINK        = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def _strip_inline(text: str) -> str:
    text = _LINK.sub(r"\1", text)
    text = _BOLD.sub(r"\1", text)
    text = _ITALIC.sub(r"\1", text)
    text = _INLINE_CODE.sub(r"\1", text)
    return text


def _has_bold(text: str) -> bool:
    return bool(_BOLD.search(text))


class BusinessPDF(FPDF):
    def header(self):
        pass  # no auto header

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*MUTED)
        self.cell(0, 5, f"Page {self.page_no()}", align="C")
        self.set_text_color(*TEXT)

    # ── Rendering helpers ──────────────────────────────────────────────────

    def heading(self, text: str, level: int) -> None:
        self.ln(4 if level > 1 else 2)
        if level == 1:
            self.set_font("Helvetica", "B", 20)
            self.set_text_color(*DARK_BLUE)
            self.multi_cell(USE_W, 9, _strip_inline(text), align="L")
            self.set_draw_color(*DARK_BLUE)
            self.set_line_width(0.5)
            self.line(MARGIN_L, self.get_y(), MARGIN_L + USE_W, self.get_y())
            self.ln(3)
        elif level == 2:
            self.set_font("Helvetica", "B", 14)
            self.set_text_color(*DARK_BLUE)
            self.multi_cell(USE_W, 7, _strip_inline(text), align="L")
            self.ln(1)
        else:
            self.set_font("Helvetica", "B", 11)
            self.set_text_color(*MID_BLUE)
            self.multi_cell(USE_W, 6, _strip_inline(text), align="L")
        self.set_text_color(*TEXT)

    def paragraph(self, text: str) -> None:
        self.set_text_color(*TEXT)
        parts = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
        self.set_font("Helvetica", "", 10)
        # Use multi_cell with write for inline bold
        line_buf: list[tuple[str, str]] = []
        for part in parts:
            if _BOLD.fullmatch(part):
                line_buf.append(("B", _BOLD.sub(r"\1", part)))
            elif _INLINE_CODE.fullmatch(part):
                line_buf.append(("C", _INLINE_CODE.sub(r"\1", part)))
            else:
                line_buf.append(("", _strip_inline(part)))
        # Write each segment; reset after line
        for style, seg in line_buf:
            if style == "B":
                self.set_font("Helvetica", "B", 10)
            elif style == "C":
                self.set_font("Courier", "", 9)
                self.set_fill_color(240, 240, 240)
            else:
                self.set_font("Helvetica", "", 10)
            self.write(5, seg)
        self.ln(4)
        self.set_font("Helvetica", "", 10)

    def bullet(self, text: str, indent: int = 6) -> None:
        self.set_text_color(*TEXT)
        self.set_font("Helvetica", "", 10)
        x = self.get_x() + indent
        self.set_x(x)
        self.cell(4, 5, "\u2022")
        self.multi_cell(USE_W - indent - 4, 5, _strip_inline(text))

    def code_block(self, text: str) -> None:
        self.set_fill_color(240, 240, 240)
        self.set_font("Courier", "", 9)
        self.set_text_color(50, 50, 50)
        self.multi_cell(USE_W, 5, text, fill=True)
        self.ln(2)
        self.set_text_color(*TEXT)

    def blockquote(self, text: str) -> None:
        x0 = self.get_x()
        y0 = self.get_y()
        self.set_font("Helvetica", "I", 10)
        self.set_text_color(80, 80, 80)
        self.set_x(x0 + 8)
        self.multi_cell(USE_W - 8, 5, _strip_inline(text))
        y1 = self.get_y()
        self.set_draw_color(*MID_BLUE)
        self.set_line_width(1.2)
        self.line(x0 + 2, y0, x0 + 2, y1)
        self.set_line_width(0.2)
        self.set_text_color(*TEXT)
        self.ln(2)

    def hr(self) -> None:
        self.set_draw_color(*BORDER)
        self.set_line_width(0.3)
        self.line(MARGIN_L, self.get_y(), MARGIN_L + USE_W, self.get_y())
        self.ln(3)

    def table(self, headers: list[str], rows: list[list[str]]) -> None:
        """Render a simple multi-column table."""
        n = len(headers)
        # Distribute column widths evenly (could improve with content analysis)
        col_w = USE_W / n

        # Header row
        self.set_fill_color(*DARK_BLUE)
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 9)
        for h in headers:
            self.cell(col_w, 7, _strip_inline(h)[:40], border=1, fill=True)
        self.ln()

        # Data rows
        self.set_font("Helvetica", "", 9)
        for idx, row in enumerate(rows):
            if idx % 2 == 1:
                self.set_fill_color(*ROW_TINT)
                fill = True
            else:
                self.set_fill_color(255, 255, 255)
                fill = True
            self.set_text_color(*TEXT)
            # Compute required height for this row (tallest cell)
            row_h = 5
            for cell in row:
                lines = max(1, len(_strip_inline(cell)) // max(1, int(col_w / 2)))
                row_h = max(row_h, lines * 5)
            for cell in row:
                txt = _strip_inline(cell)
                self.multi_cell(col_w, 5, txt, border=1, fill=fill, max_line_height=5)
                # Move back up for next cell in same row
                self.set_y(self.get_y() - 5 * max(1, len(txt) // max(1, int(col_w / 2))))
                self.set_x(self.get_x() + col_w)
            # Ensure we've moved one row_h down
            self.ln(row_h)
        self.ln(2)


# ── Parse and render ──────────────────────────────────────────────────────────

def render_markdown_to_pdf(md_path: str, pdf_path: str) -> None:
    lines = pathlib.Path(md_path).read_text(encoding="utf-8").splitlines()

    pdf = BusinessPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(MARGIN_L, MARGIN_T, MARGIN_R)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    i = 0
    while i < len(lines):
        line = lines[i]

        # Heading
        if line.startswith("######"):
            pdf.heading(line[6:].strip(), 6); i += 1; continue
        if line.startswith("#####"):
            pdf.heading(line[5:].strip(), 5); i += 1; continue
        if line.startswith("####"):
            pdf.heading(line[4:].strip(), 4); i += 1; continue
        if line.startswith("###"):
            pdf.heading(line[3:].strip(), 3); i += 1; continue
        if line.startswith("##"):
            pdf.heading(line[2:].strip(), 2); i += 1; continue
        if line.startswith("#"):
            pdf.heading(line[1:].strip(), 1); i += 1; continue

        # Horizontal rule
        if line.strip() in ("---", "***", "___"):
            pdf.hr(); i += 1; continue

        # Fenced code block
        if line.strip().startswith("```"):
            code_lines = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            pdf.code_block("\n".join(code_lines))
            i += 1; continue

        # Blockquote
        if line.startswith(">"):
            bq_lines = []
            while i < len(lines) and lines[i].startswith(">"):
                bq_lines.append(lines[i][1:].strip())
                i += 1
            pdf.blockquote(" ".join(bq_lines))
            continue

        # Table (GFM pipe table)
        if "|" in line and i + 1 < len(lines) and re.match(r"[\|\-\s:]+", lines[i + 1]):
            # Parse header
            headers = [c.strip() for c in line.split("|") if c.strip()]
            i += 2  # skip separator
            rows = []
            while i < len(lines) and "|" in lines[i]:
                row = [c.strip() for c in lines[i].split("|") if c.strip()]
                if row:
                    rows.append(row)
                i += 1
            # Pad rows to match header count
            n = len(headers)
            rows = [r + [""] * (n - len(r)) if len(r) < n else r[:n] for r in rows]
            if headers:
                pdf.table(headers, rows)
            continue

        # Bullet list
        if re.match(r"^(\*|-|\+)\s+", line):
            bullet_lines = []
            while i < len(lines) and re.match(r"^(\*|-|\+)\s+", lines[i]):
                bullet_lines.append(re.sub(r"^(\*|-|\+)\s+", "", lines[i]))
                i += 1
            for b in bullet_lines:
                pdf.bullet(b)
            pdf.ln(2)
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", line):
            num = 0
            while i < len(lines) and re.match(r"^\d+\.\s+", lines[i]):
                num += 1
                text = re.sub(r"^\d+\.\s+", "", lines[i])
                pdf.set_font("Helvetica", "", 10)
                pdf.set_text_color(*TEXT)
                pdf.set_x(pdf.get_x() + 6)
                pdf.cell(6, 5, f"{num}.")
                pdf.multi_cell(USE_W - 12, 5, _strip_inline(text))
                i += 1
            pdf.ln(2)
            continue

        # Blank line
        if not line.strip():
            pdf.ln(2); i += 1; continue

        # Normal paragraph
        pdf.paragraph(line.strip())
        i += 1

    pdf.output(pdf_path)
    print(f"PDF written: {pathlib.Path(pdf_path).resolve()}")


if __name__ == "__main__":
    render_markdown_to_pdf("README_BUSINESS.md", "README_BUSINESS.pdf")


md_text = pathlib.Path("README_BUSINESS.md").read_text(encoding="utf-8")
body_html = markdown.markdown(md_text, extensions=["tables", "fenced_code"])

full_html = (
    '<!DOCTYPE html><html><head><meta charset="utf-8">'
    "<title>Canadian Cultural Institutions – User Guide</title>"
    "</head><body>"
    + body_html
    + "</body></html>"
)

css = CSS(string="""
  @page { margin: 2cm 2.2cm; size: A4; }
  body {
    font-family: Arial, sans-serif;
    font-size: 11pt;
    color: #1a1a1a;
    line-height: 1.55;
  }
  h1 {
    font-size: 20pt;
    color: #1a3a5c;
    border-bottom: 2px solid #1a3a5c;
    padding-bottom: 6px;
    margin-top: 0;
  }
  h2 { font-size: 14pt; color: #1a3a5c; margin-top: 22px; }
  h3 { font-size: 12pt; color: #2c5f8a; margin-top: 16px; }
  table {
    border-collapse: collapse;
    width: 100%;
    margin: 12px 0;
    font-size: 10pt;
  }
  th {
    background: #1a3a5c;
    color: white;
    padding: 7px 10px;
    text-align: left;
  }
  td { border: 1px solid #ccd; padding: 6px 10px; vertical-align: top; }
  tr:nth-child(even) td { background: #f4f7fb; }
  code {
    background: #f0f0f0;
    padding: 1px 4px;
    border-radius: 3px;
    font-size: 10pt;
  }
  pre {
    background: #f0f0f0;
    padding: 10px 14px;
    border-radius: 4px;
    font-size: 9.5pt;
  }
  blockquote {
    border-left: 4px solid #2c5f8a;
    margin-left: 0;
    padding-left: 14px;
    color: #444;
    font-style: italic;
  }
  hr { border: none; border-top: 1px solid #ccd; margin: 18px 0; }
  p { margin: 6px 0 10px 0; }
  ul, ol { margin: 6px 0 10px 0; padding-left: 22px; }
  li { margin-bottom: 4px; }
  strong { color: #1a3a5c; }
""")

out = pathlib.Path("README_BUSINESS.pdf")
HTML(string=full_html).write_pdf(str(out), stylesheets=[css])
print(f"PDF written: {out.resolve()}")
