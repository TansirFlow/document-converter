from __future__ import annotations

import io
import json
import zipfile

from PIL import Image
from pypdf import PdfReader, PdfWriter

from conftest import csrf_headers, login_admin


def make_pdf(sizes: list[tuple[float, float]]) -> bytes:
    writer = PdfWriter()
    for width, height in sizes:
        writer.add_blank_page(width=width, height=height)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def submit_pdf_job(client, csrf: str, operation: str, pdf_files: list[tuple[str, bytes]], options: dict):
    multipart = [("files", (name, data, "application/pdf")) for name, data in pdf_files]
    response = client.post(
        "/api/pdf/jobs",
        data={"operation": operation, "options": json.dumps(options, ensure_ascii=False)},
        files=multipart,
        headers=csrf_headers(csrf),
    )
    assert response.status_code == 200, response.text
    return response.json()["job"]


def download_output(client, job_id: str, format_name: str) -> bytes:
    response = client.get(f"/api/jobs/{job_id}/download", params={"format": format_name})
    assert response.status_code == 200, response.text
    return response.content


def test_pdf_inspect_merge_split_crop_rotate_and_organize(client):
    _, csrf = login_admin(client)
    a = make_pdf([(595.28, 841.89), (612.0, 792.0), (500.0, 700.0)])
    b = make_pdf([(300.0, 400.0), (400.0, 500.0)])

    inspected = client.post(
        "/api/pdf/inspect",
        files={"file": ("a.pdf", a, "application/pdf")},
        headers=csrf_headers(csrf),
    )
    assert inspected.status_code == 200, inspected.text
    info = inspected.json()
    assert info["pageCount"] == 3
    assert info["pages"][0]["widthMm"] > 200

    merged_job = submit_pdf_job(client, csrf, "merge", [("a.pdf", a), ("b.pdf", b)], {"outputName": "combined.pdf"})
    assert merged_job["taskType"] == "pdf" and merged_job["provider"] == "local"
    assert merged_job["status"] == "succeeded" and merged_job["pageCount"] == 5
    assert merged_job["downloads"][0]["filename"] == "combined.pdf"
    merged_bytes = download_output(client, merged_job["id"], "file-0")
    assert len(PdfReader(io.BytesIO(merged_bytes)).pages) == 5

    split_job = submit_pdf_job(client, csrf, "split", [("a.pdf", a)], {"mode": "every_n", "pagesPerFile": 2})
    assert split_job["pageCount"] == 3
    assert any(item["format"] == "zip" for item in split_job["downloads"])
    counts = []
    for index in range(2):
        counts.append(len(PdfReader(io.BytesIO(download_output(client, split_job["id"], f"file-{index}"))).pages))
    assert counts == [2, 1]
    zipped = download_output(client, split_job["id"], "zip")
    with zipfile.ZipFile(io.BytesIO(zipped)) as archive:
        assert len(archive.namelist()) == 2

    cropped_job = submit_pdf_job(client, csrf, "crop", [("a.pdf", a)], {"top": 10, "right": 5, "bottom": 10, "left": 5, "pages": "1-2", "outputName": "cropped.pdf"})
    cropped = PdfReader(io.BytesIO(download_output(client, cropped_job["id"], "file-0")))
    assert abs(float(cropped.pages[0].cropbox.width) - (595.28 - 10 * 72 / 25.4)) < 0.2
    assert abs(float(cropped.pages[1].cropbox.width) - (612 - 10 * 72 / 25.4)) < 0.2
    assert abs(float(cropped.pages[2].cropbox.width) - 500.0) < 0.2

    rotated_job = submit_pdf_job(client, csrf, "rotate", [("a.pdf", a)], {"angle": 90, "pages": "2"})
    rotated = PdfReader(io.BytesIO(download_output(client, rotated_job["id"], "file-0")))
    assert [page.rotation for page in rotated.pages] == [0, 90, 0]

    extracted_job = submit_pdf_job(client, csrf, "extract", [("a.pdf", a)], {"pages": "3,1-2", "outputName": "extract.pdf"})
    extracted = PdfReader(io.BytesIO(download_output(client, extracted_job["id"], "file-0")))
    assert len(extracted.pages) == 3
    assert abs(float(extracted.pages[0].cropbox.width) - 500.0) < 0.2
    assert abs(float(extracted.pages[1].cropbox.width) - 595.28) < 0.2
    assert abs(float(extracted.pages[2].cropbox.width) - 612.0) < 0.2

    deleted_job = submit_pdf_job(client, csrf, "delete_pages", [("a.pdf", a)], {"pages": "2,3"})
    remaining = PdfReader(io.BytesIO(download_output(client, deleted_job["id"], "file-0")))
    assert len(remaining.pages) == 1 and abs(float(remaining.pages[0].cropbox.width) - 595.28) < 0.2

    organized_job = submit_pdf_job(
        client,
        csrf,
        "organize",
        [("a.pdf", a)],
        {
            "outputName": "organized.pdf",
            "items": [
                {"page": 3, "rotation": 90},
                {"blank": True, "width": 595.28, "height": 841.89, "rotation": 0},
                {"page": 1, "rotation": 180},
            ],
        },
    )
    organized = PdfReader(io.BytesIO(download_output(client, organized_job["id"], "file-0")))
    assert len(organized.pages) == 3
    assert organized.pages[0].rotation == 90 and abs(float(organized.pages[0].cropbox.width) - 500.0) < 0.2
    assert abs(float(organized.pages[1].cropbox.width) - 595.28) < 0.2
    assert organized.pages[2].rotation == 180

    history = client.get("/api/jobs", params={"provider": "local", "page_size": 50})
    assert history.status_code == 200 and history.json()["total"] >= 7

    deleted = client.delete(f"/api/jobs/{merged_job['id']}", headers=csrf_headers(csrf))
    assert deleted.status_code == 200
    assert client.get(f"/api/jobs/{merged_job['id']}/download", params={"format": "file-0"}).status_code == 404


def test_pdf_tool_validation_errors_are_friendly(client):
    _, csrf = login_admin(client)
    a = make_pdf([(595.28, 841.89), (595.28, 841.89)])
    invalid_range = client.post(
        "/api/pdf/jobs",
        data={"operation": "extract", "options": json.dumps({"pages": "99"})},
        files=[("files", ("a.pdf", a, "application/pdf"))],
        headers=csrf_headers(csrf),
    )
    assert invalid_range.status_code == 400 and "超出范围" in invalid_range.json()["message"]

    bad_pdf = client.post(
        "/api/pdf/jobs",
        data={"operation": "rotate", "options": json.dumps({"angle": 90})},
        files=[("files", ("fake.pdf", b"not a pdf", "application/pdf"))],
        headers=csrf_headers(csrf),
    )
    assert bad_pdf.status_code == 400

    merge_one = client.post(
        "/api/pdf/jobs",
        data={"operation": "merge", "options": "{}"},
        files=[("files", ("a.pdf", a, "application/pdf"))],
        headers=csrf_headers(csrf),
    )
    assert merge_one.status_code == 400
