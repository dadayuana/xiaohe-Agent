from pathlib import Path
import shutil

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from xiaohe import office


def _text_pdf(path, lines):
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=600, height=500)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F0"): font}),
    })
    commands = ["BT /F0 24 Tf 30 450 Td"]
    for line in lines:
        line = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        commands.append(f"({line}) Tj 0 -42 Td")
    commands.append("ET")
    content = DecodedStreamObject()
    content.set_data("\n".join(commands).encode("latin-1"))
    page[NameObject("/Contents")] = pdf._add_object(content)
    pdf.write(path)


def _template(path):
    book = Workbook()
    sheet = book.active
    sheet.title = "Budget"
    sheet.append(["ID", "Amount", "Status", "Memo", "Total"])
    sheet.append(["A-101", None, None, None, "=SUM(B2:B3)"])
    sheet.append(["B-202", None, None, "DO NOT REPLACE"])
    sheet.freeze_panes = "B2"
    sheet.column_dimensions["B"].width = 28
    sheet["B2"].fill = PatternFill("solid", fgColor="FFFFCC")
    secret = book.create_sheet("Ignore")
    secret["A1"] = "Amount"
    secret.sheet_state = "hidden"
    book.save(path)


def test_evidence_preserves_formula_format_and_user_values(tmp_path):
    template, a, b, out = [tmp_path / n for n in ("template-without-extension", "source-a-without-extension", "source-b-without-extension", "out.xlsx")]
    _template(template)
    _text_pdf(a, ["ID: A-101", "Amount: 2860", "Status: approved", "Memo: =1+1",
                  "ID: NOT-IN-WORKBOOK", "Amount: 99999"])
    _text_pdf(b, ["ID: A-101", "Status: rejected", "ID: B-202", "Amount: 4590",
                  "Status: Unknown", "Memo: Replace"])
    original = template.read_bytes()
    def propose(data):
        assert data["pages"][1]["source_id"] == "P2"
        return {"proposals": [
            {"id": "Budget!B2", "source_id": "P2", "page": 1, "value": "4590",
             "quote": "ID: B-202\nAmount: 4590"},
            {"id": ["Budget!B2"]},
            {"id": "Budget!B2", "source_id": "P1", "page": 1, "value": "2860",
             "quote": "ID: A-101\nAmount: 2860"},
        ]}
    report = office.fill_workbook(template, [("original A.pdf", a), ("original B.pdf", b)], out, propose=propose)
    assert report["filled"] == 3
    assert {x["source"] for x in report["cells"]} == {"original A.pdf", "original B.pdf"}
    assert all(x["page"] == 1 and x["quote"] for x in report["cells"])
    assert {x["reason"] for x in report["unfilled"]} == {"conflicting_sources", "insufficient_evidence"}
    assert any("2 条" in s for s in report["warnings"])
    assert template.read_bytes() == original
    with open(out, "rb") as f:
        book = load_workbook(f)
        sheet = book["Budget"]
        assert (sheet["B2"].value, sheet["B3"].value) == (2860, 4590)
        assert sheet["C2"].value is None and sheet["C3"].value is None
        assert sheet["D2"].value == "=1+1" and sheet["D2"].data_type == "s"
        assert sheet["D3"].value == "DO NOT REPLACE"
        assert sheet["E2"].value == "=SUM(B2:B3)" and sheet["E2"].data_type == "f"
        assert sheet["B2"].fill.fgColor.rgb == "00FFFFCC"
        assert sheet.column_dimensions["B"].width == 28 and sheet.freeze_panes == "B2"
        assert book["Ignore"].sheet_state == "hidden" and book["Ignore"]["B1"].value is None


def test_model_alternative_separator_is_verified_and_no_blank_success(tmp_path):
    template, pdf, out = [tmp_path / n for n in ("table.xlsx", "raw.pdf", "filled.xlsx")]
    _template(template)
    _text_pdf(pdf, ["ID: A-101", "Amount - 2860"])
    with pytest.raises(office.OfficeError, match="未找到可安全回填"):
        office.fill_workbook(template, [("source.pdf", pdf)], out)
    assert not out.exists()
    report = office.fill_workbook(template, [("source.pdf", pdf)], out, propose=lambda data: {
        "proposals": [{"id": "Budget!B2", "source_id": "P1", "page": 1,
                       "value": "2860", "quote": "ID: A-101\nAmount - 2860"}],
    })
    assert report["filled"] == 1
    assert load_workbook(out).active["B2"].value == 2860
    with pytest.raises(office.OfficeError, match="不能覆盖"):
        office.fill_workbook(template, [("source.pdf", pdf)], out)


def test_raster_only_pdfs_run_local_ocr(tmp_path):
    if not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        pytest.skip("native Poppler and Tesseract are optional")
    tools = office._ocr_tools()
    if not tools or "eng" not in tools[2]:
        pytest.skip("English Tesseract language data required for this fixture")
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    ImageFont = pytest.importorskip("PIL.ImageFont")
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 70) if font_path.is_file() else ImageFont.load_default(size=72)

    template, a, b, out = [tmp_path / n for n in ("sheet.xlsx", "scan A.pdf", "scan B.pdf", "out.xlsx")]
    _template(template)
    for path, identifier, value in [(a, "A-101", 2860), (b, "B-202", 4590)]:
        pic = Image.new("RGB", (1400, 580), "white")
        ImageDraw.Draw(pic).multiline_text((90, 120), f"ID: {identifier}\nAmount: {value}",
                                           font=font, fill="black", spacing=38)
        pic.save(path, "PDF", resolution=140)
        assert PdfReader(path).pages[0].extract_text().strip() == ""
    audit = office.fill_workbook(template, [("first scan", a), ("second scan", b)], out)
    assert audit["filled"] == 2
    assert all(c["method"] == "ocr" and c["page"] == 1 for c in audit["cells"])
    sheet = load_workbook(out).active
    assert (sheet["B2"].value, sheet["B3"].value, sheet["E2"].value) == (2860, 4590, "=SUM(B2:B3)")
    assert sheet["B2"].fill.fgColor.rgb == "00FFFFCC"


def test_chinese_raster_language_packs_optional(tmp_path):
    tools = office._ocr_tools()
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    if not tools or "chi_sim" not in tools[2] or not font_path.is_file():
        pytest.skip("local simplified Chinese OCR language pack and Noto CJK font required")
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    ImageFont = pytest.importorskip("PIL.ImageFont")
    font = ImageFont.truetype(str(font_path), 82, index=2)
    book = Workbook()
    book.active.append(["项目编号", "金额", "未提供字段", "合计"])
    book.active.append(["ABC-105", None, None, "=SUM(B2:B3)"])
    book.active.append(["DEF-206"])
    template, first, second, out = [tmp_path / s for s in ("template.xlsx", "a.pdf", "b.pdf", "out.xlsx")]
    book.save(template)
    for path, key, price in [(first, "ABC-105", 2860), (second, "DEF-206", 4590)]:
        pic = Image.new("RGB", (1750, 500), "white")
        ImageDraw.Draw(pic).multiline_text((110, 70), f"项目编号： {key}\n金额： {price}",
                                           font=font, fill="black", spacing=35)
        pic.save(path, "PDF", resolution=170)
        assert PdfReader(path).pages[0].extract_text().strip() == ""
    audit = office.fill_workbook(template, [("第一份.pdf", first), ("第二份.pdf", second)], out)
    assert audit["filled"] == 2
    sheet = load_workbook(out).active
    assert (sheet["B2"].value, sheet["B3"].value, sheet["D2"].value) == (2860, 4590, "=SUM(B2:B3)")
