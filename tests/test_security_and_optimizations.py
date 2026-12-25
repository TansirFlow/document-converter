from __future__ import annotations

import io
import json

from docx import Document
from PIL import Image
from pypdf import PdfWriter

from app.config import get_settings
from app.database import SessionLocal
from app.models import RecognitionJob
from app.services.docx_export import _resolve_local_image, generate_docx
from conftest import csrf_headers, login, login_admin


def make_png_bytes(width: int = 48, height: int = 48) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "#174f43").save(buffer, format="PNG")
    return buffer.getvalue()


def make_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=595.28, height=841.89)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_health_check_and_security_headers(client):
    response = client.get("/api/health")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    assert payload["status"] == "healthy"
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert response.headers.get("cache-control") == "no-store"


def test_csrf_enforced_on_admin_and_pdf_inspect(client):
    login_admin(client)

    cases = [
        (
            "POST /api/admin/users",
            client.post(
                "/api/admin/users",
                json={
                    "email": "csrf-blocked@example.com",
                    "name": "CSRF Blocked",
                    "password": "Password123",
                    "role": "user",
                    "isActive": True,
                },
            ),
        ),
        (
            "PATCH /api/admin/users/1",
            client.patch("/api/admin/users/1", json={"isActive": True}),
        ),
        (
            "POST /api/admin/users/1/reset-password",
            client.post("/api/admin/users/1/reset-password", json={"newPassword": "NewPassword123"}),
        ),
        (
            "PUT /api/admin/providers/paddle",
            client.put(
                "/api/admin/providers/paddle",
                json={
                    "enabled": True,
                    "baseUrl": "https://paddleocr.aistudio-app.com",
                    "disabledModels": [],
                },
            ),
        ),
        (
            "POST /api/admin/providers/paddle/test",
            client.post("/api/admin/providers/paddle/test", json={}),
        ),
        (
            "PUT /api/admin/settings",
            client.put(
                "/api/admin/settings",
                json={
                    "siteName": "DocFlow",
                    "siteTagline": "Tagline",
                    "allowRegistration": True,
                    "maxUploadMb": 10,
                },
            ),
        ),
        (
            "POST /api/pdf/inspect",
            client.post(
                "/api/pdf/inspect",
                files={"file": ("sample.pdf", make_pdf_bytes(), "application/pdf")},
            ),
        ),
    ]

    for label, response in cases:
        assert response.status_code == 403, f"{label} expected 403 without CSRF, got {response.status_code}: {response.text}"


def test_docx_export_blocks_path_traversal_and_preserves_small_image_size(tmp_path):
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    outside_img = tmp_path / "outside.png"
    outside_img.write_bytes(make_png_bytes(48, 48))

    other_assets = tmp_path / "other_assets"
    other_assets.mkdir()
    (other_assets / "x.png").write_bytes(make_png_bytes(48, 48))

    assert _resolve_local_image("../outside.png", assets_dir, "job1") is None
    assert _resolve_local_image("/etc/passwd", assets_dir, "job1") is None
    assert _resolve_local_image("/api/jobs/other/assets/x.png", assets_dir, "job1") is None
    assert _resolve_local_image("api/jobs/other/assets/x.png", assets_dir, "job1") is None
    assert _resolve_local_image("../other_assets/x.png", assets_dir, "job1") is None
    assert _resolve_local_image("nested/../../outside.png", assets_dir, "job1") is None

    small_img = assets_dir / "small.png"
    small_img.write_bytes(make_png_bytes(48, 48))
    assert _resolve_local_image("/api/jobs/job1/assets/small.png", assets_dir, "job1") == small_img.resolve()

    markdown = (
        "# Small Image Test\n\n"
        "![blocked](../outside.png)\n\n"
        "![small](/api/jobs/job1/assets/small.png)\n"
    )
    output_docx = generate_docx(
        markdown,
        tmp_path / "small-image.docx",
        assets_dir=assets_dir,
        job_id="job1",
        title="Small Image",
    )
    document = Document(output_docx)
    assert len(document.inline_shapes) == 1
    width_inches = document.inline_shapes[0].width.inches
    assert 0.3 <= width_inches < 1.0, f"Expected small image width < 1.0 in, got {width_inches}"


def test_job_retry_and_on_demand_word_export_and_asset_csp(client):
    _, csrf = login_admin(client)
    settings = get_settings()

    # 1. Create a recognition upload job, cancel it, retry it, and verify independent upload storage.
    created = client.post(
        "/api/jobs",
        data={
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "input_mode": "upload",
            "options": "{}",
        },
        files={"file": ("retry-sample.png", make_png_bytes(64, 64), "image/png")},
        headers=csrf_headers(csrf),
    )
    assert created.status_code == 200, created.text
    old_job = created.json()["job"]
    old_id = old_job["id"]

    cancelled = client.post(f"/api/jobs/{old_id}/cancel", headers=csrf_headers(csrf))
    assert cancelled.status_code == 200 and cancelled.json()["job"]["status"] == "cancelled"

    retried = client.post(f"/api/jobs/{old_id}/retry", headers=csrf_headers(csrf))
    assert retried.status_code == 200, retried.text
    new_job = retried.json()["job"]
    new_id = new_job["id"]
    assert new_id != old_id
    assert new_job["status"] == "queued"
    assert new_job["originalFilename"] == "retry-sample.png"

    new_upload_path = settings.upload_dir / new_id / "source.png"
    assert new_upload_path.is_file()

    deleted_old = client.delete(f"/api/jobs/{old_id}", headers=csrf_headers(csrf))
    assert deleted_old.status_code == 200
    assert not (settings.upload_dir / old_id).exists()
    assert new_upload_path.is_file()

    assert client.post(f"/api/jobs/{new_id}/cancel", headers=csrf_headers(csrf)).status_code == 200
    assert client.delete(f"/api/jobs/{new_id}", headers=csrf_headers(csrf)).status_code == 200

    # 2. Create a recognition job, mark it succeeded with assets, verify CSP, on-demand Word export, and retry rejection.
    second = client.post(
        "/api/jobs",
        data={
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "input_mode": "upload",
            "options": "{}",
        },
        files={"file": ("export-target.png", make_png_bytes(64, 64), "image/png")},
        headers=csrf_headers(csrf),
    )
    assert second.status_code == 200, second.text
    job_id = second.json()["job"]["id"]

    try:
        result_dir = settings.result_dir / job_id
        assets_dir = result_dir / "assets"
        assets_dir.mkdir(parents=True, exist_ok=True)
        (assets_dir / "sample.png").write_bytes(make_png_bytes(48, 48))
        (assets_dir / "evil.svg").write_bytes(
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        )
        markdown = f"# Exported Report\n\nParagraph with **bold** text.\n\n![sample](/api/jobs/{job_id}/assets/sample.png)\n"
        (result_dir / "result.md").write_text(markdown, encoding="utf-8")
        normalized = {
            "version": 1,
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "pages": [{"index": 1, "markdown": markdown}],
            "artifacts": [
                {"label": "sample.png", "path": "assets/sample.png", "url": f"/api/jobs/{job_id}/assets/sample.png", "type": "image"}
            ],
            "meta": {"page_count": 1},
        }
        (result_dir / "normalized.json").write_text(json.dumps(normalized, ensure_ascii=False), encoding="utf-8")

        with SessionLocal() as db:
            db_job = db.get(RecognitionJob, job_id)
            assert db_job is not None
            db_job.status = "succeeded"
            db_job.progress = 100
            db_job.progress_message = "已完成"
            db_job.result_summary_json = json.dumps({"page_count": 1})
            db.commit()

        png_res = client.get(f"/api/jobs/{job_id}/assets/sample.png")
        assert png_res.status_code == 200, png_res.text
        assert "sandbox" in png_res.headers.get("content-security-policy", "").lower()

        svg_res = client.get(f"/api/jobs/{job_id}/assets/evil.svg")
        assert svg_res.status_code == 200, svg_res.text
        assert "sandbox" in svg_res.headers.get("content-security-policy", "").lower()
        assert "attachment" in svg_res.headers.get("content-disposition", "").lower()

        exported = client.post(f"/api/jobs/{job_id}/export-word", headers=csrf_headers(csrf))
        assert exported.status_code == 200, exported.text
        exported_job = exported.json()["job"]
        assert (result_dir / "result.docx").is_file()
        assert any(item["format"] == "docx" for item in exported_job["downloads"])

        docx_download = client.get(f"/api/jobs/{job_id}/download", params={"format": "docx"})
        assert docx_download.status_code == 200, docx_download.text
        doc = Document(io.BytesIO(docx_download.content))
        full_text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
        assert "Exported Report" in full_text
        assert len(doc.inline_shapes) == 1

        retry_succeeded = client.post(f"/api/jobs/{job_id}/retry", headers=csrf_headers(csrf))
        assert retry_succeeded.status_code == 400
    finally:
        client.delete(f"/api/jobs/{job_id}", headers=csrf_headers(csrf))


def test_admin_user_role_reset_password_and_audit_enrichment(client):
    admin_user, csrf = login_admin(client)
    email = "role-reset-audit@example.com"
    initial_password = "InitialPass123"
    reset_password = "ResetPassword456"

    created = client.post(
        "/api/admin/users",
        json={
            "email": email,
            "name": "Role Reset User",
            "password": initial_password,
            "role": "user",
            "isActive": True,
        },
        headers=csrf_headers(csrf),
    )
    assert created.status_code == 200, created.text
    target_id = created.json()["user"]["id"]

    promoted = client.patch(
        f"/api/admin/users/{target_id}",
        json={"role": "admin"},
        headers=csrf_headers(csrf),
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["user"]["role"] == "admin"
    assert promoted.json()["user"]["isAdmin"] is True

    self_demote = client.patch(
        f"/api/admin/users/{admin_user['id']}",
        json={"role": "user"},
        headers=csrf_headers(csrf),
    )
    assert self_demote.status_code == 400

    demoted = client.patch(
        f"/api/admin/users/{target_id}",
        json={"role": "user"},
        headers=csrf_headers(csrf),
    )
    assert demoted.status_code == 200, demoted.text
    assert demoted.json()["user"]["role"] == "user"
    assert demoted.json()["user"]["isAdmin"] is False

    reset = client.post(
        f"/api/admin/users/{target_id}/reset-password",
        json={"newPassword": reset_password},
        headers=csrf_headers(csrf),
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["ok"] is True

    old_login = client.post("/api/auth/login", json={"email": email, "password": initial_password})
    assert old_login.status_code == 401

    logged_in_user, _ = login(client, email, reset_password)
    assert logged_in_user["email"] == email

    # Switch back to admin session for admin endpoints and leave clean admin session.
    _, csrf = login_admin(client)

    settings_res = client.get("/api/admin/settings")
    assert settings_res.status_code == 200, settings_res.text
    settings_data = settings_res.json()["settings"]
    assert "serverMaxUploadMb" in settings_data
    assert isinstance(settings_data["serverMaxUploadMb"], int) and settings_data["serverMaxUploadMb"] >= 1

    catalog_res = client.get("/api/catalog")
    assert catalog_res.status_code == 200, catalog_res.text
    catalog_data = catalog_res.json()
    assert "maxUploadMb" in catalog_data
    assert isinstance(catalog_data["maxUploadMb"], int) and catalog_data["maxUploadMb"] >= 1

    audit_res = client.get("/api/admin/audit", params={"page": 1, "page_size": 30})
    assert audit_res.status_code == 200, audit_res.text
    audit_items = audit_res.json()["items"]
    assert len(audit_items) > 0
    for row in audit_items:
        assert "actorEmail" in row
        assert "detail" in row
        assert isinstance(row["detail"], dict)

    reset_entry = next((row for row in audit_items if row["action"] == "admin.user.reset_password" and row["targetId"] == str(target_id)), None)
    assert reset_entry is not None
    assert reset_entry["actorEmail"] == admin_user["email"]
    assert reset_entry["detail"].get("email") == email
