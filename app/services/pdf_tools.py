from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from pypdf import PageObject, PdfReader, PdfWriter

MM_TO_POINTS = 72.0 / 25.4
MAX_OUTPUT_FILES = 2000
MAX_SELECTED_PAGES = 5000
UNSAFE_FILENAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


class PdfToolError(Exception):
    pass


def _safe_pdf_name(value: str | None, fallback: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raw = fallback
    raw = Path(raw.replace("\\", "/")).name
    raw = UNSAFE_FILENAME_RE.sub("_", raw).strip(" .")
    if not raw:
        raw = fallback
    if not raw.lower().endswith(".pdf"):
        raw += ".pdf"
    stem = raw[:-4][:150].rstrip(" .") or fallback[:-4]
    return stem + ".pdf"


def _reader(path: str | Path) -> PdfReader:
    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise PdfToolError("无法读取 PDF 文件，文件可能已损坏") from exc
    if reader.is_encrypted:
        try:
            result = reader.decrypt("")
            if not result:
                raise PdfToolError("暂不支持有密码保护的 PDF，请先解除密码后再上传")
        except PdfToolError:
            raise
        except Exception as exc:
            raise PdfToolError("暂不支持有密码保护的 PDF，请先解除密码后再上传") from exc
    return reader


def _page_count(reader: PdfReader) -> int:
    try:
        count = len(reader.pages)
    except Exception as exc:
        raise PdfToolError("无法读取 PDF 页面，文件可能已损坏") from exc
    if count <= 0:
        raise PdfToolError("PDF 文件中没有可用页面")
    return count


def inspect_pdf(path: str | Path) -> dict[str, Any]:
    reader = _reader(path)
    count = _page_count(reader)
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(reader.pages):
        try:
            box = page.cropbox
            width_pt = abs(float(box.width))
            height_pt = abs(float(box.height))
            rotation = int(page.rotation or 0) % 360
        except Exception:
            width_pt, height_pt, rotation = 595.28, 841.89, 0
        display_width = height_pt if rotation in (90, 270) else width_pt
        display_height = width_pt if rotation in (90, 270) else height_pt
        pages.append({
            "index": index + 1,
            "widthPt": round(display_width, 2),
            "heightPt": round(display_height, 2),
            "widthMm": round(display_width / MM_TO_POINTS, 1),
            "heightMm": round(display_height / MM_TO_POINTS, 1),
            "rotation": rotation,
        })
    return {"pageCount": count, "pages": pages}


def parse_page_selection(
    expression: str | None,
    total: int,
    *,
    default_all: bool = False,
    max_selected: int = MAX_SELECTED_PAGES,
) -> list[int]:
    """Return zero-based page indices in the order written by the user."""
    if total <= 0:
        raise PdfToolError("PDF 文件中没有可用页面")
    text = (expression or "").strip().lower()
    if not text:
        if default_all:
            if total > max_selected:
                raise PdfToolError(f"单次选择的页数不能超过 {max_selected} 页")
            return list(range(total))
        raise PdfToolError("请填写要操作的页码，例如 1-3,5,8-10")
    if text in {"all", "全部", "*"}:
        if total > max_selected:
            raise PdfToolError(f"单次选择的页数不能超过 {max_selected} 页")
        return list(range(total))
    result: list[int] = []
    tokens = [part.strip() for part in re.split(r"[,，\s]+", text) if part.strip()]
    if not tokens:
        raise PdfToolError("页码格式无效")
    for token in tokens:
        if token in {"odd", "奇数", "单页"}:
            if len(result) + ((total + 1) // 2) > max_selected:
                raise PdfToolError(f"单次选择的页数不能超过 {max_selected} 页")
            result.extend(range(0, total, 2))
        elif token in {"even", "偶数", "双页"}:
            if len(result) + (total // 2) > max_selected:
                raise PdfToolError(f"单次选择的页数不能超过 {max_selected} 页")
            result.extend(range(1, total, 2))
        else:
            match = re.fullmatch(r"(\d+)\s*[-~—]\s*(\d+)", token)
            if match:
                start, end = int(match.group(1)), int(match.group(2))
                if start < 1 or end < 1 or start > total or end > total:
                    raise PdfToolError(f"页码超出范围，当前文档共 {total} 页")
                if len(result) + abs(end - start) + 1 > max_selected:
                    raise PdfToolError(f"单次选择的页数不能超过 {max_selected} 页")
                step = 1 if start <= end else -1
                result.extend(i - 1 for i in range(start, end + step, step))
            elif token.isdigit():
                page = int(token)
                if page < 1 or page > total:
                    raise PdfToolError(f"页码 {page} 超出范围，当前文档共 {total} 页")
                result.append(page - 1)
            else:
                raise PdfToolError(f"无法识别页码片段：{token}")
        if len(result) > max_selected:
            raise PdfToolError(f"单次选择的页数不能超过 {max_selected} 页")
    return result


def _writer() -> PdfWriter:
    return PdfWriter()


def _finish(writer: PdfWriter, output_path: Path, title: str) -> dict[str, Any]:
    try:
        writer.add_metadata({"/Title": title, "/Creator": "DocFlow PDF Tools", "/Producer": "DocFlow / pypdf"})
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("wb") as handle:
            writer.write(handle)
        writer.close()
    except Exception as exc:
        raise PdfToolError("生成 PDF 文件失败") from exc
    return {
        "name": output_path.name,
        "path": output_path,
        "size": output_path.stat().st_size,
        "pageCount": len(PdfReader(str(output_path)).pages),
    }


def _write_subset(reader: PdfReader, indices: list[int], output_path: Path, title: str) -> dict[str, Any]:
    if not indices:
        raise PdfToolError("结果中至少需要保留一页")
    writer = _writer()
    for index in indices:
        writer.add_page(reader.pages[index])
    return _finish(writer, output_path, title)


def merge_pdfs(input_paths: list[str | Path], output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    if len(input_paths) < 2:
        raise PdfToolError("合并 PDF 至少需要两个文件")
    writer = _writer()
    total_pages = 0
    source_summary: list[dict[str, Any]] = []
    for path in input_paths:
        reader = _reader(path)
        pages = _page_count(reader)
        total_pages += pages
        source_summary.append({"name": Path(path).name, "pageCount": pages})
        try:
            writer.append(reader, import_outline=True)
        except Exception as exc:
            raise PdfToolError(f"无法合并文件 {Path(path).name}") from exc
    name = _safe_pdf_name(str(options.get("outputName") or ""), "merged.pdf")
    output = _finish(writer, output_dir / name, "Merged PDF")
    return {"outputs": [output], "pageCount": total_pages, "summary": {"sourceFiles": source_summary, "totalPages": total_pages}}


def split_pdf(path: str | Path, output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    reader = _reader(path)
    total = _page_count(reader)
    mode = str(options.get("mode") or "every_n")
    groups: list[tuple[str, list[int]]] = []
    if mode == "each":
        if total > MAX_OUTPUT_FILES:
            raise PdfToolError("文档页数过多，无法逐页拆分")
        groups = [(f"page-{index + 1:03d}.pdf", [index]) for index in range(total)]
    elif mode == "every_n":
        raw_size = options.get("pagesPerFile")
        if isinstance(raw_size, bool):
            raise PdfToolError("每份页数必须是正整数")
        try:
            size = int(5 if raw_size is None or raw_size == "" else raw_size)
        except (TypeError, ValueError, OverflowError) as exc:
            raise PdfToolError("每份页数必须是正整数") from exc
        if size < 1:
            raise PdfToolError("每份页数必须是正整数")
        if math.ceil(total / size) > MAX_OUTPUT_FILES:
            raise PdfToolError("拆分后的文件数量过多")
        for part, start in enumerate(range(0, total, size), start=1):
            indices = list(range(start, min(total, start + size)))
            groups.append((f"part-{part:03d}_pages-{indices[0] + 1}-{indices[-1] + 1}.pdf", indices))
    elif mode == "ranges":
        lines = [line.strip() for line in re.split(r"[\n;；]+", str(options.get("ranges") or "")) if line.strip()]
        if not lines:
            raise PdfToolError("请按行填写每个输出文件包含的页码，例如第一行 1-3，第二行 4-8")
        if len(lines) > MAX_OUTPUT_FILES:
            raise PdfToolError("拆分后的文件数量过多")
        seen: set[tuple[int, ...]] = set()
        total_output_pages = 0
        for index, line in enumerate(lines, start=1):
            selection = tuple(parse_page_selection(line, total))
            if not selection or selection in seen:
                raise PdfToolError(f"第 {index} 段页码为空或与前面的分段重复")
            total_output_pages += len(selection)
            if total_output_pages > MAX_SELECTED_PAGES:
                raise PdfToolError("拆分输出的总页数过多")
            seen.add(selection)
            first, last = selection[0] + 1, selection[-1] + 1
            label = f"pages-{first}-{last}" if len(selection) > 1 else f"page-{first}"
            groups.append((f"part-{index:03d}_{label}.pdf", list(selection)))
    else:
        raise PdfToolError("不支持的拆分方式")
    outputs = [_write_subset(reader, indices, output_dir / name, f"Split PDF - {name}") for name, indices in groups]
    return {"outputs": outputs, "pageCount": total, "summary": {"mode": mode, "outputCount": len(outputs), "sourcePages": total}}


def extract_pages(path: str | Path, output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    reader = _reader(path)
    total = _page_count(reader)
    indices = parse_page_selection(str(options.get("pages") or ""), total)
    name = _safe_pdf_name(str(options.get("outputName") or ""), "extracted-pages.pdf")
    output = _write_subset(reader, indices, output_dir / name, "Extracted Pages")
    return {"outputs": [output], "pageCount": len(indices), "summary": {"selectedPages": [i + 1 for i in indices], "sourcePages": total}}


def delete_pages(path: str | Path, output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    reader = _reader(path)
    total = _page_count(reader)
    removed = set(parse_page_selection(str(options.get("pages") or ""), total))
    keep = [index for index in range(total) if index not in removed]
    if not keep:
        raise PdfToolError("不能删除文档的全部页面")
    name = _safe_pdf_name(str(options.get("outputName") or ""), "pages-removed.pdf")
    output = _write_subset(reader, keep, output_dir / name, "Removed Pages")
    return {"outputs": [output], "pageCount": len(keep), "summary": {"removedPages": sorted(i + 1 for i in removed), "remainingPages": len(keep), "sourcePages": total}}


def rotate_pdf(path: str | Path, output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    reader = _reader(path)
    total = _page_count(reader)
    raw_angle = options.get("angle")
    if isinstance(raw_angle, bool):
        raise PdfToolError("旋转角度无效")
    try:
        angle = int(0 if raw_angle is None or raw_angle == "" else raw_angle) % 360
    except (TypeError, ValueError, OverflowError) as exc:
        raise PdfToolError("旋转角度无效") from exc
    if angle not in (90, 180, 270):
        raise PdfToolError("旋转角度仅支持 90、180 或 270 度")
    targets = set(parse_page_selection(str(options.get("pages") or ""), total, default_all=True))
    writer = _writer()
    for index, page in enumerate(reader.pages):
        if index in targets:
            page.rotate(angle)
        writer.add_page(page)
    name = _safe_pdf_name(str(options.get("outputName") or ""), "rotated.pdf")
    output = _finish(writer, output_dir / name, "Rotated PDF")
    return {"outputs": [output], "pageCount": total, "summary": {"angle": angle, "rotatedPages": sorted(i + 1 for i in targets), "sourcePages": total}}


def crop_pdf(path: str | Path, output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    from pypdf.generic import RectangleObject

    reader = _reader(path)
    total = _page_count(reader)
    values: dict[str, float] = {}
    for key in ("top", "right", "bottom", "left"):
        raw = options.get(key)
        if isinstance(raw, bool):
            raise PdfToolError("裁切边距必须是数字")
        try:
            val = float(0 if raw is None or raw == "" else raw)
        except (TypeError, ValueError) as exc:
            raise PdfToolError("裁切边距必须是数字") from exc
        if not math.isfinite(val):
            raise PdfToolError("裁切边距必须是有效数字")
        if val < 0 or val > 200:
            raise PdfToolError("单边裁切边距需在 0–200 mm 之间")
        values[key] = val
    if all(v == 0 for v in values.values()):
        raise PdfToolError("请至少填写一个大于 0 的裁切边距")
    targets = set(parse_page_selection(str(options.get("pages") or ""), total, default_all=True))
    writer = _writer()
    for index, page in enumerate(reader.pages):
        if index in targets:
            box = page.cropbox
            x1, y1 = min(float(box.left), float(box.right)), min(float(box.bottom), float(box.top))
            x2, y2 = max(float(box.left), float(box.right)), max(float(box.bottom), float(box.top))
            t = values["top"] * MM_TO_POINTS
            r = values["right"] * MM_TO_POINTS
            b = values["bottom"] * MM_TO_POINTS
            l = values["left"] * MM_TO_POINTS
            rot = int(page.rotation or 0) % 360
            if rot == 90:
                new_left, new_bottom, new_right, new_top = x1 + t, y1 + l, x2 - b, y2 - r
            elif rot == 180:
                new_left, new_bottom, new_right, new_top = x1 + r, y1 + t, x2 - l, y2 - b
            elif rot == 270:
                new_left, new_bottom, new_right, new_top = x1 + b, y1 + r, x2 - t, y2 - l
            else:
                new_left, new_bottom, new_right, new_top = x1 + l, y1 + b, x2 - r, y2 - t
            if new_right - new_left < 20 or new_top - new_bottom < 20:
                raise PdfToolError(f"第 {index + 1} 页裁切边距过大，裁切后页面尺寸过小")
            page.cropbox = RectangleObject((new_left, new_bottom, new_right, new_top))
        writer.add_page(page)
    name = _safe_pdf_name(str(options.get("outputName") or ""), "cropped.pdf")
    output = _finish(writer, output_dir / name, "Cropped PDF")
    return {"outputs": [output], "pageCount": total, "summary": {"marginsMm": values, "croppedPages": sorted(i + 1 for i in targets), "sourcePages": total}}


def organize_pdf(path: str | Path, output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    reader = _reader(path)
    total = _page_count(reader)
    raw_items = options.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise PdfToolError("页面整理列表不能为空")
    if len(raw_items) > MAX_OUTPUT_FILES:
        raise PdfToolError("输出页数过多")
    writer = _writer()
    output_items: list[dict[str, Any]] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            raise PdfToolError("页面整理参数无效")
        raw_rotation = raw.get("rotation")
        if isinstance(raw_rotation, bool):
            raise PdfToolError("页面旋转角度无效")
        try:
            rotation = int(0 if raw_rotation is None or raw_rotation == "" else raw_rotation) % 360
        except (TypeError, ValueError, OverflowError) as exc:
            raise PdfToolError("页面旋转角度无效") from exc
        if rotation not in (0, 90, 180, 270):
            raise PdfToolError("页面旋转角度仅支持 90 的倍数")
        if raw.get("blank"):
            raw_width = raw.get("width")
            raw_height = raw.get("height")
            if isinstance(raw_width, bool) or isinstance(raw_height, bool):
                raise PdfToolError("空白页尺寸无效")
            try:
                width_val = float(595.28 if raw_width in (None, "", 0) else raw_width)
                height_val = float(841.89 if raw_height in (None, "", 0) else raw_height)
            except (TypeError, ValueError) as exc:
                raise PdfToolError("空白页尺寸无效") from exc
            if not (math.isfinite(width_val) and math.isfinite(height_val)):
                raise PdfToolError("空白页尺寸无效")
            width = max(36.0, min(5000.0, width_val))
            height = max(36.0, min(5000.0, height_val))
            blank = PageObject.create_blank_page(width=width, height=height)
            if rotation:
                blank.rotate(rotation)
            writer.add_page(blank)
            output_items.append({"type": "blank", "rotation": rotation})
            continue
        raw_page = raw.get("page")
        if isinstance(raw_page, bool):
            raise PdfToolError("页面编号无效")
        try:
            page_number = int(raw_page)
        except (TypeError, ValueError, OverflowError) as exc:
            raise PdfToolError("页面编号无效") from exc
        if page_number < 1 or page_number > total:
            raise PdfToolError(f"原始页码 {page_number} 超出范围，共 {total} 页")
        writer.add_page(reader.pages[page_number - 1])
        if rotation:
            writer.pages[-1].rotate(rotation)
        output_items.append({"type": "source", "page": page_number, "rotation": rotation})
    name = _safe_pdf_name(str(options.get("outputName") or ""), "organized.pdf")
    output = _finish(writer, output_dir / name, "Organized PDF")
    return {"outputs": [output], "pageCount": len(raw_items), "summary": {"sourcePages": total, "outputItems": output_items}}


OPERATIONS = {
    "merge": merge_pdfs,
    "split": split_pdf,
    "crop": crop_pdf,
    "rotate": rotate_pdf,
    "extract": extract_pages,
    "delete_pages": delete_pages,
    "organize": organize_pdf,
}


def execute_pdf_operation(operation: str, input_paths: list[str | Path], output_dir: Path, options: dict[str, Any]) -> dict[str, Any]:
    func = OPERATIONS.get(operation)
    if not func:
        raise PdfToolError("不支持的 PDF 操作")
    output_dir.mkdir(parents=True, exist_ok=True)
    return func(input_paths if operation == "merge" else input_paths[0], output_dir, options)
