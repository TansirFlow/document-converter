from __future__ import annotations

from pathlib import Path
import uuid

import pypdfium2 as pdfium


class PdfPreviewError(Exception):
    pass


def render_pdf_page(source: Path, page_index: int, destination: Path, target_width: int) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f"{destination.name}.{uuid.uuid4().hex}.tmp.jpg")
    doc = None
    page = None
    bitmap = None
    try:
        doc = pdfium.PdfDocument(str(source))
        if page_index < 0 or page_index >= len(doc):
            raise PdfPreviewError("页码超出范围")
        page = doc[page_index]
        width_pt, _height_pt = page.get_size()
        scale = min(max(float(target_width) / max(float(width_pt), 1.0), 0.18), 2.6)
        bitmap = page.render(scale=scale)
        image = bitmap.to_pil().convert("RGB")
        image.save(temp, "JPEG", quality=84, optimize=True)
        temp.replace(destination)
        return destination
    except PdfPreviewError:
        raise
    except Exception as exc:
        temp.unlink(missing_ok=True)
        raise PdfPreviewError("PDF 页面预览生成失败") from exc
    finally:
        if bitmap is not None:
            try:
                bitmap.close()
            except Exception:
                pass
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
        if doc is not None:
            try:
                doc.close()
            except Exception:
                pass
