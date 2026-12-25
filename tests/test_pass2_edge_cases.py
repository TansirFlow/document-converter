from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import os
import shutil
import socket
import stat
import uuid
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter

from app.config import get_settings
from app.database import SessionLocal, init_database
from app.main import app
from app.models import AuditLog, AuthSession, ProviderConfig, RecognitionJob, User, utcnow
from app.security import encrypt_secret, hash_password, hash_token, validate_outbound_url
from app.services import result_parser
from app.services.docx_export import generate_docx
from app.services.job_runner import JobRunner
from app.services.pdf_tools import (
    MM_TO_POINTS,
    PdfToolError,
    crop_pdf,
    organize_pdf,
    parse_page_selection,
)
from app.services.result_parser import (
    ResultProcessingError,
    _finalize_mineru_zip,
    _finalize_paddle,
    _safe_extract_zip,
    _strip_markdown,
)
from conftest import csrf_headers, login, login_admin


def _make_png_bytes(width: int = 48, height: int = 48, color: str = "#174f43") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_pdf_bytes(width: float = 595.28, height: float = 841.89) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=width, height=height)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _fake_public_getaddrinfo(host: str, port, *args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]


def test_ssrf_url_validation_and_provider_secret_exfiltration_blocked(client):
    rejected_urls = [
        "http://127.0.0.1:8000",
        "http://localhost/x",
        "http://169.254.169.254/latest",
        "http://10.0.0.1/a",
        "http://user:pass@example.com/a.pdf",
        "ftp://example.com/a.pdf",
    ]
    with patch("app.security.socket.getaddrinfo", side_effect=_fake_public_getaddrinfo):
        for bad_url in rejected_urls:
            with pytest.raises(ValueError):
                validate_outbound_url(bad_url)

        assert validate_outbound_url("https://example.com/a.pdf") == "https://example.com/a.pdf"

    _, csrf = login_admin(client)

    # POST /api/jobs with internal/loopback source_url must be rejected with 400.
    ssrf_job = client.post(
        "/api/jobs",
        data={
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "input_mode": "url",
            "source_url": "http://127.0.0.1:8000/secret.pdf",
            "options": "{}",
        },
        headers=csrf_headers(csrf),
    )
    assert ssrf_job.status_code == 400, ssrf_job.text

    # Snapshot existing paddle ProviderConfig so this test is fully order-independent.
    saved_secret = "super-secret-paddle-key-4242"
    with SessionLocal() as db:
        cfg = db.get(ProviderConfig, "paddle")
        assert cfg is not None
        original_state = (cfg.enabled, cfg.base_url, cfg.api_key_encrypted, cfg.settings_json)
        cfg.enabled = True
        cfg.base_url = "https://paddleocr.aistudio-app.com"
        cfg.api_key_encrypted = encrypt_secret(saved_secret)
        db.commit()

    outbound_called = False

    async def _fail_if_called(self, *args, **kwargs):
        nonlocal outbound_called
        outbound_called = True
        raise AssertionError("Outbound HTTP request must not be sent when testing an unsaved baseUrl without apiKey")

    try:
        with (
            patch("app.security.socket.getaddrinfo", side_effect=_fake_public_getaddrinfo),
            patch.object(httpx.AsyncClient, "get", new=_fail_if_called),
        ):
            exfil = client.post(
                "/api/admin/providers/paddle/test",
                json={"baseUrl": "https://attacker.example.com"},
                headers=csrf_headers(csrf),
            )
        assert exfil.status_code == 400, exfil.text
        assert "不会向未保存地址发送已有密钥" in exfil.json().get("message", "")
        assert saved_secret not in exfil.text
        assert not outbound_called
    finally:
        with SessionLocal() as db:
            cfg = db.get(ProviderConfig, "paddle")
            if cfg is not None:
                cfg.enabled, cfg.base_url, cfg.api_key_encrypted, cfg.settings_json = original_state
                db.commit()


def test_rotated_pdf_crop_and_dos_guards(tmp_path):
    src_pdf = tmp_path / "rotated-3pages.pdf"
    writer = PdfWriter()
    for angle in (90, 180, 270):
        page = writer.add_blank_page(width=200.0, height=300.0)
        page.rotate(angle)
    with src_pdf.open("wb") as handle:
        writer.write(handle)

    out_dir = tmp_path / "cropped"
    result = crop_pdf(src_pdf, out_dir, {"top": 10, "left": 5})
    assert result["pageCount"] == 3
    cropped_path = Path(result["outputs"][0]["path"])
    reader = PdfReader(str(cropped_path))
    assert len(reader.pages) == 3

    t = 10.0 * MM_TO_POINTS
    l = 5.0 * MM_TO_POINTS
    expected_boxes = [
        # rot=90:  (x1 + t, y1 + l, x2 - b, y2 - r)
        (90, (t, l, 200.0, 300.0)),
        # rot=180: (x1 + r, y1 + t, x2 - l, y2 - b)
        (180, (0.0, t, 200.0 - l, 300.0)),
        # rot=270: (x1 + b, y1 + r, x2 - t, y2 - l)
        (270, (0.0, 0.0, 200.0 - t, 300.0 - l)),
    ]
    for idx, (expected_rot, (exp_left, exp_bottom, exp_right, exp_top)) in enumerate(expected_boxes):
        page = reader.pages[idx]
        assert int(page.rotation or 0) % 360 == expected_rot
        box = page.cropbox
        assert float(box.left) == pytest.approx(exp_left, abs=1e-3)
        assert float(box.bottom) == pytest.approx(exp_bottom, abs=1e-3)
        assert float(box.right) == pytest.approx(exp_right, abs=1e-3)
        assert float(box.top) == pytest.approx(exp_top, abs=1e-3)

    # Non-finite and boolean crop margins must be rejected with PdfToolError.
    for bad_options in (
        {"top": float("nan")},
        {"left": float("inf")},
        {"bottom": float("-inf")},
        {"top": True},
        {"top": 10, "right": False},
    ):
        with pytest.raises(PdfToolError):
            crop_pdf(src_pdf, tmp_path / "bad-crop", bad_options)

    # Page selection cap guard (DoS protection).
    with pytest.raises(PdfToolError):
        parse_page_selection("1-3," * 2000, 3)

    # organize_pdf must reject boolean page indices (bool is a subclass of int in Python).
    with pytest.raises(PdfToolError):
        organize_pdf(src_pdf, tmp_path / "bad-org", {"items": [{"page": True, "rotation": 0}]})


def test_docx_export_xml_control_chars_webp_and_html_colspan_rowspan(tmp_path):
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    webp_path = assets_dir / "pic.webp"
    Image.new("RGB", (120, 80), "#246faa").save(webp_path, format="WEBP")

    markdown = "\n\n".join([
        "Control\x00chars\x0bhere\x0cand\x1fentity &#12; cleaned",
        '<div style="text-align:center"><img src="/api/jobs/j1/assets/pic.webp" /></div>',
        (
            '<html><body><table>'
            '<tr><th rowspan="2">Metric</th><th colspan="2">Q1</th></tr>'
            '<tr><td>A</td><td>B</td></tr>'
            '<tr><td>Score</td><td>10</td><td>20</td></tr>'
            '</table></body></html>'
        ),
        "$$E=mc^2$$ trailing text",
        "<!-- comment\nAfter comment",
    ])

    output_docx = generate_docx(
        markdown,
        tmp_path / "edge-cases.docx",
        assets_dir=assets_dir,
        job_id="j1",
        title="Title\x00With\x0bControl",
    )
    assert output_docx.is_file()

    doc = Document(output_docx)
    assert len(doc.inline_shapes) == 1
    assert len(doc.tables) == 1

    table = doc.tables[0]
    assert len(table.rows) == 3
    assert len(table.columns) == 3
    # Verify rowspan=2 merge on Metric (0,0)-(1,0) and colspan=2 merge on Q1 (0,1)-(0,2).
    assert table.cell(0, 0)._tc is table.cell(1, 0)._tc
    assert table.cell(0, 1)._tc is table.cell(0, 2)._tc
    assert table.cell(0, 0).text == "Metric"
    assert table.cell(0, 1).text == "Q1"
    assert table.cell(1, 1).text == "A"
    assert table.cell(1, 2).text == "B"
    assert table.cell(2, 0).text == "Score"
    assert table.cell(2, 1).text == "10"
    assert table.cell(2, 2).text == "20"

    all_para_text = "\n".join(p.text for p in doc.paragraphs)
    assert "E=mc^2" in all_para_text
    assert "trailing text" in all_para_text
    assert "After comment" in all_para_text
    for illegal in ("\x00", "\x0b", "\x0c", "\x1f"):
        assert illegal not in all_para_text


def test_result_parser_subdir_images_page_count_strip_markdown_and_zip_bomb(tmp_path):
    # 1. MinerU ZIP with nested full.md, relative images (Markdown + single-quoted HTML), and content_list page_idx 0..4.
    mineru_zip_buf = io.BytesIO()
    with zipfile.ZipFile(mineru_zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "nested/full.md",
            'Intro\n\n![fig](images/fig1.png "caption")\n\n<img src=\'images/fig1.png\'>\n',
        )
        archive.writestr("nested/images/fig1.png", _make_png_bytes(40, 40))
        archive.writestr(
            "nested/demo_content_list.json",
            json.dumps([{"page_idx": idx, "text": f"Page {idx}"} for idx in range(5)]),
        )
    mineru_zip_bytes = mineru_zip_buf.getvalue()

    mineru_job = RecognitionJob(
        id="job-mineru-nested",
        user_id=1,
        provider="mineru",
        feature="precise",
        model="vlm",
        page_count=1,
    )
    mineru_result_dir = tmp_path / "mineru-result"
    mineru_result_dir.mkdir()

    def _mineru_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://cdn.example.com/mineru.zip":
            return httpx.Response(200, content=mineru_zip_bytes)
        return httpx.Response(404)

    async def _run_mineru():
        transport = httpx.MockTransport(_mineru_handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            return await _finalize_mineru_zip(
                mineru_job,
                "https://cdn.example.com/mineru.zip",
                mineru_result_dir,
                http_client,
                poll_raw={},
            )

    normalized_mineru = asyncio.run(_run_mineru())
    expected_asset_url = "/api/jobs/job-mineru-nested/assets/mineru/nested/images/fig1.png"
    result_md = (mineru_result_dir / "result.md").read_text(encoding="utf-8")
    assert f'![fig]({expected_asset_url} "caption")' in result_md
    assert f"<img src='{expected_asset_url}'>" in result_md
    assert (mineru_result_dir / "assets" / "mineru" / "nested" / "images" / "fig1.png").is_file()
    assert normalized_mineru["meta"]["page_count"] == 5

    # 2. _strip_markdown preserves paragraph breaks, code block contents, negative numbers, and inequalities.
    sample_md = (
        "Delta is -5.2% year-over-year.\n\n"
        "```python\n"
        "def compute(x):\n"
        "    return x * 2\n"
        "```\n\n"
        "When x < 5\n\n"
        "And y > 3\n"
    )
    stripped = _strip_markdown(sample_md)
    assert "-5.2%" in stripped
    assert "def compute(x):\n    return x * 2" in stripped
    assert "When x < 5\n\nAnd y > 3" in stripped
    assert "```" not in stripped

    # 3. _safe_extract_zip skips symlink entries and enforces byte-size zip-bomb limit.
    symlink_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(symlink_zip, "w") as archive:
        sym = zipfile.ZipInfo("sneaky_link.txt")
        sym.create_system = 3
        sym.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(sym, "/etc/passwd")
        archive.writestr("safe.txt", "ok")

    symlink_dest = tmp_path / "symlink-extracted"
    extracted = _safe_extract_zip(symlink_zip, symlink_dest)
    assert extracted == ["safe.txt"]
    assert (symlink_dest / "safe.txt").read_text(encoding="utf-8") == "ok"
    assert not (symlink_dest / "sneaky_link.txt").exists()
    assert not (symlink_dest / "sneaky_link.txt").is_symlink()

    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("huge.txt", "A" * 4096)
    with patch.object(result_parser, "MAX_RESULT_BYTES", 512):
        with pytest.raises(ResultProcessingError):
            _safe_extract_zip(bomb_zip, tmp_path / "bomb-out")

    # 4. _finalize_paddle blocks raw_name traversal like ..\..\evil.png so nothing escapes assets/.
    paddle_payload = {
        "result": {
            "layoutParsingResults": [
                {
                    "markdown": {
                        "text": "![evil](..\\..\\evil.png)\n\n![good](imgs/good.png)",
                        "images": {
                            "..\\..\\evil.png": "https://cdn.example.com/evil.png",
                            "imgs/good.png": "https://cdn.example.com/good.png",
                        },
                    },
                    "outputImages": {},
                }
            ]
        }
    }
    requested_urls: list[str] = []
    good_png = _make_png_bytes(32, 32)

    def _paddle_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if url == "https://cdn.example.com/paddle.json":
            return httpx.Response(200, json=paddle_payload)
        if url == "https://cdn.example.com/good.png":
            return httpx.Response(200, content=good_png)
        return httpx.Response(200, content=good_png)

    paddle_job = RecognitionJob(
        id="job-paddle-traversal",
        user_id=1,
        provider="paddle",
        feature="document_parsing",
        model="PP-StructureV3",
        options_json="{}",
    )
    paddle_result_dir = tmp_path / "paddle-result"
    paddle_result_dir.mkdir()

    async def _run_paddle():
        transport = httpx.MockTransport(_paddle_handler)
        async with httpx.AsyncClient(transport=transport) as http_client:
            return await _finalize_paddle(
                paddle_job,
                "https://cdn.example.com/paddle.json",
                paddle_result_dir,
                http_client,
            )

    asyncio.run(_run_paddle())
    assert "https://cdn.example.com/evil.png" not in requested_urls
    assert list(tmp_path.rglob("evil.png")) == []
    good_target = paddle_result_dir / "assets" / "paddle" / "page-001" / "images" / "imgs" / "good.png"
    assert good_target.is_file()


def test_cross_user_isolation_and_account_session_and_delete_guards(client):
    _, admin_csrf = login_admin(client)
    settings = get_settings()
    suffix = uuid.uuid4().hex[:8]
    email_a = f"iso-user-a-{suffix}@example.com"
    email_b = f"iso-user-b-{suffix}@example.com"
    pass_a = "UserAPass123"
    pass_b = "UserBPass123"

    for email, name, password in (
        (email_a, "Isolation User A", pass_a),
        (email_b, "Isolation User B", pass_b),
    ):
        resp = client.post(
            "/api/admin/users",
            json={
                "email": email,
                "name": name,
                "password": password,
                "role": "user",
                "isActive": True,
            },
            headers=csrf_headers(admin_csrf),
        )
        assert resp.status_code == 200, resp.text

    client_a1 = TestClient(app)
    client_a2 = TestClient(app)
    client_b = TestClient(app)
    preview_id: str | None = None
    job_id: str | None = None

    try:
        # Multi-session login for User A and revoke-others verification.
        _, csrf_a1 = login(client_a1, email_a, pass_a)
        _, _csrf_a2 = login(client_a2, email_a, pass_a)
        assert client_a1.get("/api/auth/me").status_code == 200
        assert client_a2.get("/api/auth/me").status_code == 200

        revoked = client_a1.post("/api/account/sessions/revoke-others", headers=csrf_headers(csrf_a1))
        assert revoked.status_code == 200, revoked.text
        assert revoked.json()["revoked"] >= 1
        assert client_a2.get("/api/auth/me").status_code == 401
        assert client_a1.get("/api/auth/me").status_code == 200

        # User A creates a queued recognition job and inspects a PDF preview.
        created = client_a1.post(
            "/api/jobs",
            data={
                "provider": "mineru",
                "feature": "agent",
                "model": "pipeline",
                "input_mode": "upload",
                "options": "{}",
            },
            files={"file": ("owner-a.png", _make_png_bytes(48, 48), "image/png")},
            headers=csrf_headers(csrf_a1),
        )
        assert created.status_code == 200, created.text
        job = created.json()["job"]
        job_id = job["id"]
        assert job["status"] == "queued"
        assert (settings.upload_dir / job_id / "source.png").is_file()

        inspected = client_a1.post(
            "/api/pdf/inspect",
            files={"file": ("preview-a.pdf", _make_pdf_bytes(), "application/pdf")},
            headers=csrf_headers(csrf_a1),
        )
        assert inspected.status_code == 200, inspected.text
        preview_id = inspected.json()["previewId"]

        # User B must receive 403 on all of User A's job endpoints and preview endpoint.
        _, csrf_b = login(client_b, email_b, pass_b)

        res_get = client_b.get(f"/api/jobs/{job_id}")
        assert res_get.status_code == 403, res_get.text
        assert "无权" in res_get.json().get("message", "")

        res_cancel = client_b.post(f"/api/jobs/{job_id}/cancel", headers=csrf_headers(csrf_b))
        assert res_cancel.status_code == 403, res_cancel.text
        assert "无权" in res_cancel.json().get("message", "")

        res_delete = client_b.delete(f"/api/jobs/{job_id}", headers=csrf_headers(csrf_b))
        assert res_delete.status_code == 403, res_delete.text
        assert "无权" in res_delete.json().get("message", "")

        res_preview = client_b.get(f"/api/pdf/previews/{preview_id}/pages/0")
        assert res_preview.status_code == 403, res_preview.text
        assert "无权" in res_preview.json().get("message", "")

        # User A cannot delete account while a queued job exists (409).
        blocked_del = client_a1.request(
            "DELETE",
            "/api/account",
            json={"password": pass_a},
            headers=csrf_headers(csrf_a1),
        )
        assert blocked_del.status_code == 409, blocked_del.text

        # After cancelling the job, User A can delete their account (200) and files are cleaned up.
        cancelled = client_a1.post(f"/api/jobs/{job_id}/cancel", headers=csrf_headers(csrf_a1))
        assert cancelled.status_code == 200 and cancelled.json()["job"]["status"] == "cancelled"

        deleted = client_a1.request(
            "DELETE",
            "/api/account",
            json={"password": pass_a},
            headers=csrf_headers(csrf_a1),
        )
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["ok"] is True
        assert not (settings.upload_dir / job_id).exists()
        assert not (settings.result_dir / job_id).exists()
        assert client_a1.get("/api/auth/me").status_code == 401

        # Clean up User B account too.
        del_b = client_b.request(
            "DELETE",
            "/api/account",
            json={"password": pass_b},
            headers=csrf_headers(csrf_b),
        )
        assert del_b.status_code == 200
    finally:
        client_a1.close()
        client_a2.close()
        client_b.close()
        if preview_id:
            shutil.rmtree(settings.temp_dir / "previews" / preview_id, ignore_errors=True)
        if job_id:
            shutil.rmtree(settings.upload_dir / job_id, ignore_errors=True)
            shutil.rmtree(settings.result_dir / job_id, ignore_errors=True)


def test_job_runner_cancel_during_finalize_cleans_orphans_and_maintenance(tmp_path):
    init_database()
    runner_settings = dataclasses.replace(get_settings(), data_dir=tmp_path)
    runner_settings.ensure_dirs()
    runner = JobRunner(runner_settings)

    now = utcnow()
    suffix = uuid.uuid4().hex[:8]
    cancel_job_id = f"cancel-{uuid.uuid4().hex[:16]}"
    stale_job_id = f"stale-{uuid.uuid4().hex[:16]}"
    inflight_job_id = f"inflight-{uuid.uuid4().hex[:16]}"
    fresh_job_id = f"fresh-{uuid.uuid4().hex[:16]}"

    user_id: int | None = None
    old_audit_id: int | None = None
    recent_audit_id: int | None = None

    try:
        with SessionLocal() as db:
            user = User(
                email=f"runner-maint-{suffix}@example.com",
                name="Runner Maint User",
                password_hash=hash_password("RunnerPass123"),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.flush()
            user_id = user.id

            # Job cancelled during finalize.
            db.add(RecognitionJob(
                id=cancel_job_id,
                user_id=user.id,
                provider="mineru",
                feature="agent",
                model="pipeline",
                status="processing",
                cancel_requested=True,
                created_at=now - timedelta(minutes=2),
                updated_at=now - timedelta(minutes=1),
            ))

            # Stale non-in-flight submitting job (>15 min old) -> should be marked failed.
            db.add(RecognitionJob(
                id=stale_job_id,
                user_id=user.id,
                provider="mineru",
                feature="agent",
                model="pipeline",
                status="submitting",
                created_at=now - timedelta(minutes=25),
                updated_at=now - timedelta(minutes=20),
            ))

            # Stale but currently in-flight submitting job -> must stay submitting.
            db.add(RecognitionJob(
                id=inflight_job_id,
                user_id=user.id,
                provider="mineru",
                feature="agent",
                model="pipeline",
                status="submitting",
                created_at=now - timedelta(minutes=25),
                updated_at=now - timedelta(minutes=20),
            ))

            # Fresh submitting job (<15 min old) -> must stay submitting.
            db.add(RecognitionJob(
                id=fresh_job_id,
                user_id=user.id,
                provider="mineru",
                feature="agent",
                model="pipeline",
                status="submitting",
                created_at=now - timedelta(minutes=2),
                updated_at=now - timedelta(minutes=2),
            ))

            expired_sess = AuthSession(
                user_id=user.id,
                token_hash=hash_token(f"expired-{suffix}"),
                csrf_token="csrf-expired",
                created_at=now - timedelta(days=2),
                last_seen_at=now - timedelta(days=1),
                expires_at=now - timedelta(minutes=10),
            )
            active_sess = AuthSession(
                user_id=user.id,
                token_hash=hash_token(f"active-{suffix}"),
                csrf_token="csrf-active",
                created_at=now,
                last_seen_at=now,
                expires_at=now + timedelta(hours=2),
            )
            db.add_all([expired_sess, active_sess])

            old_audit = AuditLog(
                actor_user_id=user.id,
                action="test.old.audit",
                target_type="test",
                target_id=suffix,
                detail_json="{}",
                created_at=now - timedelta(days=200),
            )
            recent_audit = AuditLog(
                actor_user_id=user.id,
                action="test.recent.audit",
                target_type="test",
                target_id=suffix,
                detail_json="{}",
                created_at=now - timedelta(days=5),
            )
            db.add_all([old_audit, recent_audit])
            db.flush()
            expired_sess_id = expired_sess.id
            active_sess_id = active_sess.id
            old_audit_id = old_audit.id
            recent_audit_id = recent_audit.id
            db.commit()

        # 1. _mark_succeeded on a cancel_requested job transitions to cancelled and removes orphan result dir.
        orphan_result_dir = runner_settings.result_dir / cancel_job_id
        orphan_result_dir.mkdir(parents=True, exist_ok=True)
        (orphan_result_dir / "result.md").write_text("orphan output", encoding="utf-8")

        runner._mark_succeeded(cancel_job_id, {"page_count": 4})

        assert not orphan_result_dir.exists()
        with SessionLocal() as db:
            cancelled_job = db.get(RecognitionJob, cancel_job_id)
            assert cancelled_job is not None
            assert cancelled_job.status == "cancelled"
            assert cancelled_job.completed_at is not None

        # 2. _run_maintenance fails stale non-in-flight submitting jobs and prunes expired sessions & old audits.
        runner._run_maintenance(in_flight=(inflight_job_id,))

        with SessionLocal() as db:
            stale_job = db.get(RecognitionJob, stale_job_id)
            inflight_job = db.get(RecognitionJob, inflight_job_id)
            fresh_job = db.get(RecognitionJob, fresh_job_id)
            assert stale_job is not None and stale_job.status == "failed"
            assert stale_job.completed_at is not None
            assert inflight_job is not None and inflight_job.status == "submitting"
            assert fresh_job is not None and fresh_job.status == "submitting"

            assert db.get(AuthSession, expired_sess_id) is None
            assert db.get(AuthSession, active_sess_id) is not None

            assert db.get(AuditLog, old_audit_id) is None
            assert db.get(AuditLog, recent_audit_id) is not None
    finally:
        with SessionLocal() as db:
            for audit_id in (old_audit_id, recent_audit_id):
                if audit_id is not None:
                    row = db.get(AuditLog, audit_id)
                    if row is not None:
                        db.delete(row)
            if user_id is not None:
                user_row = db.get(User, user_id)
                if user_row is not None:
                    db.delete(user_row)
            db.commit()


def test_spa_csp_header_if_dist_present(client):
    dist = Path(
        os.getenv(
            "FRONTEND_DIST",
            str(Path(__file__).resolve().parent.parent / "frontend" / "dist"),
        )
    )
    if not (dist / "index.html").is_file():
        pytest.skip("frontend/dist/index.html is not present")

    response = client.get("/")
    assert response.status_code == 200, response.text
    csp = response.headers.get("content-security-policy", "")
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers.get("cache-control") == "no-cache"
