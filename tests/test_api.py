from __future__ import annotations

import io

from PIL import Image
from conftest import csrf_headers, login, login_admin


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def test_public_endpoints(client):
    health = client.get("/api/health")
    assert health.status_code == 200 and health.json()["ok"] is True
    site = client.get("/api/site")
    assert site.status_code == 200
    assert "providers" in site.json()


def test_login_profile_password_and_sessions(client):
    user, csrf = login_admin(client)
    assert user["isAdmin"] is True
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["csrfToken"] == csrf

    email = "alice@example.com"
    reg = client.post("/api/auth/register", json={"email": email, "name": "Alice", "password": "AlicePass123"})
    assert reg.status_code == 200, reg.text
    assert reg.json()["user"]["role"] == "user"
    _, csrf = login(client, email, "AlicePass123")

    forbidden = client.patch("/api/account/profile", json={"name": "No CSRF"})
    assert forbidden.status_code == 403
    updated = client.patch("/api/account/profile", json={"name": "Alice Zhang"}, headers=csrf_headers(csrf))
    assert updated.status_code == 200 and updated.json()["user"]["name"] == "Alice Zhang"

    wrong = client.post("/api/account/password", json={"current_password": "wrong", "new_password": "NewAlice123"}, headers=csrf_headers(csrf))
    assert wrong.status_code == 400
    changed = client.post("/api/account/password", json={"current_password": "AlicePass123", "new_password": "NewAlice123"}, headers=csrf_headers(csrf))
    assert changed.status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "AlicePass123"}).status_code == 401
    _, new_csrf = login(client, email, "NewAlice123")
    sessions = client.get("/api/account/sessions")
    assert sessions.status_code == 200 and len(sessions.json()["items"]) >= 1
    assert client.get("/api/admin/overview").status_code == 403
    assert client.post("/api/auth/logout", headers=csrf_headers(new_csrf)).status_code == 200


def test_admin_provider_configuration_masks_secrets(client):
    _, csrf = login_admin(client)
    providers = client.get("/api/admin/providers")
    assert providers.status_code == 200
    items = providers.json()["items"]
    assert {x["provider"] for x in items} == {"mineru", "paddle"}

    secret = "very-secret-provider-token-998877"
    update = client.put(
        "/api/admin/providers/paddle",
        json={"enabled": True, "base_url": "https://paddleocr.aistudio-app.com", "api_key": secret, "disabled_models": ["paddle:ocr:PP-OCRv5-latin"]},
        headers=csrf_headers(csrf),
    )
    assert update.status_code == 200, update.text
    provider = update.json()["provider"]
    assert provider["hasKey"] is True
    assert secret not in str(provider)
    assert provider["maskedKey"].endswith("8877")
    assert "paddle:ocr:PP-OCRv5-latin" in provider["disabledModels"]

    catalog = client.get("/api/catalog")
    assert catalog.status_code == 200
    paddle = next(x for x in catalog.json()["providers"] if x["id"] == "paddle")
    ocr = next(x for x in paddle["features"] if x["id"] == "ocr")
    latin = next(x for x in ocr["models"] if x["id"] == "PP-OCRv5-latin")
    assert latin["available"] is False and latin["disabled"] is True

    restore = client.put(
        "/api/admin/providers/paddle",
        json={"enabled": True, "base_url": "https://paddleocr.aistudio-app.com", "api_key": None, "disabled_models": []},
        headers=csrf_headers(csrf),
    )
    assert restore.status_code == 200
    assert restore.json()["provider"]["hasKey"] is True


def test_admin_overview_settings_and_users(client):
    _, csrf = login_admin(client)
    overview = client.get("/api/admin/overview")
    assert overview.status_code == 200
    data = overview.json()
    assert len(data["timeline"]) == 14
    assert data["users"]["total"] >= 1

    settings = client.put(
        "/api/admin/settings",
        json={"site_name": "DocFlow Test", "site_tagline": "Testing", "allow_registration": True, "max_upload_mb": 10},
        headers=csrf_headers(csrf),
    )
    assert settings.status_code == 200
    assert settings.json()["settings"]["siteName"] == "DocFlow Test"
    users = client.get("/api/admin/users")
    assert users.status_code == 200 and users.json()["total"] >= 1
    alice = next(x for x in users.json()["items"] if x["email"] == "alice@example.com")
    disabled = client.patch(f"/api/admin/users/{alice['id']}", json={"is_active": False}, headers=csrf_headers(csrf))
    assert disabled.status_code == 200 and disabled.json()["user"]["isActive"] is False
    enabled = client.patch(f"/api/admin/users/{alice['id']}", json={"is_active": True}, headers=csrf_headers(csrf))
    assert enabled.status_code == 200


def test_job_validation_lifecycle_and_isolation(client):
    _, csrf = login_admin(client)
    # Configure a key for Paddle for the duration of this test.
    client.put(
        "/api/admin/providers/paddle",
        json={"enabled": True, "base_url": "https://paddleocr.aistudio-app.com", "api_key": "test-token-value", "disabled_models": []},
        headers=csrf_headers(csrf),
    )
    bad = client.post(
        "/api/jobs",
        data={"provider": "paddle", "feature": "ocr", "model": "not-a-model", "input_mode": "url", "source_url": "https://example.com/a.pdf", "options": "{}"},
        headers=csrf_headers(csrf),
    )
    assert bad.status_code == 400

    missing_csrf = client.post(
        "/api/jobs",
        data={"provider": "mineru", "feature": "agent", "model": "pipeline", "input_mode": "url", "source_url": "https://example.com/a.pdf", "options": "{}"},
    )
    assert missing_csrf.status_code == 403

    created = client.post(
        "/api/jobs",
        data={
            "provider": "paddle",
            "feature": "ocr",
            "model": "PP-OCRv6",
            "input_mode": "url",
            "source_url": "https://example.com/sample.pdf",
            "options": '{"visualize":true,"pageRanges":""}',
        },
        headers=csrf_headers(csrf),
    )
    assert created.status_code == 200, created.text
    job = created.json()["job"]
    assert job["status"] == "queued"
    job_id = job["id"]

    detail = client.get(f"/api/jobs/{job_id}")
    assert detail.status_code == 200
    assert detail.json()["job"]["provider"] == "paddle"

    cancel = client.post(f"/api/jobs/{job_id}/cancel", headers=csrf_headers(csrf))
    assert cancel.status_code == 200 and cancel.json()["job"]["status"] == "cancelled"
    delete = client.delete(f"/api/jobs/{job_id}", headers=csrf_headers(csrf))
    assert delete.status_code == 200

    upload = client.post(
        "/api/jobs",
        data={
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "input_mode": "upload",
            "options": "{}",
        },
        files={"file": ("scan.png", png_bytes(), "image/png")},
        headers=csrf_headers(csrf),
    )
    assert upload.status_code == 200, upload.text
    created_job = upload.json()["job"]
    assert created_job["originalFilename"] == "scan.png"
    client.post(f"/api/jobs/{created_job['id']}/cancel", headers=csrf_headers(csrf))
    client.delete(f"/api/jobs/{created_job['id']}", headers=csrf_headers(csrf))
