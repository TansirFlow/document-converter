from __future__ import annotations

import asyncio
import io
import json
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from docx import Document
from PIL import Image, ImageDraw
from pypdf import PdfWriter

from app.catalog import PROVIDER_CATALOG
from app.models import RecognitionJob, utcnow
from app.serializers import job_public
from app.services.docx_export import generate_docx
from app.services.pdf_preview import render_pdf_page
from app.services.result_parser import _finalize_mineru_zip, _finalize_paddle
from conftest import csrf_headers, login_admin


def make_pdf(page_count: int) -> bytes:
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=595.28, height=841.89)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def make_image_pdf(page_count: int) -> bytes:
    pages = []
    for index in range(page_count):
        image = Image.new("RGB", (420, 594), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((22, 22, 398, 572), outline="#174f43", width=3)
        draw.line((40, 80 + index * 5, 380, 80 + index * 5), fill="#d65f43", width=4)
        draw.text((48, 112), f"DocFlow preview page {index + 1}", fill="#17241f")
        pages.append(image)
    buffer = io.BytesIO()
    pages[0].save(buffer, format="PDF", save_all=True, append_images=pages[1:], resolution=72)
    return buffer.getvalue()


class FakeStreamResponse:
    def __init__(self, data: bytes):
        self.data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        return None

    async def aiter_bytes(self, chunk_size: int = 65536):
        for offset in range(0, len(self.data), chunk_size):
            yield self.data[offset:offset + chunk_size]


class FakeClient:
    def __init__(self, data: bytes):
        self.data = data

    def stream(self, method: str, url: str):
        return FakeStreamResponse(self.data)


def make_job(provider: str, feature: str, model: str, *, options: dict | None = None) -> RecognitionJob:
    now = utcnow()
    return RecognitionJob(
        id="testjob" + provider,
        user_id=1,
        task_type="recognition",
        provider=provider,
        feature=feature,
        model=model,
        input_mode="upload",
        original_filename="demo.pdf",
        options_json=json.dumps(options or {}),
        status="succeeded",
        progress=100,
        progress_message="done",
        result_summary_json="{}",
        created_at=now,
        submitted_at=now,
        completed_at=now,
        updated_at=now,
    )


def test_preview_endpoint_and_pdfium_concurrent_rendering(client):
    _, csrf = login_admin(client)
    inspected = client.post(
        "/api/pdf/inspect",
        files={"file": ("preview.pdf", make_pdf(3), "application/pdf")},
        headers=csrf_headers(csrf),
    )
    assert inspected.status_code == 200, inspected.text
    info = inspected.json()
    page = client.get(f"/api/pdf/previews/{info['previewId']}/pages/1", params={"size": "thumb"})
    assert page.status_code == 200, page.text
    assert page.headers["content-type"].startswith("image/jpeg")
    assert len(page.content) > 500

    with tempfile.TemporaryDirectory(prefix="docflow-preview-concurrency-") as temp:
        root = Path(temp)
        source = root / "image-pages.pdf"
        source.write_bytes(make_image_pdf(12))

        def render(index: int) -> int:
            target = root / f"page-{index:02d}.jpg"
            render_pdf_page(source, index, target, 360)
            return target.stat().st_size

        with ThreadPoolExecutor(max_workers=8) as pool:
            sizes = list(pool.map(render, range(12)))
        assert all(size > 300 for size in sizes), sizes


def test_preview_same_page_concurrent_cache_write_is_serialized(tmp_path):
    source = tmp_path / "same-page.pdf"
    source.write_bytes(make_image_pdf(2))
    destination = tmp_path / "shared-thumb.jpg"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: render_pdf_page(source, 0, destination, 360), range(8)))

    assert all(path == destination for path in results)
    assert destination.is_file() and destination.stat().st_size > 300
    assert not list(tmp_path.glob("*.tmp.jpg"))


def test_docx_exporter_preserves_structure_and_images(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    image = Image.new("RGB", (640, 220), "#f4f0e8")
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 16, 624, 204), outline="#174f43", width=4)
    draw.text((34, 80), "DocFlow Word export", fill="#17241f")
    image.save(assets / "chart.png")

    markdown = """# Report Title

This paragraph has **bold text**, *italic text*, `inline code`, and [a link](https://example.com).

![chart](/api/jobs/demo/assets/chart.png)

| Name | Value |
| --- | --- |
| Alpha | 1 |
| Beta | 2 |

- first item
- second item

> A quoted note.

```python
print("hello")
```
"""
    destination = generate_docx(
        markdown,
        tmp_path / "report.docx",
        assets_dir=assets,
        job_id="demo",
        title="Report",
    )
    document = Document(destination)
    assert len(document.tables) == 1
    assert [[cell.text for cell in row.cells] for row in document.tables[0].rows] == [["Name", "Value"], ["Alpha", "1"], ["Beta", "2"]]
    assert len(document.inline_shapes) == 1
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "Report Title" in text and "bold text" in text and "print" in text


def test_mineru_native_docx_is_exposed_as_word_download(tmp_path):
    docx_path = tmp_path / "full.docx"
    generate_docx("# MinerU Word\n\nNative export.", docx_path)
    zip_bytes = io.BytesIO()
    with zipfile.ZipFile(zip_bytes, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("full.md", "# MinerU Word\n\nNative export.")
        archive.write(docx_path, arcname="full.docx")
    job = make_job("mineru", "precise", "vlm", options={"extraFormats": ["docx"]})
    result_dir = tmp_path / "mineru-result"
    normalized = asyncio.run(_finalize_mineru_zip(job, "https://example.test/result.zip", result_dir, FakeClient(zip_bytes.getvalue())))
    assert (result_dir / "result.docx").is_file()
    assert normalized["meta"]["has_word"] is True
    assert normalized["meta"]["word_source"] == "mineru"
    job.result_summary_json = json.dumps({"has_word": True, "word_source": "mineru", "word_bytes": (result_dir / "result.docx").stat().st_size})
    downloads = job_public(job)["downloads"]
    assert downloads[0]["format"] == "docx"


def test_paddle_export_word_is_generated_locally(tmp_path):
    payload = {
        "result": {
            "layoutParsingResults": [
                {
                    "markdown": {"text": "# Paddle report\n\nRecognized paragraph with **bold** text.", "images": {}},
                    "outputImages": {},
                }
            ]
        }
    }
    job = make_job("paddle", "document_parsing", "PP-StructureV3", options={"exportWord": True})
    result_dir = tmp_path / "paddle-result"
    normalized = asyncio.run(_finalize_paddle(job, "https://example.test/result.json", result_dir, FakeClient(json.dumps(payload).encode("utf-8"))))
    docx_path = result_dir / "result.docx"
    assert docx_path.is_file()
    document = Document(docx_path)
    assert "Paddle report" in "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert normalized["meta"]["has_word"] is True
    assert normalized["meta"]["word_source"] == "paddle"
    job.result_summary_json = json.dumps({"has_word": True, "word_source": "paddle", "word_bytes": docx_path.stat().st_size})
    downloads = job_public(job)["downloads"]
    assert downloads[0]["format"] == "docx"


def test_paddle_catalog_exposes_local_word_export_for_document_models():
    feature = next(item for item in PROVIDER_CATALOG["paddle"]["features"] if item["id"] == "document_parsing")
    for model in feature["models"]:
        assert any(option["key"] == "exportWord" for option in model["options"])
