from __future__ import annotations

import html
import io
import posixpath
import re
import uuid
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image

INLINE_TOKEN_RE = re.compile(
    r"(!\[[^\]]*\]\([^)]+\)|\[[^\]]+\]\([^)]+\)|`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|"
    r"~~[^~\n]+~~|\$[^$\n]+\$|\*[^*\n]+\*|_[^_\n]+_)"
)
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
HTML_IMAGE_RE = re.compile(r"""<img\b[^>]*?\s+src\s*=\s*(?:"([^"]+)"|'([^']+)')[^>]*>""", re.I)
STANDALONE_HTML_IMAGE_RE = re.compile(
    r"^(?:<(?:div|p|figure|center|span)\b[^>]*>\s*)*(?:<img\b[^>]*>\s*)+(?:\s*</(?:div|p|figure|center|span)\s*>)*$",
    re.I,
)
HTML_TABLE_START_RE = re.compile(
    r"^(?:<(?:html|body|div|section|figure|center)\b[^>]*>\s*)*<table\b",
    re.I,
)
HTML_TABLE_WRAPPER_OPEN_RE = re.compile(
    r"^(?:<(?:html|body|div|section|figure|center)\b[^>]*>\s*)+$",
    re.I,
)
HTML_TABLE_WRAPPER_CLOSE_RE = re.compile(
    r"^(?:</(?:html|body|div|section|figure|center)\s*>\s*)+$",
    re.I,
)
LIST_RE = re.compile(r"^(\s*)([-+*]|\d+[.)])\s+(.+)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
HORIZONTAL_RULE_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")
NATIVE_DOCX_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff"}
NATIVE_DOCX_IMAGE_FORMATS = {"PNG", "JPEG", "BMP", "GIF", "TIFF"}
MAX_TABLE_SPAN = 50
MAX_TABLE_COLUMNS = 100
MATH_BLOCK_START = "$$"
MAX_IMAGE_WIDTH_INCHES = 6.2


def _xml_safe(value: str) -> str:
    return _XML_ILLEGAL_RE.sub("", value.replace("\x0c", "\n"))


def _set_east_asia_font(style: Any, family: str) -> None:
    style.font.name = family
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), family)


def _configure_document(doc: Document, title: str | None) -> float:
    section = doc.sections[0]
    section.top_margin = Inches(0.78)
    section.bottom_margin = Inches(0.78)
    section.left_margin = Inches(0.82)
    section.right_margin = Inches(0.82)
    usable_width = section.page_width.inches - section.left_margin.inches - section.right_margin.inches
    max_image_width = max(1.5, min(MAX_IMAGE_WIDTH_INCHES, usable_width))

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(29, 38, 34)
    _set_east_asia_font(normal, "Microsoft YaHei")
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.22

    for name, size, color in (
        ("Title", 22, (17, 79, 67)),
        ("Heading 1", 17, (17, 79, 67)),
        ("Heading 2", 14, (23, 79, 67)),
        ("Heading 3", 12, (38, 63, 55)),
        ("Heading 4", 11, (48, 62, 56)),
    ):
        try:
            style = styles[name]
        except KeyError:
            continue
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(*color)
        _set_east_asia_font(style, "Microsoft YaHei")

    for name in ("List Bullet", "List Bullet 2", "List Number"):
        try:
            _set_east_asia_font(styles[name], "Microsoft YaHei")
        except KeyError:
            pass

    if title:
        doc.core_properties.title = _xml_safe(title)
    return max_image_width


def _shade_paragraph(paragraph: Any, fill: str) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def _add_bottom_border(paragraph: Any) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "D8D1C4")
    pbdr.append(bottom)
    ppr.append(pbdr)


def _add_hyperlink(paragraph: Any, text: str, url: str) -> None:
    safe_url = _xml_safe(url)
    safe_text = _xml_safe(text)
    part = paragraph.part
    rel_id = part.relate_to(
        safe_url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), rel_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F5F8B")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.extend([color, underline])
    run.append(rpr)
    text_node = OxmlElement("w:t")
    text_node.text = safe_text
    run.append(text_node)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _resolve_local_image(source: str, assets_dir: Path | None, job_id: str | None) -> Path | None:
    if not assets_dir:
        return None
    cleaned_source = re.sub(r'\s+(?:"[^"]*"|\'[^\']*\'|\([^)]*\))\s*$', "", source.strip())
    raw = unquote(html.unescape(cleaned_source.strip().strip("<>")))
    raw = raw.split("#", 1)[0].split("?", 1)[0].strip()
    if not raw or raw.startswith(("http://", "https://", "//", "data:")):
        return None
    if job_id:
        prefix = f"/api/jobs/{job_id}/assets/"
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
        elif raw.startswith(("api/jobs/", "/api/jobs/")):
            return None
    normalized = posixpath.normpath(raw.replace("\\", "/")).lstrip("/")
    if not normalized or normalized.startswith("../") or ".." in normalized.split("/"):
        return None
    try:
        assets_root = assets_dir.resolve()
    except OSError:
        return None
    for candidate in (assets_root / normalized,):
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_relative_to(assets_root) and resolved.is_file():
            return resolved
    return None


def _add_picture_run(paragraph: Any, image_path: Path, alt: str, max_width: float) -> bool:
    try:
        target_width = max_width
        max_height = 7.5
        picture_source: str | io.BytesIO = str(image_path)
        needs_convert = image_path.suffix.lower() not in NATIVE_DOCX_IMAGE_EXTS
        try:
            with Image.open(image_path) as img:
                px_w, px_h = img.size
                dpi_raw = img.info.get("dpi")
                dpi_x = float(dpi_raw[0]) if isinstance(dpi_raw, tuple) and dpi_raw and float(dpi_raw[0]) >= 36 else 96.0
                dpi_y = float(dpi_raw[1]) if isinstance(dpi_raw, tuple) and len(dpi_raw) > 1 and float(dpi_raw[1]) >= 36 else dpi_x
                if px_w > 0 and px_h > 0:
                    natural_w = px_w / dpi_x
                    natural_h = px_h / dpi_y
                    scale = min(1.0, max_width / natural_w, max_height / natural_h)
                    target_width = max(0.35, natural_w * scale)
                actual_format = (img.format or "").upper()
                if needs_convert or (actual_format and actual_format not in NATIVE_DOCX_IMAGE_FORMATS):
                    buf = io.BytesIO()
                    mode = "RGBA" if ("A" in img.mode or "transparency" in img.info) else "RGB"
                    img.convert(mode).save(buf, format="PNG")
                    buf.seek(0)
                    picture_source = buf
        except Exception:
            if needs_convert:
                return False
            target_width = max_width
        run = paragraph.add_run()
        run.add_picture(picture_source, width=Inches(target_width))
        return True
    except Exception:
        return False


def _add_inline(paragraph: Any, text: str, *, assets_dir: Path | None, job_id: str | None,
                bold: bool = False, italic: bool = False, max_image_width: float = 6.0) -> None:
    position = 0
    for match in INLINE_TOKEN_RE.finditer(text):
        if match.start() > position:
            run = paragraph.add_run(_xml_safe(html.unescape(text[position:match.start()])))
            run.bold = bold or None
            run.italic = italic or None
        token = match.group(0)
        if token.startswith("!["):
            label_match = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", token)
            alt = label_match.group(1) if label_match else ""
            source = label_match.group(2) if label_match else ""
            image_path = _resolve_local_image(source, assets_dir, job_id)
            if not image_path or not _add_picture_run(paragraph, image_path, alt, max_image_width):
                run = paragraph.add_run(_xml_safe(html.unescape(alt)) or "[image]")
                run.italic = True
        elif token.startswith("["):
            link_match = re.match(r"\[([^\]]+)\]\(([^)]+)\)", token)
            if link_match:
                label, url = link_match.groups()
                safe_label = _xml_safe(html.unescape(label))
                safe_url = _xml_safe(html.unescape(url)).strip()
                if safe_url.startswith(("http://", "https://", "mailto:")):
                    _add_hyperlink(paragraph, safe_label, safe_url)
                else:
                    paragraph.add_run(safe_label)
        elif token.startswith("`") and token.endswith("`"):
            run = paragraph.add_run(_xml_safe(token[1:-1]))
            run.font.name = "Consolas"
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(150, 67, 52)
            run.bold = bold or None
        elif token.startswith(("**", "__")):
            inner = token[2:-2]
            _add_inline(paragraph, inner, assets_dir=assets_dir, job_id=job_id, bold=True, italic=italic, max_image_width=max_image_width)
        elif token.startswith("~~"):
            run = paragraph.add_run(_xml_safe(html.unescape(token[2:-2])))
            run.font.strike = True
            run.bold = bold or None
            run.italic = italic or None
        elif token.startswith("$"):
            run = paragraph.add_run(_xml_safe(token[1:-1]))
            run.italic = True
            run.font.name = "Cambria Math"
            run.bold = bold or None
        elif token.startswith("*") or token.startswith("_"):
            inner = token[1:-1]
            _add_inline(paragraph, inner, assets_dir=assets_dir, job_id=job_id, bold=bold, italic=True, max_image_width=max_image_width)
        position = match.end()
    if position < len(text):
        run = paragraph.add_run(_xml_safe(html.unescape(text[position:])))
        run.bold = bold or None
        run.italic = italic or None


def _strip_html(value: str) -> str:
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    value = re.sub(r"<[^>]+>", "", value)
    return _xml_safe(html.unescape(value)).strip()


def _parse_span(raw: str | None) -> int:
    if not raw:
        return 1
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return 1
    return max(1, min(MAX_TABLE_SPAN, value))


class _HtmlTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[dict[str, Any]]]] = []
        self._table_depth = 0
        self._in_thead = False
        self._current_table: list[list[dict[str, Any]]] | None = None
        self._current_row: list[dict[str, Any]] | None = None
        self._current_cell: dict[str, Any] | None = None
        self._cell_parts: list[str] = []

    def _close_cell(self) -> None:
        if self._current_cell is None:
            return
        raw_text = "".join(self._cell_parts)
        cleaned_lines = [" ".join(part.split()) for part in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        text = "\n".join(line for line in cleaned_lines if line).strip()
        self._current_cell["text"] = _xml_safe(text)
        if self._current_row is None:
            self._current_row = []
        self._current_row.append(self._current_cell)
        self._current_cell = None
        self._cell_parts = []

    def _close_row(self) -> None:
        self._close_cell()
        if self._current_row is not None:
            if self._current_row and self._current_table is not None:
                self._current_table.append(self._current_row)
            self._current_row = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        attr_map = {k.lower(): v for k, v in attrs}
        if lower == "table":
            self._table_depth += 1
            if self._table_depth == 1:
                self._current_table = []
                self._current_row = None
                self._current_cell = None
                self._cell_parts = []
                self._in_thead = False
            return
        if self._table_depth == 0:
            return
        if self._table_depth == 1:
            if lower == "thead":
                self._in_thead = True
                return
            if lower == "tr":
                self._close_row()
                self._current_row = []
                return
            if lower in {"td", "th"}:
                self._close_cell()
                if self._current_row is None:
                    self._current_row = []
                self._current_cell = {
                    "colspan": _parse_span(attr_map.get("colspan")),
                    "rowspan": _parse_span(attr_map.get("rowspan")),
                    "is_header": lower == "th" or self._in_thead,
                    "text": "",
                }
                self._cell_parts = []
                return
        if self._current_cell is not None:
            if lower == "br":
                self._cell_parts.append("\n")
            elif lower == "img":
                src = (attr_map.get("src") or "").strip()
                if src:
                    alt = (attr_map.get("alt") or "").strip()
                    self._cell_parts.append(f"![{alt}]({src})")
            elif lower in {"p", "div", "li"} and self._cell_parts and not self._cell_parts[-1].endswith("\n"):
                self._cell_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "table":
            if self._table_depth == 1:
                self._close_row()
                if self._current_table:
                    self.tables.append(self._current_table)
                self._current_table = None
                self._in_thead = False
            self._table_depth = max(0, self._table_depth - 1)
            return
        if self._table_depth == 1:
            if lower == "thead":
                self._in_thead = False
            elif lower in {"td", "th"}:
                self._close_cell()
            elif lower == "tr":
                self._close_row()
        elif self._current_cell is not None and lower in {"p", "div", "li", "tr"}:
            self._cell_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._current_cell is not None:
            self._cell_parts.append(data)


def _add_html_table(
    doc: Document,
    parsed_rows: list[list[dict[str, Any]]],
    *,
    assets_dir: Path | None,
    job_id: str | None,
) -> None:
    parsed_rows = [row for row in parsed_rows if row]
    if not parsed_rows or not any(cell.get("text", "").strip() for row in parsed_rows for cell in row):
        return
    num_rows = len(parsed_rows)
    occupied: set[tuple[int, int]] = set()
    placed: list[dict[str, Any]] = []
    max_col = 0
    for r_idx, row_cells in enumerate(parsed_rows):
        c_idx = 0
        for cell_spec in row_cells:
            while (r_idx, c_idx) in occupied:
                c_idx += 1
            if c_idx >= MAX_TABLE_COLUMNS:
                break
            cs = min(int(cell_spec.get("colspan") or 1), MAX_TABLE_COLUMNS - c_idx)
            effective_cs = 1
            while effective_cs < cs and (r_idx, c_idx + effective_cs) not in occupied:
                effective_cs += 1
            cs = effective_cs

            rs = min(int(cell_spec.get("rowspan") or 1), max(1, num_rows - r_idx))
            effective_rs = 1
            while effective_rs < rs and all((r_idx + effective_rs, c_idx + dc) not in occupied for dc in range(cs)):
                effective_rs += 1
            rs = effective_rs

            placed.append({
                "row": r_idx,
                "col": c_idx,
                "rowspan": rs,
                "colspan": cs,
                "text": str(cell_spec.get("text") or ""),
                "is_header": bool(cell_spec.get("is_header")) or r_idx == 0,
            })
            for dr in range(rs):
                for dc in range(cs):
                    occupied.add((r_idx + dr, c_idx + dc))
            max_col = max(max_col, c_idx + cs)
            c_idx += cs

    if max_col == 0 or not placed:
        return
    table = doc.add_table(rows=num_rows, cols=max_col)
    table.style = "Table Grid"
    table.autofit = True
    for item in placed:
        r, c, rs, cs = item["row"], item["col"], item["rowspan"], item["colspan"]
        cell = table.cell(r, c)
        if rs > 1 or cs > 1:
            cell.merge(table.cell(r + rs - 1, c + cs - 1))
        cell.text = ""
        paragraph = cell.paragraphs[0]
        is_header = item["is_header"]
        _add_inline(paragraph, item["text"], assets_dir=assets_dir, job_id=job_id, bold=is_header, max_image_width=1.5)
        for run in paragraph.runs:
            run.font.size = Pt(9.5)
            if is_header:
                run.bold = True
        if is_header:
            tcpr = cell._tc.get_or_add_tcPr()
            shd = OxmlElement("w:shd")
            shd.set(qn("w:fill"), "E6F0EB")
            tcpr.append(shd)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _is_html_table_start(lines: list[str], index: int) -> bool:
    stripped = lines[index].strip()
    if HTML_TABLE_START_RE.match(stripped):
        return True
    if HTML_TABLE_WRAPPER_OPEN_RE.match(stripped):
        lookahead = index + 1
        checked = 0
        while lookahead < len(lines) and checked < 4:
            nxt = lines[lookahead].strip()
            lookahead += 1
            if not nxt:
                continue
            checked += 1
            if HTML_TABLE_START_RE.match(nxt):
                return True
            if not HTML_TABLE_WRAPPER_OPEN_RE.match(nxt):
                return False
    return False


def _split_pipe_row(line: str) -> list[str]:
    raw = line.strip().strip("|")
    cells = re.split(r"(?<!\\)\|", raw)
    return [cell.replace("\\|", "|").strip() for cell in cells]


def _add_table(doc: Document, rows: list[list[str]], *, assets_dir: Path | None, job_id: str | None) -> None:
    rows = [[cell.strip() for cell in row] for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        return
    columns = max(len(row) for row in rows)
    if columns == 0:
        return
    table = doc.add_table(rows=len(rows), cols=columns)
    table.style = "Table Grid"
    table.autofit = True
    for row_index, row in enumerate(rows):
        for col_index in range(columns):
            cell = table.cell(row_index, col_index)
            cell.text = ""
            paragraph = cell.paragraphs[0]
            value = row[col_index] if col_index < len(row) else ""
            _add_inline(paragraph, value, assets_dir=assets_dir, job_id=job_id, bold=(row_index == 0), max_image_width=1.5)
            for run in paragraph.runs:
                run.font.size = Pt(9.5)
                if row_index == 0:
                    run.bold = True
            if row_index == 0:
                tcpr = cell._tc.get_or_add_tcPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:fill"), "E6F0EB")
                tcpr.append(shd)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _add_code_block(doc: Document, lines: list[str]) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Inches(0.16)
    paragraph.paragraph_format.right_indent = Inches(0.12)
    paragraph.paragraph_format.space_before = Pt(5)
    paragraph.paragraph_format.space_after = Pt(8)
    _shade_paragraph(paragraph, "F3F0E9")
    run = paragraph.add_run(_xml_safe("\n".join(lines)))
    run.font.name = "Consolas"
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(44, 54, 50)


def _is_block_start(lines: list[str], index: int) -> bool:
    line = lines[index]
    stripped = line.strip()
    if not stripped:
        return True
    if stripped.startswith(("```", "~~~", "$$", "<!--")):
        return True
    if HEADING_RE.match(stripped) or HORIZONTAL_RULE_RE.match(line) or LIST_RE.match(line):
        return True
    if stripped.startswith(">"):
        return True
    if _is_html_table_start(lines, index):
        return True
    if STANDALONE_HTML_IMAGE_RE.fullmatch(stripped):
        return True
    if "|" in stripped and index + 1 < len(lines) and TABLE_SEPARATOR_RE.match(lines[index + 1]):
        return True
    return False


def generate_docx(markdown: str, destination: Path, *, assets_dir: Path | None = None,
                  job_id: str | None = None, title: str | None = None) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    max_width = _configure_document(doc, title)
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if not stripped:
            index += 1
            continue

        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            code_lines: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith(fence):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            _add_code_block(doc, code_lines)
            continue

        if stripped.startswith("<!--"):
            close_idx = None
            for scan in range(index, len(lines)):
                if "-->" in lines[scan]:
                    close_idx = scan
                    break
            if close_idx is not None:
                after = lines[close_idx].split("-->", 1)[1].strip()
                if after:
                    lines[close_idx] = after
                    index = close_idx
                else:
                    index = close_idx + 1
            else:
                index += 1
            continue

        if stripped.startswith(MATH_BLOCK_START):
            math_lines: list[str] = []
            remainder = stripped[2:]
            if MATH_BLOCK_START in remainder:
                math_body, trailing = remainder.split(MATH_BLOCK_START, 1)
                if math_body.strip():
                    math_lines.append(math_body)
                if trailing.strip():
                    lines[index] = trailing.strip()
                else:
                    index += 1
            else:
                if remainder:
                    math_lines.append(remainder)
                index += 1
                while index < len(lines) and MATH_BLOCK_START not in lines[index]:
                    math_lines.append(lines[index])
                    index += 1
                if index < len(lines):
                    before, trailing = lines[index].split(MATH_BLOCK_START, 1)
                    if before.strip():
                        math_lines.append(before.strip())
                    if trailing.strip():
                        lines[index] = trailing.strip()
                    else:
                        index += 1
            math_text = _xml_safe("\n".join(math_lines).strip())
            if math_text:
                paragraph = doc.add_paragraph()
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = paragraph.add_run(math_text)
                run.italic = True
                run.font.name = "Cambria Math"
            continue

        if _is_html_table_start(lines, index):
            table_markup: list[str] = []
            table_depth = 0
            seen_table = False
            while index < len(lines):
                current_line = lines[index]
                table_markup.append(current_line)
                opens = len(re.findall(r"<table\b", current_line, re.I))
                closes = len(re.findall(r"</table>", current_line, re.I))
                if opens:
                    seen_table = True
                table_depth += opens - closes
                index += 1
                if seen_table and table_depth <= 0:
                    break
            while index < len(lines) and HTML_TABLE_WRAPPER_CLOSE_RE.fullmatch(lines[index].strip()):
                table_markup.append(lines[index])
                index += 1
            markup = "\n".join(table_markup)
            parser = _HtmlTableParser()
            parser.feed(markup)
            parser.close()
            for parsed_rows in parser.tables:
                _add_html_table(doc, parsed_rows, assets_dir=assets_dir, job_id=job_id)
            continue

        if "|" in stripped and index + 1 < len(lines) and TABLE_SEPARATOR_RE.match(lines[index + 1]):
            rows = [_split_pipe_row(stripped)]
            index += 2
            while index < len(lines) and lines[index].strip() and "|" in lines[index]:
                if TABLE_SEPARATOR_RE.match(lines[index]):
                    index += 1
                    continue
                rows.append(_split_pipe_row(lines[index]))
                index += 1
            _add_table(doc, rows, assets_dir=assets_dir, job_id=job_id)
            continue

        heading_match = HEADING_RE.match(stripped)
        if heading_match:
            level = min(len(heading_match.group(1)), 4)
            paragraph = doc.add_heading("", level=level)
            _add_inline(paragraph, heading_match.group(2), assets_dir=assets_dir, job_id=job_id)
            index += 1
            continue

        if HORIZONTAL_RULE_RE.match(line):
            paragraph = doc.add_paragraph()
            _add_bottom_border(paragraph)
            index += 1
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[index]))
                index += 1
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Inches(0.25)
            paragraph.paragraph_format.right_indent = Inches(0.1)
            _shade_paragraph(paragraph, "F7F2E8")
            _add_inline(paragraph, " ".join(part.strip() for part in quote_lines), assets_dir=assets_dir, job_id=job_id, italic=True)
            continue

        if STANDALONE_HTML_IMAGE_RE.fullmatch(stripped):
            for img_match in HTML_IMAGE_RE.finditer(stripped):
                source = img_match.group(1) or img_match.group(2) or ""
                image_path = _resolve_local_image(source, assets_dir, job_id)
                if image_path:
                    paragraph = doc.add_paragraph()
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    _add_picture_run(paragraph, image_path, "", max_width)
            index += 1
            continue

        list_match = LIST_RE.match(line)
        if list_match:
            whitespace, marker, body = list_match.groups()
            level = min(len(whitespace.expandtabs(4)) // 2, 2)
            ordered = marker[0].isdigit()
            if ordered:
                style = "List Number"
            elif level == 0:
                style = "List Bullet"
            else:
                style = "List Bullet 2"
            try:
                paragraph = doc.add_paragraph(style=style)
            except KeyError:
                paragraph = doc.add_paragraph()
                paragraph.paragraph_format.left_indent = Inches(0.25 * (level + 1))
            _add_inline(paragraph, body, assets_dir=assets_dir, job_id=job_id)
            index += 1
            continue

        paragraph_lines = [stripped]
        index += 1
        while index < len(lines) and not _is_block_start(lines, index):
            paragraph_lines.append(lines[index].strip())
            index += 1
        paragraph = doc.add_paragraph()
        _add_inline(paragraph, " ".join(part for part in paragraph_lines if part), assets_dir=assets_dir, job_id=job_id, max_image_width=max_width)

    temp = destination.with_name(f"{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        doc.save(temp)
        temp.replace(destination)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    return destination
