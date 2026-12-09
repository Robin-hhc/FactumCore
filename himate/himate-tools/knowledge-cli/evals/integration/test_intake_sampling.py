"""Upload sampling outcomes through the public CLI, without document conversion."""

from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from integration import test_single_file_cli as cli_support


knowledge = cli_support.knowledge
invoke = cli_support.invoke


def stage(directory, name, data):
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": name, "staged_path": str(path), "size": len(data), "sha256": sha256(data).hexdigest()}


def packaged(value):
    stream = BytesIO()
    value.save(stream)
    return stream.getvalue()


def preflight(root, files, *, launcher=()):
    status, result = invoke(root, "raw", "preflight", request={"files": files}, launcher=launcher)
    assert status == 0 and result["status"] == "ok", result
    return result["data"]


def pdf_bytes(*, pages=1, text=None, encrypted=False):
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
    if text:
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): writer._add_object(font)})})
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(content)
    if encrypted:
        writer.encrypt("private-test-password")
    result = BytesIO()
    writer.write(result)
    return result.getvalue()


def deny_imports(*names):
    program = """
import importlib.abc
import runpy
import sys
denied = set(sys.argv.pop(1).split(','))
class DenyImports(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in denied:
            raise ImportError('Isolated missing dependency: ' + fullname, name=fullname)
sys.meta_path.insert(0, DenyImports())
sys.argv.pop(0)
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    return ("-c", program, ",".join(names))


def test_manual_preflight_skips_optional_parsers_without_skipping_attachment_checks(knowledge, tmp_path):
    document = stage(tmp_path, "manual.pdf", pdf_bytes(text="MANUAL_PREVIEW_TIMEOUT"))
    document["sample"] = False
    markdown = stage(tmp_path, "notes.md", b"# Linked note\n![diagram](diagram.png)\n")
    markdown["sample"] = False
    image = BytesIO()
    Image.new("RGB", (8, 8), "navy").save(image, format="PNG")
    asset = stage(tmp_path, "diagram.png", image.getvalue())
    result = preflight(knowledge, [document, markdown, asset],
                       launcher=deny_imports("pypdf", "docx", "openpyxl", "pptx"))
    rows = {row["path"]: row for row in result["items"]}
    assert set(rows) == {"manual.pdf", "notes.md"}
    for row in rows.values():
        assert row["sampling"] == {"status": "skipped", "message": "已跳过正文取样，请手动选择分类"}
        assert row["excerpt"] == ""
    assert rows["notes.md"]["attachments"] == [
        {"reference": "diagram.png", "path": "diagram.png", "status": "present"}]


def test_manual_preflight_skip_retains_size_and_intent_validation(knowledge, tmp_path):
    document = stage(tmp_path, "manual.pdf", pdf_bytes())
    document["sample"] = "false"
    status, result = invoke(knowledge, "raw", "preflight", request={"files": [document]})
    assert status != 0 and result["diagnostics"][0]["code"] == "INTAKE_FILES_INVALID", result
    document["sample"] = False
    document["size"] += 1
    status, result = invoke(knowledge, "raw", "preflight", request={"files": [document]})
    assert status != 0 and result["diagnostics"][0]["code"] == "RAW_STAGE_MISMATCH", result


def test_preflight_reports_body_evidence_and_reads_native_office_tables(knowledge, tmp_path):
    marker = "WIRELESS_TABLE_RETRY_THREE"
    document = Document()
    document.add_table(rows=1, cols=1).cell(0, 0).text = marker
    slides = Presentation()
    slide = slides.slides.add_slide(slides.slide_layouts[6])
    slide.shapes.add_table(1, 1, Inches(1), Inches(1), Inches(5), Inches(1)).table.cell(0, 0).text = marker
    empty_workbook = Workbook()
    empty_workbook.active.title = "Worksheet title without body"
    image = BytesIO()
    Image.new("RGB", (12, 8), "navy").save(image, format="PNG")
    files = [
        stage(tmp_path, "notes.md", b"# Wireless\nRetry no more than three times.\n"),
        stage(tmp_path, "table.docx", packaged(document)),
        stage(tmp_path, "table.pptx", packaged(slides)),
        stage(tmp_path, "empty.xlsx", packaged(empty_workbook)),
        stage(tmp_path, "standalone.png", image.getvalue()),
    ]
    result = preflight(knowledge, files)
    rows = {row["path"]: row for row in result["items"]}
    for name in ("notes.md", "table.docx", "table.pptx"):
        assert rows[name]["sampling"]["status"] == "sampled"
        assert rows[name]["sampling"]["message"]
    assert marker in rows["table.docx"]["excerpt"]
    assert marker in rows["table.pptx"]["excerpt"]
    assert rows["empty.xlsx"]["excerpt"] == "Worksheet title without body"
    for name in ("empty.xlsx", "standalone.png"):
        assert rows[name]["sampling"]["status"] == "no_text"
        assert "dependency" not in rows[name]["sampling"]
    assert result["ignored"] == []
    assert list((knowledge / "knowledge").iterdir()) == []
    assert not (knowledge / ".build").exists()


@pytest.mark.parametrize(("suffix", "module", "dependency"), [
    ("pdf", "pypdf", "pypdf"), ("docx", "docx", "python-docx"),
    ("xlsx", "openpyxl", "openpyxl"), ("pptx", "pptx", "python-pptx"),
])
def test_preflight_identifies_missing_native_dependency_without_installing(knowledge, tmp_path, suffix, module, dependency):
    files = [stage(tmp_path, "missing." + suffix, b"Unopened while parser is unavailable"),
             stage(tmp_path, "normal.md", b"# Wireless retry\nThree attempts maximum.\n")]
    result = preflight(knowledge, files, launcher=deny_imports(module, "docling", "docling_core"))
    rows = {row["path"]: row for row in result["items"]}
    assert rows["normal.md"]["sampling"]["status"] == "sampled"
    assert rows["missing." + suffix]["sampling"] == {
        "status": "missing_dependency", "message": f"无法加载 {dependency} 取样依赖，请检查执行端环境", "dependency": dependency,
    }
    assert rows["missing." + suffix]["excerpt"] == ""


@pytest.mark.parametrize("suffix", ["docx", "xlsx", "pptx"])
def test_preflight_reports_known_transitive_import_dependency(knowledge, tmp_path, suffix):
    result = preflight(knowledge, [stage(tmp_path, "missing." + suffix, b"Unopened without lxml")],
                       launcher=deny_imports("lxml"))
    assert result["items"][0]["sampling"] == {
        "status": "missing_dependency", "dependency": "lxml",
        "message": "无法加载 lxml 取样依赖，请检查执行端环境",
    }


@pytest.mark.parametrize("failure", ["encrypted-pdf", "corrupt-pdf", "broken-docx", "broken-pptx", "broken-xlsx"])
def test_preflight_keeps_good_files_when_one_native_document_is_unreadable(knowledge, tmp_path, failure):
    if failure == "encrypted-pdf":
        data, suffix = pdf_bytes(text="Encrypted", encrypted=True), "pdf"
    elif failure == "corrupt-pdf":
        data, suffix = b"%PDF-1.4\nnot a complete PDF", "pdf"
    else:
        data, suffix = b"Damaged archive bytes", failure.split("-", 1)[1]
    files = [stage(tmp_path, "normal.md", b"# Working document\nKeep this file.\n"),
             stage(tmp_path, "unreadable." + suffix, data)]
    result = preflight(knowledge, files)
    assert result["ignored"] == []
    rows = {row["path"]: row for row in result["items"]}
    assert rows["normal.md"]["sampling"]["status"] == "sampled"
    failed = rows["unreadable." + suffix]
    assert failed["sampling"]["status"] == "unreadable"
    if failure == "encrypted-pdf":
        assert failed["sampling"]["message"] == "PDF已加密，请先解密后重新上传"
    elif failure == "corrupt-pdf":
        assert failed["sampling"]["message"] == "无法解析PDF，请检查文件或重新导出"
    assert "dependency" not in failed["sampling"]
    assert str(tmp_path) not in failed["sampling"]["message"]
    assert failed["title"] == "unreadable" and failed["excerpt"] == ""


@pytest.mark.parametrize(("suffix", "member"), [
    ("docx", "word/document.xml"), ("pptx", "ppt/presentation.xml"), ("xlsx", "xl/worksheets/sheet1.xml"),
])
def test_preflight_reports_malformed_office_xml_per_file(knowledge, tmp_path, suffix, member):
    if suffix == "docx":
        document = Document()
        document.add_paragraph("Wireless")
    elif suffix == "pptx":
        document = Presentation()
        document.slides.add_slide(document.slide_layouts[6])
    else:
        document = Workbook()
        document.active.append(["Wireless"])
    corrupted = BytesIO()
    with ZipFile(BytesIO(packaged(document))) as original, ZipFile(corrupted, "w") as target:
        for entry in original.infolist():
            target.writestr(entry, b"<broken" if entry.filename == member else original.read(entry.filename))
    files = [stage(tmp_path, "bad." + suffix, corrupted.getvalue()),
             stage(tmp_path, "good.md", b"# Good\nThis other document remains usable.\n")]
    rows = {row["path"]: row for row in preflight(knowledge, files)["items"]}
    assert rows["bad." + suffix]["sampling"]["status"] == "unreadable"
    assert rows["good.md"]["sampling"]["status"] == "sampled"


def test_native_sampling_succeeds_without_docling_and_preserves_clear_no_text_outcomes(knowledge, tmp_path):
    text = "WIRELESS_NATIVE_RETRY_THREE"
    doc = Document()
    doc.add_paragraph(text)
    book = Workbook()
    book.active.append([text])
    late_doc = Document()
    for _ in range(24):
        late_doc.add_paragraph("")
    late_doc.add_paragraph("Outside sample window")
    late_book = Workbook()
    late_book.active.cell(9, 1, "Outside sample window")
    slides = Presentation()
    slides.slides.add_slide(slides.slide_layouts[6]).shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = text
    late_slides = Presentation()
    for _ in range(5):
        final_slide = late_slides.slides.add_slide(late_slides.slide_layouts[6])
    final_slide.shapes.add_textbox(Inches(1), Inches(1), Inches(5), Inches(1)).text = "Outside sample window"
    files = [stage(tmp_path, name, data) for name, data in (
        ("native.pdf", pdf_bytes(text=text)), ("native.docx", packaged(doc)),
        ("native.xlsx", packaged(book)), ("native.pptx", packaged(slides)),
        ("blank.pdf", pdf_bytes()), ("late.pdf", pdf_bytes(pages=5, text="Outside sample window")),
        ("late.docx", packaged(late_doc)), ("late.xlsx", packaged(late_book)),
        ("late.pptx", packaged(late_slides)), ("empty.txt", b" \n\t"),
    )]
    result = preflight(knowledge, files, launcher=deny_imports("docling", "docling_core"))
    rows = {row["path"]: row for row in result["items"]}
    for name in ("native.pdf", "native.docx", "native.xlsx", "native.pptx"):
        assert rows[name]["sampling"]["status"] == "sampled"
        assert text in rows[name]["excerpt"]
    for name in ("blank.pdf", "late.pdf", "late.docx", "late.xlsx", "late.pptx", "empty.txt"):
        assert rows[name]["sampling"]["status"] == "no_text"
        assert "Outside sample window" not in rows[name]["excerpt"]


def test_preflight_preserves_gif_attachments_and_distinguishes_unsupported_extensions(knowledge, tmp_path):
    image = BytesIO()
    Image.new("RGB", (6, 4), "navy").save(image, format="GIF")
    files = [stage(tmp_path, "article.md", b"# Article\n![Figure](figure.gif)\n"),
             stage(tmp_path, "figure.gif", image.getvalue()),
             stage(tmp_path, "standalone.gif", image.getvalue())]
    files += [stage(tmp_path, "legacy." + suffix, b"Not parsed because extension is unsupported")
              for suffix in ("doc", "xls", "ppt", "json")]
    result = preflight(knowledge, files)
    assert [row["path"] for row in result["items"]] == ["article.md"]
    assert result["items"][0]["attachments"] == [{"reference": "figure.gif", "path": "figure.gif", "status": "present"}]
    ignored = {row["path"]: row["reason"] for row in result["ignored"]}
    assert set(ignored) == {"standalone.gif", "legacy.doc", "legacy.xls", "legacy.ppt", "legacy.json"}
    for suffix, modern in (("doc", "DOCX"), ("xls", "XLSX"), ("ppt", "PPTX")):
        assert modern in ignored["legacy." + suffix]
    assert "Markdown" in ignored["standalone.gif"]


@pytest.mark.parametrize(("field", "value", "code"), [
    ("path", "../escape.md", "INTAKE_PATH_INVALID"),
    ("sha256", "not-a-hash", "INTAKE_FILES_INVALID"),
    ("size", 1000, "RAW_STAGE_MISMATCH"),
    ("staged_path", "missing-stage-file", "RAW_INVALID_STAGE"),
])
def test_preflight_does_not_downgrade_unsafe_stage_input(knowledge, tmp_path, field, value, code):
    staged = stage(tmp_path, "safe.md", b"# Safe document\n")
    staged[field] = value
    status, result = invoke(knowledge, "raw", "preflight", request={"files": [staged]})
    assert status == 2 and result["status"] == "error", result
    assert result["diagnostics"][0]["code"] == code
    assert result["data"] == {}


def test_preflight_office_table_sampling_has_fixed_row_column_and_character_budgets(knowledge, tmp_path):
    document = Document()
    table = document.add_table(rows=9, cols=9)
    table.cell(0, 0).text = "VISIBLE_DOCX"
    table.cell(8, 0).text = "OUTSIDE_ROW"
    table.cell(0, 8).text = "OUTSIDE_COLUMN"
    for _ in range(3):
        last = document.add_table(rows=1, cols=1)
    last.cell(0, 0).text = "OUTSIDE_TABLE"
    slides = Presentation()
    slide = slides.slides.add_slide(slides.slide_layouts[6])
    table = slide.shapes.add_table(9, 9, Inches(1), Inches(1), Inches(5), Inches(4)).table
    table.cell(0, 0).text = "VISIBLE_PPTX"
    table.cell(8, 0).text = "OUTSIDE_ROW"
    table.cell(0, 8).text = "OUTSIDE_COLUMN"
    for _ in range(4):
        last_slide = slides.slides.add_slide(slides.slide_layouts[6])
    last_slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text = "OUTSIDE_SLIDE"
    large_document = Document()
    large_document.add_table(rows=8, cols=8)
    for row in large_document.tables[0].rows:
        for cell in row.cells:
            cell.text = "中" * 200
    large_slides = Presentation()
    slide = large_slides.slides.add_slide(large_slides.slide_layouts[6])
    table = slide.shapes.add_table(8, 8, Inches(1), Inches(1), Inches(5), Inches(4)).table
    for row in table.rows:
        for cell in row.cells:
            cell.text = "中" * 200
    rows = {row["path"]: row for row in preflight(knowledge, [
        stage(tmp_path, name, packaged(value)) for name, value in (
            ("bounded.docx", document), ("bounded.pptx", slides),
            ("large.docx", large_document), ("large.pptx", large_slides),
        )
    ])["items"]}
    assert "VISIBLE_DOCX" in rows["bounded.docx"]["excerpt"]
    assert "VISIBLE_PPTX" in rows["bounded.pptx"]["excerpt"]
    for row in rows.values():
        assert row["sampling"]["status"] == "sampled"
        assert len(row["excerpt"]) <= 1500
        assert "OUTSIDE_" not in row["excerpt"]
    assert len(rows["large.docx"]["excerpt"]) == 1500
    assert len(rows["large.pptx"]["excerpt"]) == 1500


def test_preflight_image_only_markdown_keeps_assets_without_claiming_text_evidence(knowledge, tmp_path):
    image = Image.new("RGB", (8, 6), "navy")
    png, jpeg = BytesIO(), BytesIO()
    image.save(png, format="PNG")
    image.save(jpeg, format="JPEG")
    files = [stage(tmp_path, "image-only.md", b"![Diagram](figure.png)\n"),
             stage(tmp_path, "figure.png", png.getvalue()), stage(tmp_path, "photo.jpg", jpeg.getvalue())]
    result = preflight(knowledge, files)
    assert [row["path"] for row in result["items"]] == ["image-only.md", "photo.jpg"]
    assert result["items"][0]["attachments"] == [{"reference": "figure.png", "path": "figure.png", "status": "present"}]
    for row in result["items"]:
        assert row["excerpt"] == ""
        assert row["sampling"]["status"] == "no_text"
    assert result["ignored"] == []
