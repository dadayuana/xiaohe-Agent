"""Only selected attachments are read. Opaque uploads are never executed."""
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree

LIMIT = 25_000_000


def check_office_zip(path):
    with ZipFile(path) as package:
        entries = package.infolist()
        if len(entries) > 3000 or sum(item.file_size for item in entries) > 80_000_000:
            raise ValueError("Office 文件解压后的体积超限")
        if any(item.flag_bits & 1 for item in entries):
            raise ValueError("不支持加密的 Office 文件")


def read_attachment(path, name):
    suffix = Path(name).suffix.lower()
    if suffix in {".txt", ".md", ".csv", ".json", ".tsv", ".log", ".xml", ".html"}:
        with path.open("rb") as f:
            return f.read(400_001).decode("utf-8-sig", errors="strict")[:100_000]
    if suffix == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(path)
        if r.is_encrypted or len(r.pages) > 100:
            raise ValueError("不支持加密 PDF 或超过 100 页的 PDF")
        return "\n".join(f"第 {n+1} 页\n{text}" for n, p in enumerate(r.pages)
                         if (text := p.extract_text()))[:100_000]
    if suffix == ".docx":
        check_office_zip(path)
        with ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 4_000_000:
                raise ValueError("Word 正文过大")
            root = ElementTree.fromstring(z.read(info))
        return "\n".join(t.text for t in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t") if t.text)[:100_000]
    if suffix == ".xlsx":
        check_office_zip(path)
        from openpyxl import load_workbook
        with path.open("rb") as stream:
            book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            try:
                return "\n".join(f"{sheet.title}: " + " | ".join(str(v) if v is not None else "" for v in row)
                                 for sheet in book.worksheets[:10] if sheet.sheet_state == "visible"
                                 for row in sheet.iter_rows(max_row=160, max_col=45, values_only=True)
                                 if any(v is not None for v in row))[:100_000]
            finally:
                book.close()
    return ""
