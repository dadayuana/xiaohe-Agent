"""Evidence audit and conservative PDF-to-XLSX filling."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from pypdf import PdfReader
from pypdf.errors import PdfReadError


class OfficeError(ValueError):
    """An input or evidence error safe to show in the workbench."""


_MAX_FILE = 40 * 1024 * 1024
_MAX_PAGES = 80
_MAX_PAGE_CHARS = 10_000
_MAX_CHARS = 120_000
_MAX_FIELDS = 250
_MAX_ROWS = 140
_MAX_COLS = 45
_ID = re.compile(
    r"(?:项目|客户|供应商|合同|订单|记录|申请|工单|设备|人员)?(?:编号|编码|名称|姓名|序号)|"
    r"(?:(?:record|project|customer|order|contract|employee|item|supplier)\s+)?(?:id|name|number|no\.?)",
    re.IGNORECASE,
)
_NUMERIC = re.compile(r"金额|价格|总价|合计|数量|单价|税额|费用|成本|预算|amount|price|quantity|total|cost|budget", re.I)
_NUMBER = re.compile(r"[+-]?(?:[1-9]\d{0,2}(?:,\d{3})+|\d+)(?:\.\d+)?")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class _Field:
    sheet: str
    cell: str
    label: str
    key: str = ""
    key_label: str = ""

    @property
    def id(self):
        return f"{self.sheet}!{self.cell}"


def _text(value):
    return unicodedata.normalize("NFKC", str(value)).strip()


def _normal(value):
    return re.sub(r"\s+", " ", _text(value))


def _label(value):
    return isinstance(value, str) and 0 < len(_text(value)) <= 60 and not _CONTROL.search(value)


def _xlsx_guard(path):
    if not path.is_file() or path.stat().st_size > _MAX_FILE:
        raise OfficeError("XLSX 文件不存在或超过 40 MB。")
    try:
        with ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > 4000 or sum(i.file_size for i in infos) > 96 * 1024 * 1024:
                raise OfficeError("XLSX 解压后过大。")
            if any(i.flag_bits & 1 or "vbaproject" in i.filename.lower() for i in infos):
                raise OfficeError("不支持加密或含宏的工作簿，请另存为普通 XLSX。")
            if "[Content_Types].xml" not in z.namelist():
                raise OfficeError("文件不是可读取的 XLSX 工作簿。")
    except BadZipFile as exc:
        raise OfficeError("无法读取 XLSX 工作簿。") from exc


def _fields(book, warnings):
    targets = []
    for ws in book.worksheets[:10]:
        if ws.sheet_state != "visible" or ws.protection.sheet:
            continue
        if ws.max_row > _MAX_ROWS or ws.max_column > _MAX_COLS:
            warnings.append(f"{ws.title}：只检查前 {_MAX_ROWS} 行、{_MAX_COLS} 列。")
        rows = list(ws.iter_rows(max_row=min(ws.max_row, _MAX_ROWS),
                                 max_col=min(max(ws.max_column, 2), _MAX_COLS)))
        first = next((i for i, row in enumerate(rows) if any(c.value is not None for c in row)), 0)
        header = rows[first]
        head = header[0].value
        headers = {i: _text(c.value).rstrip(":") for i, c in enumerate(header[1:], 1) if _label(c.value)}
        if _label(head) and _ID.fullmatch(_text(head).rstrip(":")) and headers:
            for row in rows[first + 1:]:
                key = row[0].value
                if key is None or isinstance(key, bool) or row[0].data_type == "f" or not 0 < len(_text(key)) <= 90:
                    continue
                for i, label in headers.items():
                    c = row[i]
                    if c.value is None and not isinstance(c, MergedCell):
                        targets.append(_Field(ws.title, c.coordinate, label, _text(key), _text(head).rstrip(":")))
        else:
            for row in rows:
                label, c = row[0].value, row[1]
                if _label(label) and c.value is None and not isinstance(c, MergedCell):
                    targets.append(_Field(ws.title, c.coordinate, _text(label).rstrip(":")))
    if len(book.worksheets) > 10:
        warnings.append("仅检查前 10 张工作表。")
    if len(targets) > _MAX_FIELDS:
        warnings.append(f"仅检查前 {_MAX_FIELDS} 个空白字段。")
    return targets[:_MAX_FIELDS]


def _ocr_tools():
    poppler = shutil.which("pdftoppm")
    tess = shutil.which("tesseract")
    if not poppler or not tess:
        return None
    try:
        langs = subprocess.run([tess, "--list-langs"], check=True, timeout=4,
                               capture_output=True, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return None
    installed = set(langs.splitlines())
    selected = [lang for lang in ("chi_sim", "eng") if lang in installed]
    return (poppler, tess, "+".join(selected)) if selected else None


def _ocr(pdf, page, tools, sandbox, deadline):
    poppler, tess, langs = tools
    stem = sandbox / "page"
    png = stem.with_suffix(".png")
    if deadline <= time.monotonic():
        return ""
    png.unlink(missing_ok=True)
    try:
        subprocess.run([poppler, "-f", str(page), "-l", str(page), "-scale-to", "1800",
                        "-gray", "-singlefile", "-png", str(pdf.resolve()), str(stem)],
                       check=True, timeout=min(12, max(.1, deadline - time.monotonic())),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result = subprocess.run([tess, str(png), "stdout", "-l", langs, "--psm", "6"],
                                check=True, timeout=min(16, max(.1, deadline - time.monotonic())),
                                stdin=subprocess.DEVNULL, capture_output=True)
        return result.stdout.decode("utf-8", "replace")[:_MAX_PAGE_CHARS]
    except (OSError, subprocess.SubprocessError):
        return ""


def _get_pages(pdfs, warnings):
    pages = {}
    scanned = chars = unread = 0
    tools = None
    ocr_checked = False
    deadline = time.monotonic() + 120
    with tempfile.TemporaryDirectory(prefix="xiaohe-ocr-") as tmp:
        for i, (name, path) in enumerate(pdfs, 1):
            source = f"P{i}"
            path = Path(path)
            name = str(name)
            if not path.is_file() or path.stat().st_size > _MAX_FILE:
                warnings.append(f"{name}：文件不存在或超过 40 MB，未读取。")
                continue
            try:
                with path.open("rb") as stream:
                    reader = PdfReader(stream, strict=False)
                    if reader.is_encrypted:
                        warnings.append(f"{name}：PDF 已加密，未读取。")
                        continue
                    for number, page in enumerate(reader.pages, 1):
                        if scanned >= _MAX_PAGES or chars >= _MAX_CHARS or time.monotonic() >= deadline:
                            warnings.append("已达 PDF 页数、文字量或读取时限，未读取其余页面。")
                            if unread:
                                warnings.append(f"另有 {unread} 页没有可识别文字。")
                            return pages
                        scanned += 1
                        try:
                            extracted = page.extract_text() or ""
                        except Exception:
                            extracted = ""
                        method = "pdf-text"
                        if sum(c.isalnum() for c in extracted) < 4:
                            if not ocr_checked:
                                tools = _ocr_tools()
                                ocr_checked = True
                                if not tools:
                                    warnings.append("扫描 PDF 需要本机安装 pdftoppm、Tesseract 与对应语言包。")
                                elif "chi_sim" not in tools[2]:
                                    warnings.append("未安装 Tesseract 简体中文语言包，扫描件仅按已安装语言识别。")
                            extracted = _ocr(path, number, tools, Path(tmp), deadline) if tools else ""
                            method = "ocr"
                        if extracted.strip():
                            limit = min(_MAX_PAGE_CHARS, _MAX_CHARS - chars)
                            if len(extracted) > limit:
                                warnings.append(f"{name} 第 {number} 页文字只读取前 {limit} 字符。")
                            extracted = extracted[:limit]
                            chars += len(extracted)
                            pages[(source, number)] = {"source_id": source, "name": name, "page": number,
                                                       "text": extracted, "method": method}
                        else:
                            unread += 1
            except (ValueError, OSError, TypeError, RecursionError, EOFError, PdfReadError) as exc:
                warnings.append(f"{name}：PDF 读取失败（{type(exc).__name__}）。")
    if unread:
        warnings.append(f"{unread} 页没有可识别文字。")
    return pages


def _report(field, page, value, quote):
    return {"sheet": field.sheet, "cell": field.cell, "label": field.label, "value": value,
            "source": page["name"], "source_id": page["source_id"], "page": page["page"],
            "quote": quote, "method": page["method"]}


def _pair(label, line, extended=False):
    line = _text(line)
    delimiter = r"\s*[:=]\s*" if not extended else r"(?:\s*[:=]\s*|\s+[–—-]\s+|\s{2,}|\t+)"
    # Tesseract can place segmentation spaces between Chinese glyphs.
    match_label = "".join(
        re.escape(c) + (r"\s*" if i + 1 < len(label)
                        and "\u3400" <= c <= "\u9fff" and "\u3400" <= label[i + 1] <= "\u9fff" else "")
        for i, c in enumerate(label)
    )
    pattern = r"(?:^|[;|])\s*" + match_label + delimiter + r"([^;|]{1,200})(?:[;|]|$)"
    match = re.search(pattern, line, re.IGNORECASE) if label else None
    if not match:
        return ""
    value = match[1].strip()
    if _normal(value).casefold() in {"", "-", "—", "unknown", "n/a", "null", "未提供", "不详", "未知", "无数据"}:
        return ""
    return value


def _collect(field, page, extended=False):
    lines = page["text"].splitlines()
    anchor, key = -10, ""
    report = []
    for j, line in enumerate(lines):
        # Explicit anchor lines also terminate the previous row, even when this
        # row's identifier does not exist in the workbook.
        if field.key_label:
            identifier = _pair(field.key_label, line, extended)
            if identifier:
                anchor, key = j, _normal(identifier)
            if key != _normal(field.key) or j - anchor > 4:
                continue
        value = _pair(field.label, line, extended)
        if value and not _CONTROL.search(value):
            quote = "\n".join(lines[anchor if field.key else j:j + 1]).strip()
            if len(quote) <= 1000:
                report.append(_report(field, page, value, quote))
    return report


def _model_candidates(targets, pages, result, propose, warnings):
    if propose is None:
        return
    request = {"fields": [{"id": f.id, "label": f.label, "row_key": f.key} for f in targets],
               "pages": list(pages.values())}
    try:
        response = propose(request)
    except Exception:
        warnings.append("模型建议不可用，仅采用本地核验结果。")
        return
    suggestions = response.get("proposals") if isinstance(response, dict) else None
    if not isinstance(suggestions, list):
        warnings.append("模型没有返回可核验的字段建议。")
        return
    rejected = 0
    by_id = {f.id: f for f in targets}
    extended = {}
    accepted = set()
    for pick in suggestions[:_MAX_FIELDS * 3]:
        if not isinstance(pick, dict):
            rejected += 1
            continue
        i, src, n = pick.get("id"), pick.get("source_id"), pick.get("page")
        val, quote = pick.get("value"), pick.get("quote")
        if not all(isinstance(v, str) for v in (i, src, val, quote)) or type(n) is not int:
            rejected += 1
            continue
        if i not in by_id or len(quote) > 1000 or len(val) > 200:
            rejected += 1
            continue
        if i not in extended:
            extended[i] = [hit for page in pages.values() for hit in _collect(by_id[i], page, extended=True)]
        if any(hit["source_id"] == src and hit["page"] == n and _normal(hit["value"]) == _normal(val)
               and _normal(hit["quote"]) == _normal(quote) for hit in extended[i]):
            # Include all independently found matches for this field, not just the
            # model's submitted page, so source conflicts still leave the cell blank.
            if i not in accepted:
                result[i].extend(extended[i])
                accepted.add(i)
        else:
            rejected += 1
    if rejected:
        warnings.append(f"未采用 {rejected} 条无法核验的模型建议。")


def fill_workbook(template: Path, pdfs: list[tuple[str, Path]], output: Path, *, propose=None) -> dict:
    """Fill blank XLSX cells and return an audit. Never alter the original.

    Callback input has fields (id, label, row_key) and pages (source_id, name,
    page, text, method). Its suggestions (id, source_id, page, value, quote)
    can propose alternate separators such as a dash, but each value is
    independently checked against the named label, row, and literal page text.
    """
    template, output = Path(template), Path(output)
    if not 1 <= len(pdfs) <= 10:
        raise OfficeError("请提供 1 至 10 份 PDF 和一份 XLSX 模板。")
    if output.exists() or output.resolve() in {template.resolve(), *(Path(p).resolve() for _, p in pdfs)}:
        raise OfficeError("输出必须是不存在的新文件，不能覆盖原始资料。")
    _xlsx_guard(template)
    try:
        with template.open("rb") as source:
            workbook = load_workbook(source, keep_links=False, rich_text=True)
    except Exception as exc:
        raise OfficeError("无法解析工作簿，请另存为普通 XLSX 后重试。") from exc
    warnings = []
    try:
        fields = _fields(workbook, warnings)
        if not fields:
            raise OfficeError("未找到可安全回填的空白字段：请用双列表单或以编号／名称开头的表格。")
        pages = _get_pages(pdfs, warnings)
        if not pages:
            raise OfficeError("没有可核验的 PDF 原文。" + " ".join(warnings[:5]))
        candidates = {f.id: [hit for page in pages.values() for hit in _collect(f, page)] for f in fields}
        _model_candidates(fields, pages, candidates, propose, warnings)
        filled, unfilled = [], []
        for f in fields:
            unique = {}
            for hit in candidates[f.id]:
                unique.setdefault(_normal(hit["value"]), hit)
            if len(unique) != 1:
                unfilled.append({"sheet": f.sheet, "cell": f.cell, "label": f.label,
                                 "reason": "conflicting_sources" if unique else "insufficient_evidence",
                                 "sources": list(unique.values())[:5]})
                continue
            hit = next(iter(unique.values()))
            cell = workbook[f.sheet][f.cell]
            value = hit["value"]
            nv = _text(value)
            if _NUMERIC.search(f.label) and _NUMBER.fullmatch(nv):
                try:
                    dec = Decimal(nv.replace(",", ""))
                    if len(dec.as_tuple().digits) <= 15:
                        value = int(dec) if dec == dec.to_integral_value() else float(dec)
                except (InvalidOperation, OverflowError):
                    pass
            cell.value = value
            if isinstance(value, str):
                cell.data_type = "s"  # Formula-like input stays inert text.
            filled.append(hit)
        if not filled:
            raise OfficeError("未找到可安全回填的字段，模板没有被改动，也没有生成空白成果。" + " ".join(warnings[:5]))
        try:
            output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".xlsx-", suffix=".tmp", delete=False) as tmp:
                name = Path(tmp.name)
            try:
                workbook.save(name)
                os.link(name, output)  # Atomic no-overwrite publication within this directory.
            finally:
                name.unlink(missing_ok=True)
        except OSError as exc:
            raise OfficeError("无法保存回填副本。") from exc
        return {"filled": len(filled), "cells": filled, "unfilled": unfilled, "warnings": warnings}
    finally:
        workbook.close()
