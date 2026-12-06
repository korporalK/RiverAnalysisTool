# -*- coding: utf-8 -*-
"""
build_documentation.py
======================
Automated documentation generator for RiverAnalysisTools.
Parses the comprehensive Markdown User Guide (v2.0), formats it into an executive
publication-grade Microsoft Word (.docx) document with custom typography, styled tables,
callout alert boxes, and embedded 300 DPI figures, then automatically exports a
print-ready PDF (.pdf) via Microsoft Word COM automation.

Usage:
    python scripts/build_documentation.py
"""

import os
import sys
import re
import shutil
import subprocess
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

# Configuration Paths
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOCS_DIR = os.path.join(REPO_ROOT, "docs")
USER_GUIDE_DIR = os.path.join(DOCS_DIR, "user_guide")
MD_SOURCE = os.path.join(USER_GUIDE_DIR, "RiverAnalysisTools_UserGuide_v2.md")
DOCX_OUTPUT = os.path.join(USER_GUIDE_DIR, "RiverAnalysisTools_UserGuide_v2.docx")
PDF_OUTPUT = os.path.join(USER_GUIDE_DIR, "RiverAnalysisTools_UserGuide_v2.pdf")

# Palette Configuration
COLOR_PRIMARY = RGBColor(0x1A, 0x36, 0x5D)    # Deep Navy
COLOR_SECONDARY = RGBColor(0x2B, 0x6C, 0xB0)  # Slate Blue
COLOR_DARK = RGBColor(0x2D, 0x37, 0x48)       # Charcoal Body Text
COLOR_MUTED = RGBColor(0x71, 0x80, 0x96)      # Slate Gray
COLOR_ALERT_WARN = RGBColor(0xC5, 0x30, 0x30) # Crimson / Red

HEX_HEADER_BG = "1A365D"
HEX_ROW_ALT = "F7FAFC"
HEX_BORDER = "CBD5E0"
HEX_CALLOUT_BG = "EDF2F7"
HEX_CALLOUT_BORDER = "2B6CB0"


def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    """Sets cell padding (margins) in twips."""
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('w:top', top), ('w:bottom', bottom), ('w:left', left), ('w:right', right)]:
        node = OxmlElement(m)
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)


def set_cell_background(cell, hex_color):
    """Applies background color to a table cell."""
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shd)


def set_table_borders(table, color=HEX_BORDER):
    """Applies subtle borders to a table."""
    tblPr = table._tbl.tblPr
    borders = parse_xml(f'''
        <w:tblBorders {nsdecls("w")}>
            <w:top w:val="single" w:sz="4" w:space="0" w:color="{color}"/>
            <w:left w:val="none"/>
            <w:bottom w:val="single" w:sz="6" w:space="0" w:color="{color}"/>
            <w:right w:val="none"/>
            <w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color}"/>
            <w:insideV w:val="none"/>
        </w:tblBorders>
    ''')
    tblPr.append(borders)


def format_runs(paragraph, text, base_font_size=10, is_bold=False, is_italic=False, color=COLOR_DARK):
    """Parses inline bold, italic, and code markdown formatting into styled text runs."""
    # Pattern to match **bold**, *italic*, and `code`
    tokens = re.split(r'(\*\*.*?\*\*|\*.*?\*|`.*?`)', text)
    for token in tokens:
        if not token:
            continue
        if token.startswith('**') and token.endswith('**'):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
            run.font.size = Pt(base_font_size)
            run.font.color.rgb = color
            run.font.name = "Calibri"
        elif token.startswith('*') and token.endswith('*'):
            run = paragraph.add_run(token[1:-1])
            run.italic = True
            run.font.size = Pt(base_font_size)
            run.font.color.rgb = color
            run.font.name = "Calibri"
        elif token.startswith('`') and token.endswith('`'):
            run = paragraph.add_run(token[1:-1])
            run.font.size = Pt(base_font_size - 0.5)
            run.font.color.rgb = RGBColor(0x80, 0x20, 0x20)
            run.font.name = "Consolas"
        else:
            run = paragraph.add_run(token)
            run.bold = is_bold
            run.italic = is_italic
            run.font.size = Pt(base_font_size)
            run.font.color.rgb = color
            run.font.name = "Calibri"


def create_cover_page(doc):
    """Builds an executive cover page for the technical user manual."""
    # Title Spacing
    p_pre = doc.add_paragraph()
    p_pre.paragraph_format.space_before = Pt(72)

    # Main Title
    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_after = Pt(8)
    r_title = p_title.add_run("RiverAnalysisTools")
    r_title.font.name = "Calibri"
    r_title.font.size = Pt(32)
    r_title.font.bold = True
    r_title.font.color.rgb = COLOR_PRIMARY

    # Subtitle
    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_after = Pt(24)
    r_sub = p_sub.add_run("Comprehensive Engineering User Manual & Scientific Reference")
    r_sub.font.name = "Calibri"
    r_sub.font.size = Pt(16)
    r_sub.font.bold = True
    r_sub.font.color.rgb = COLOR_SECONDARY

    # Description Paragraph
    p_desc = doc.add_paragraph()
    p_desc.paragraph_format.space_after = Pt(36)
    r_desc = p_desc.add_run(
        "A Production-Grade 6-Tool Geospatial & Machine Learning Framework for Historical Riverbank "
        "Change Detection, Fluvial Kinematics, Multi-Horizon Migration Forecasting, and Geostatistical Hazard Zoning."
    )
    r_desc.font.size = Pt(11)
    r_desc.font.color.rgb = COLOR_DARK
    r_desc.font.italic = True

    # Metadata Table
    meta_table = doc.add_table(rows=6, cols=2)
    meta_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta_data = [
        ("Toolkit Version:", "Version 2.0 (Release September 2026)"),
        ("Toolbox Architecture:", "100% Pure Python Toolbox (RiverAnalysisTools.pyt)"),
        ("Supported GIS Platform:", "ArcGIS Pro 3.0, 3.1, 3.2, 3.3, 3.4+ (Python 3.9+)"),
        ("Author & Developer:", "Raihan Ahmad Khan (raihanahmadkhan@gmail.com)"),
        ("Recognition & Award:", "Esri India Young Scholar Award (2nd Prize, 2024)"),
        ("Geospatial Constraint:", "100% Self-Contained (Zero External Stream Gauges or Rasters)")
    ]
    for row_idx, (k, v) in enumerate(meta_data):
        c_k = meta_table.cell(row_idx, 0)
        c_v = meta_table.cell(row_idx, 1)
        c_k.width = Inches(2.2)
        c_v.width = Inches(4.3)
        set_cell_margins(c_k, top=80, bottom=80, left=100, right=100)
        set_cell_margins(c_v, top=80, bottom=80, left=100, right=100)
        set_cell_background(c_k, "EDF2F7")
        set_cell_background(c_v, "F7FAFC")

        p_k = c_k.paragraphs[0]
        p_k.paragraph_format.space_after = Pt(0)
        r_k = p_k.add_run(k)
        r_k.bold = True
        r_k.font.size = Pt(9.5)
        r_k.font.color.rgb = COLOR_PRIMARY

        p_v = c_v.paragraphs[0]
        p_v.paragraph_format.space_after = Pt(0)
        r_v = p_v.add_run(v)
        r_v.font.size = Pt(9.5)
        r_v.font.color.rgb = COLOR_DARK

    set_table_borders(meta_table, "CBD5E0")

    # Page Break after cover
    doc.add_page_break()


def add_callout_box(doc, alert_type, text):
    """Adds a callout alert box with background fill and left accent border."""
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Inches(0.25)
    p.paragraph_format.right_indent = Inches(0.25)
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(8)

    # Color definitions based on alert type
    type_upper = alert_type.upper()
    if "IMPORTANT" in type_upper or "CAUTION" in type_upper or "WARNING" in type_upper:
        border_hex = "C53030"
        bg_hex = "FFF5F5"
        label_color = COLOR_ALERT_WARN
    elif "TIP" in type_upper:
        border_hex = "2F855A"
        bg_hex = "F0FFF4"
        label_color = RGBColor(0x27, 0x67, 0x49)
    else:
        border_hex = "2B6CB0"
        bg_hex = "EBF8FF"
        label_color = COLOR_SECONDARY

    # Left border XML
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(f'''
        <w:pBdr {nsdecls("w")}>
            <w:left w:val="single" w:sz="36" w:space="12" w:color="{border_hex}"/>
        </w:pBdr>
    ''')
    pPr.append(pBdr)

    # Background shading XML
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{bg_hex}"/>')
    pPr.append(shd)

    # Add label
    r_label = p.add_run(f"[{type_upper}] ")
    r_label.bold = True
    r_label.font.size = Pt(9.5)
    r_label.font.color.rgb = label_color

    # Add content
    format_runs(p, text, base_font_size=9.5, color=COLOR_DARK)


def add_image_figure(doc, img_path, caption):
    """Embeds an image centered with an italic caption."""
    # Resolve image path
    resolved_path = img_path
    if resolved_path.startswith('/'):
        # Strip leading slash on Windows
        resolved_path = resolved_path.lstrip('/')
    if not os.path.exists(resolved_path):
        # Check in consolidated docs/figures and user_guide directories
        for candidate in (
            os.path.join(USER_GUIDE_DIR, resolved_path),
            os.path.join(DOCS_DIR, "figures", os.path.basename(resolved_path)),
            os.path.join(REPO_ROOT, "scratch", "figures", os.path.basename(resolved_path)),
            os.path.join(r"C:\Users\aadil\Documents\ArcGIS\Projects\Banklines\Model_Performance_Insights", os.path.basename(resolved_path)),
        ):
            if os.path.exists(candidate):
                resolved_path = candidate
                break

    if os.path.exists(resolved_path):
        p_img = doc.add_paragraph()
        p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_img.paragraph_format.space_before = Pt(12)
        p_img.paragraph_format.space_after = Pt(4)
        run_img = p_img.add_run()
        run_img.add_picture(resolved_path, width=Inches(6.0))

        p_cap = doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_after = Pt(14)
        r_cap = p_cap.add_run(caption)
        r_cap.italic = True
        r_cap.font.size = Pt(9)
        r_cap.font.color.rgb = COLOR_MUTED
    else:
        print(f"Warning: Could not find image at {img_path} (resolved: {resolved_path})")


def add_markdown_table(doc, table_lines):
    """Parses a list of markdown table rows and inserts a styled Word table."""
    rows = []
    for line in table_lines:
        line = line.strip()
        if not line or line.startswith('|-') or line.startswith('| :--') or line.startswith('|:--'):
            continue
        cells = [c.strip() for c in line.split('|')[1:-1]]
        if cells:
            rows.append(cells)

    if not rows:
        return

    n_rows = len(rows)
    n_cols = max(len(r) for r in rows)

    tbl = doc.add_table(rows=n_rows, cols=n_cols)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders(tbl)

    for r_idx, r_data in enumerate(rows):
        is_header = (r_idx == 0)
        bg_color = HEX_HEADER_BG if is_header else (HEX_ROW_ALT if r_idx % 2 == 1 else "FFFFFF")

        for c_idx in range(n_cols):
            cell = tbl.cell(r_idx, c_idx)
            cell_text = r_data[c_idx] if c_idx < len(r_data) else ""
            cell.text = ""
            set_cell_margins(cell, top=70, bottom=70, left=100, right=100)
            set_cell_background(cell, bg_color)

            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.05

            if is_header:
                format_runs(p, cell_text, base_font_size=9, is_bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
            else:
                format_runs(p, cell_text, base_font_size=8.5, color=COLOR_DARK)

    p_post = doc.add_paragraph()
    p_post.paragraph_format.space_before = Pt(4)
    p_post.paragraph_format.space_after = Pt(4)


def convert_markdown_to_docx(md_path, docx_path):
    """Converts the full Markdown document into a styled Word document."""
    print(f"Reading Markdown from: {md_path}")
    with open(md_path, "r", encoding="utf-8") as f:
        md_text = f.read()

    doc = docx.Document()

    # Configure Margins
    for section in doc.sections:
        section.top_margin = Inches(1.0)
        section.bottom_margin = Inches(1.0)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)

        # Header
        header = section.header
        hp = header.paragraphs[0]
        hp.text = "RiverAnalysisTools: Engineering User Manual (v2.0)"
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        hp.runs[0].font.name = "Calibri"
        hp.runs[0].font.size = Pt(8.5)
        hp.runs[0].font.italic = True
        hp.runs[0].font.color.rgb = COLOR_MUTED

    # Build Cover Page
    create_cover_page(doc)

    lines = md_text.splitlines()
    i = 0
    in_code_block = False
    code_block_lines = []
    table_lines = []

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Handle Code Blocks (Mermaid or Python)
        if stripped.startswith("```"):
            if in_code_block:
                in_code_block = False
                # Add formatted code paragraph
                p_code = doc.add_paragraph()
                p_code.paragraph_format.left_indent = Inches(0.25)
                p_code.paragraph_format.right_indent = Inches(0.25)
                p_code.paragraph_format.space_before = Pt(6)
                p_code.paragraph_format.space_after = Pt(6)

                # Shading XML
                shd = parse_xml(r'<w:shd xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" w:fill="F7FAFC"/>')
                p_code._p.get_or_add_pPr().append(shd)

                code_text = "\n".join(code_block_lines)
                r = p_code.add_run(code_text)
                r.font.name = "Consolas"
                r.font.size = Pt(8.5)
                r.font.color.rgb = COLOR_DARK
                code_block_lines = []
            else:
                in_code_block = True
                code_block_lines = []
            i += 1
            continue

        if in_code_block:
            code_block_lines.append(line)
            i += 1
            continue

        # Handle Markdown Tables
        if stripped.startswith("|"):
            table_lines.append(line)
            i += 1
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i])
                i += 1
            add_markdown_table(doc, table_lines)
            table_lines = []
            continue

        # Handle Callouts / Alerts (> [!NOTE], > [!IMPORTANT], etc.)
        if stripped.startswith("> [!"):
            m = re.match(r'> \[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]', stripped)
            alert_type = m.group(1) if m else "NOTE"
            alert_text_lines = []
            i += 1
            while i < len(lines) and lines[i].strip().startswith(">"):
                alert_text_lines.append(lines[i].strip()[1:].strip())
                i += 1
            add_callout_box(doc, alert_type, " ".join(alert_text_lines))
            continue

        # Handle Images (![caption](url))
        img_match = re.match(r'!\[(.*?)\]\((.*?)\)', stripped)
        if img_match:
            caption = img_match.group(1)
            img_path = img_match.group(2)
            add_image_figure(doc, img_path, caption)
            i += 1
            continue

        # Handle Headings
        if stripped.startswith("# "):
            h = doc.add_heading(level=1)
            h.paragraph_format.space_before = Pt(20)
            h.paragraph_format.space_after = Pt(6)
            h.paragraph_format.keep_with_next = True
            format_runs(h, stripped[2:], base_font_size=18, is_bold=True, color=COLOR_PRIMARY)
            i += 1
            continue
        elif stripped.startswith("## "):
            h = doc.add_heading(level=2)
            h.paragraph_format.space_before = Pt(14)
            h.paragraph_format.space_after = Pt(4)
            h.paragraph_format.keep_with_next = True
            format_runs(h, stripped[3:], base_font_size=14, is_bold=True, color=COLOR_SECONDARY)
            i += 1
            continue
        elif stripped.startswith("### "):
            h = doc.add_heading(level=3)
            h.paragraph_format.space_before = Pt(10)
            h.paragraph_format.space_after = Pt(2)
            h.paragraph_format.keep_with_next = True
            format_runs(h, stripped[4:], base_font_size=11.5, is_bold=True, color=COLOR_DARK)
            i += 1
            continue
        elif stripped.startswith("#### "):
            h = doc.add_heading(level=4)
            h.paragraph_format.space_before = Pt(8)
            h.paragraph_format.space_after = Pt(2)
            h.paragraph_format.keep_with_next = True
            format_runs(h, stripped[5:], base_font_size=10, is_bold=True, is_italic=True, color=COLOR_DARK)
            i += 1
            continue

        # Handle Bullet Points
        if stripped.startswith("* ") or stripped.startswith("- "):
            p = doc.add_paragraph(style='List Bullet')
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            format_runs(p, stripped[2:], base_font_size=10, color=COLOR_DARK)
            i += 1
            continue

        # Handle Numbered Lists
        num_match = re.match(r'^(\d+)\.\s+(.*)', stripped)
        if num_match:
            p = doc.add_paragraph(style='List Number')
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            format_runs(p, num_match.group(2), base_font_size=10, color=COLOR_DARK)
            i += 1
            continue

        # Standard Paragraph
        if stripped and not stripped.startswith("---"):
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.15
            format_runs(p, stripped, base_font_size=10, color=COLOR_DARK)

        i += 1

    doc.save(docx_path)
    print(f"Successfully generated formatted Word document: {docx_path}")


def convert_docx_to_pdf(docx_path, pdf_path):
    """Converts a .docx file to a high-resolution .pdf using Microsoft Word COM automation."""
    print(f"Exporting PDF via Microsoft Word COM: {pdf_path}")
    ps_script = f'''
$word = New-Object -ComObject Word.Application
$word.Visible = $false
try {{
    $doc = $word.Documents.Open('{docx_path}')
    $doc.SaveAs([ref]'{pdf_path}', [ref]17)
    $doc.Close([ref]0)
    Write-Output "SUCCESS"
}} catch {{
    Write-Error $_.Exception.Message
    exit 1
}} finally {{
    $word.Quit()
}}
'''
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as tf:
        tf.write(ps_script)
        ps_file = tf.name

    try:
        res = subprocess.run(["powershell", "-ExecutionPolicy", "Bypass", "-File", ps_file], capture_output=True, text=True)
        if res.returncode == 0:
            print(f"Successfully generated PDF: {pdf_path}")
        else:
            print(f"Error during PDF conversion: {res.stderr}")
            raise RuntimeError(f"Word COM PDF conversion failed: {res.stderr}")
    finally:
        if os.path.exists(ps_file):
            try:
                os.remove(ps_file)
            except Exception:
                pass


def build_all_documentation():
    """Master workflow building Word and PDF documentation from the User Guide."""
    print("=" * 70)
    print("   RIVER ANALYSIS TOOLSET DOCUMENTATION GENERATOR")
    print("=" * 70)

    # 1. Generate DOCX
    convert_markdown_to_docx(MD_SOURCE, DOCX_OUTPUT)

    # 2. Convert DOCX to PDF
    convert_docx_to_pdf(DOCX_OUTPUT, PDF_OUTPUT)

    # 3. Mirror to legacy v1 paths for backward compatibility
    leg_dir = os.path.join(DOCS_DIR, "legacy")
    os.makedirs(leg_dir, exist_ok=True)
    v1_docx = os.path.join(leg_dir, "RiverAnalysisTools_UserGuide_v1.docx")
    v1_pdf = os.path.join(leg_dir, "RiverAnalysisToolset_UserGuide_v1.pdf")
    shutil.copy(DOCX_OUTPUT, v1_docx)
    shutil.copy(PDF_OUTPUT, v1_pdf)
    print(f"Mirrored outputs to {v1_docx} and {v1_pdf}")

    print("\nDocumentation Build Complete!")
    print(f"  • Markdown: {MD_SOURCE}")
    print(f"  • Word DOCX: {DOCX_OUTPUT} ({os.path.getsize(DOCX_OUTPUT)} bytes)")
    print(f"  • Print PDF: {PDF_OUTPUT} ({os.path.getsize(PDF_OUTPUT)} bytes)")


if __name__ == "__main__":
    build_all_documentation()
