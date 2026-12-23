from __future__ import annotations

from pathlib import Path
import logging
import threading
import uuid

import pypdfium2 as pdfium

logger = logging.getLogger("docflow.pdf.preview")

# PDFium keeps process-global state and is not thread-safe. Concurrent renders
# can fail with PDFium errors or even an access violation, so serialize every
# PDFium call in this worker process.
_PDFIUM_LOCK = threading.Lock()


class PdfPreviewError(Exception):
    pass


def render_pdf_page(source: Path, page_index: int, destination: Path, target_width: int) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(f"{destination.name}.{uuid.uuid4().hex}.tmp.jpg")
    try:
        with _PDFIUM_LOCK:
            if destination.is_file() and destination.stat().st_size > 0:
                return destination
            doc = None
            page = None
            bitmap = None
            try:
                doc = pdfium.PdfDocument(str(source))
                if page_index < 0 or page_index >= len(doc):
                    raise PdfPreviewError("\u9875\u7801\u8d85\u51fa\u8303\u56f4")
                page = doc[page_index]
                width_pt, _height_pt = page.get_size()
                scale = min(max(float(target_width) / max(float(width_pt), 1.0), 0.18), 2.6)
                bitmap = page.render(scale=scale)
                image = bitmap.to_pil().convert("RGB")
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
            image.save(temp, "JPEG", quality=84, optimize=True)
            temp.replace(destination)
            return destination
    except PdfPreviewError:
        temp.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temp.unlink(missing_ok=True)
        logger.warning("PDF preview render failed for %s page %s: %s", source, page_index, exc)
        raise PdfPreviewError(f"\u7b2c {page_index + 1} \u9875\u9884\u89c8\u751f\u6210\u5931\u8d25\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5") from exc
