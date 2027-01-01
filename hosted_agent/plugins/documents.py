"""Generates Word, PDF, Excel, PowerPoint and text files."""

import io
import re
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape, quoteattr

from docx import Document
from docx.shared import Pt
from markdown_it import MarkdownIt
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from pptx import Presentation
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .base import Plugin, ToolContext, ToolResult, tool


class CreateDocument(BaseModel):
    filename: str = Field(description="File name without extension")
    format: Literal["docx", "pdf", "md", "txt", "html", "csv"]
    content: str = Field(
        description="Markdown for docx and pdf (headings, lists, tables, bold, italic, code, links). "
        "For the other formats, the exact file content. In md, start with a heading, and write each thing to "
        "do as its own line “- [ ] text”, so that it can be ticked off."
    )


class Sheet(BaseModel):
    name: str
    rows: list[list[str | int | float | bool | None]] = Field(
        description="Rows of cells. The first row is the header. Text starting with = is a formula."
    )


class CreateSpreadsheet(BaseModel):
    filename: str = Field(description="File name without extension")
    sheets: list[Sheet] = Field(min_length=1)


class Slide(BaseModel):
    title: str
    bullets: list[str] = []
    notes: str = Field(default="", description="Speaker notes")


class CreatePresentation(BaseModel):
    filename: str = Field(description="File name without extension")
    title: str
    subtitle: str = ""
    slides: list[Slide] = Field(min_length=1)


class DocumentsPlugin(Plugin):
    name = "documents"

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__(config)
        self.fonts = _register_fonts(config.get("font_dir", "/usr/share/fonts/truetype/dejavu"))

    @tool(
        "create_document",
        "Create a file, if the user asks for a file or for a list or note to keep and change over time. Put "
        "any other checklist, plan or summary right into your answer as Markdown, where the user can tick "
        "off each “- [ ] ” line. Use md unless another format is asked for: it opens in this app, and can be "
        "ticked off, edited and downloaded.",
    )
    async def create_document(self, context: ToolContext, args: CreateDocument) -> ToolResult:
        if args.format == "docx":
            data = markdown_to_docx(args.content)
        elif args.format == "pdf":
            data = markdown_to_pdf(args.content, self.fonts)
        else:
            data = args.content.encode()
        return await _save(context, args.filename, args.format, data)

    @tool("create_spreadsheet", "Create an Excel workbook for the user to download.")
    async def create_spreadsheet(self, context: ToolContext, args: CreateSpreadsheet) -> ToolResult:
        return await _save(context, args.filename, "xlsx", build_workbook(args.sheets))

    @tool("create_presentation", "Create a PowerPoint deck for the user to download.")
    async def create_presentation(self, context: ToolContext, args: CreatePresentation) -> ToolResult:
        return await _save(context, args.filename, "pptx", build_deck(args))


async def _save(context: ToolContext, filename: str, extension: str, data: bytes) -> ToolResult:
    stem = filename.removesuffix(f".{extension}") or "document"
    file = await context.save_file(f"{stem}.{extension}", data)
    return ToolResult(f"Created {file.name} (id {file.id}, {file.size} bytes).", files=[file])


# --- Markdown ---------------------------------------------------------------------------------------


def _parse(text: str) -> list[Any]:
    return MarkdownIt("commonmark").enable("table").parse(text)


def _spans(inline: Any) -> list[tuple[str, set[str], str]]:
    """Flatten inline Markdown to (text, styles, link)."""
    spans, styles, link = [], [], ""
    for token in inline.children or []:
        if token.type in ("strong_open", "em_open"):
            styles.append(token.type.removesuffix("_open"))
        elif token.type in ("strong_close", "em_close"):
            styles.remove(token.type.removesuffix("_close"))
        elif token.type == "link_open":
            link = str(token.attrs.get("href", ""))
        elif token.type == "link_close":
            link = ""
        elif token.type in ("softbreak", "hardbreak"):
            spans.append((" " if token.type == "softbreak" else "\n", set(styles), link))
        elif token.content:
            spans.append(
                (token.content, {*styles, "code"} if token.type == "code_inline" else set(styles), link)
            )
    return spans


def _tables(tokens: list[Any], start: int) -> tuple[list[list[Any]], int]:
    """Read the table that opens at `start`. Returns its rows of inline tokens and its last index."""
    rows: list[list[Any]] = []
    for index in range(start, len(tokens)):
        token = tokens[index]
        if token.type == "tr_open":
            rows.append([])
        elif token.type == "inline":
            rows[-1].append(token)
        elif token.type == "table_close":
            return rows, index
    return rows, len(tokens) - 1


def markdown_to_docx(text: str) -> bytes:
    document = Document()

    def fill(paragraph: Any, inline: Any) -> None:
        for content, styles, link in _spans(inline):
            run = paragraph.add_run(content)
            run.bold = "strong" in styles or None
            run.italic = "em" in styles or None
            if "code" in styles:
                run.font.name = "Consolas"
            if link:
                run.underline = True
                if link != content:
                    paragraph.add_run(f" ({link})")

    tokens, lists, heading, index = _parse(text), [], 0, 0
    first_in_item = False
    while index < len(tokens):
        token = tokens[index]
        if token.type in ("bullet_list_open", "ordered_list_open"):
            lists.append("List Bullet" if token.type == "bullet_list_open" else "List Number")
        elif token.type in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif token.type == "list_item_open":
            first_in_item = True
        elif token.type == "heading_open":
            heading = int(token.tag[1])
        elif token.type == "inline":
            if heading:
                fill(document.add_heading(level=heading), token)
                heading = 0
            elif lists and first_in_item:
                depth = min(len(lists), 3)
                fill(document.add_paragraph(style=lists[-1] + (f" {depth}" if depth > 1 else "")), token)
                first_in_item = False
            else:
                fill(document.add_paragraph(style="List Continue" if lists else None), token)
        elif token.type in ("fence", "code_block"):
            run = document.add_paragraph().add_run(token.content.rstrip("\n"))
            run.font.name, run.font.size = "Consolas", Pt(9)
        elif token.type == "table_open":
            rows, index = _tables(tokens, index)
            table = document.add_table(rows=len(rows), cols=max(map(len, rows)), style="Light Grid Accent 1")
            for r, row in enumerate(rows):
                for c, cell in enumerate(row):
                    fill(table.cell(r, c).paragraphs[0], cell)
        elif token.type == "hr":
            document.add_paragraph("_" * 40)
        index += 1
    return _bytes(document.save)


def _register_fonts(directory: str) -> dict[str, str]:
    """Use DejaVu for PDFs if it is installed, because the built-in PDF fonts cover only Latin text."""
    files = {
        "": "DejaVuSans.ttf",
        "b": "DejaVuSans-Bold.ttf",
        "mono": "DejaVuSansMono.ttf",
    }
    if not all((Path(directory) / f).is_file() for f in files.values()):
        return {"": "Helvetica", "b": "Helvetica-Bold", "mono": "Courier"}
    for key, file in files.items():
        pdfmetrics.registerFont(TTFont(f"Doc{key}", str(Path(directory) / file)))
    # DejaVu's oblique isn't in the slim package, so italics fall back to upright.
    pdfmetrics.registerFontFamily("Doc", normal="Doc", bold="Docb", italic="Doc", boldItalic="Docb")
    return {"": "Doc", "b": "Docb", "mono": "Docmono"}


def markdown_to_pdf(text: str, fonts: dict[str, str]) -> bytes:
    sheet = getSampleStyleSheet()
    body = ParagraphStyle(
        "body", sheet["BodyText"], fontName=fonts[""], fontSize=10.5, leading=15, spaceAfter=6
    )
    cell = ParagraphStyle("cell", body, fontSize=9, leading=12, spaceAfter=0)
    code = ParagraphStyle(
        "code", fontName=fonts["mono"], fontSize=8.5, leading=11, spaceAfter=8, leftIndent=6
    )

    def markup(inline: Any) -> str:
        parts = []
        for content, styles, link in _spans(inline):
            part = escape(content).replace("\n", "<br/>")
            if "code" in styles:
                part = f'<font face="{fonts["mono"]}">{part}</font>'
            if "strong" in styles:
                part = f"<b>{part}</b>"
            if "em" in styles:
                part = f"<i>{part}</i>"
            if re.match(r"https?://|mailto:", link):
                part = f'<a href={quoteattr(link)} color="#1a56db">{part}</a>'
            parts.append(part)
        return "".join(parts)

    tokens, story, lists, heading, index, bullet = _parse(text), [], [], 0, 0, None
    while index < len(tokens):
        token = tokens[index]
        if token.type == "bullet_list_open":
            lists.append(None)
        elif token.type == "ordered_list_open":
            lists.append(int(token.attrs.get("start", 1)))
        elif token.type in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif token.type == "list_item_open":
            bullet = "•" if lists[-1] is None else f"{lists[-1]}."
            if lists[-1] is not None:
                lists[-1] += 1
        elif token.type == "heading_open":
            heading = int(token.tag[1])
        elif token.type == "inline":
            if heading:
                size = {1: 20, 2: 15, 3: 12.5}.get(heading, 11)
                style = ParagraphStyle(
                    f"h{heading}", body, fontName=fonts["b"], fontSize=size, leading=size * 1.3,
                    spaceBefore=size * 0.6, keepWithNext=1,
                )  # fmt: skip
                story.append(Paragraph(markup(token), style))
                heading = 0
            else:
                indent = 16 * len(lists)
                style = ParagraphStyle(
                    f"p{indent}", body, leftIndent=indent, bulletIndent=max(indent - 14, 0),
                    bulletFontName=fonts[""], spaceAfter=3 if lists else 6,
                )  # fmt: skip
                story.append(Paragraph(markup(token), style, bulletText=bullet))
                bullet = None
        elif token.type in ("fence", "code_block"):
            story.append(Preformatted(token.content.rstrip("\n"), code, maxLineLength=95))
        elif token.type == "table_open":
            rows, index = _tables(tokens, index)
            columns = max(map(len, rows))
            data = [[Paragraph(markup(c), cell) for c in row] + [""] * (columns - len(row)) for row in rows]
            table = Table(data, repeatRows=1, colWidths=[170 * mm / columns] * columns)
            table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f6")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#c5ccd8")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story += [table, Spacer(1, 8)]
        elif token.type == "hr":
            story.append(
                HRFlowable(width="100%", color=colors.HexColor("#c5ccd8"), spaceBefore=6, spaceAfter=8)
            )
        index += 1

    def build(buffer: io.BytesIO) -> None:
        margins = {f"{side}Margin": 20 * mm for side in ("left", "right", "top", "bottom")}
        SimpleDocTemplate(buffer, pagesize=A4, **margins).build(story or [Spacer(1, 1)])

    return _bytes(build)


# --- Office -----------------------------------------------------------------------------------------


def build_workbook(sheets: list[Sheet]) -> bytes:
    workbook = Workbook(write_only=True)
    used: set[str] = set()
    for sheet in sheets:
        base = re.sub(r"[\[\]:*?/\\]", " ", sheet.name).strip()[:28] or "Sheet"
        name, number = base, 2
        while name.lower() in used:
            name, number = f"{base} {number}", number + 1
        used.add(name.lower())
        tab = workbook.create_sheet(name)
        tab.freeze_panes = "A2"
        for column in range(max((len(r) for r in sheet.rows), default=0)):
            widest = max(
                (len(str(r[column])) for r in sheet.rows if column < len(r) and r[column] is not None),
                default=0,
            )
            tab.column_dimensions[_letter(column)].width = min(max(widest + 2, 10), 60)
        for number, row in enumerate(sheet.rows):
            cells = [WriteOnlyCell(tab, value=value) for value in row]
            for item in cells:
                item.font = Font(bold=number == 0)
            tab.append(cells)
    return _bytes(workbook.save)


def _letter(index: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(index + 1)


def build_deck(args: CreatePresentation) -> bytes:
    deck = Presentation()
    cover = deck.slides.add_slide(deck.slide_layouts[0])
    cover.shapes.title.text = args.title
    cover.placeholders[1].text = args.subtitle
    for item in args.slides:
        slide = deck.slides.add_slide(deck.slide_layouts[1 if item.bullets else 5])
        slide.shapes.title.text = item.title
        if item.bullets:
            slide.placeholders[1].text_frame.text = "\n".join(item.bullets)
        if item.notes:
            slide.notes_slide.notes_text_frame.text = item.notes
    return _bytes(deck.save)


def _bytes(save: Any) -> bytes:
    buffer = io.BytesIO()
    save(buffer)
    return buffer.getvalue()
