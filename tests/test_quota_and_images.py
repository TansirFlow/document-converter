from __future__ import annotations

import io

from PIL import Image

from app.services.quota import parse_mineru_usage
from conftest import csrf_headers, login_admin


def image_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (480, 320), "#f4f0e8").save(buffer, format="PNG")
    return buffer.getvalue()


def test_parse_mineru_usage_from_official_status_payload():
    payload = {
        "code": 0,
        "msg": "",
        "data": {
            "daily": {"used": 40, "left": 960, "allow_file_num": 5000, "used_file_num": 2},
            "total": {"used": 585, "left": 0},
            "version": {"pipeline": "pipeline3.4.5", "vlm": "vlm3.4.5"},
            "is_pro": False,
            "file_num_pro_expire": "",
        },
    }
    quota = parse_mineru_usage(payload)
    assert quota == {
        "dailyUsed": 40,
        "dailyRemaining": 960,
        "dailyTotal": 1000,
        "dailyFileUsed": 2,
        "dailyFileLimit": 5000,
        "totalUsed": 585,
        "isPro": False,
        "versions": {"pipeline": "pipeline3.4.5", "vlm": "vlm3.4.5"},
        "overQuota": False,
        "overQuotaPages": 0,
    }

    over = parse_mineru_usage({
        "code": 0,
        "data": {
            "daily": {"used": 1020, "left": -20, "allow_file_num": 5000, "used_file_num": 102},
            "total": {"used": 1565, "left": 0},
            "version": {},
            "is_pro": False,
        },
    })
    assert over["dailyTotal"] == 1000
    assert over["dailyRemaining"] == 0
    assert over["overQuota"] is True
    assert over["overQuotaPages"] == 20


def test_admin_quota_endpoint_returns_provider_states(client):
    _, _csrf = login_admin(client)
    response = client.get("/api/admin/quotas")
    assert response.status_code == 200, response.text
    data = response.json()
    items = {item["provider"]: item for item in data["items"]}
    assert set(items) == {"mineru", "paddle"}
    assert {"totalJobs", "todayJobs", "totalPages", "todayPages"} <= set(items["mineru"]["local"])
    assert items["paddle"]["status"] in {"manual", "unsupported", "unconfigured"}
    assert items["paddle"]["official"] is None
    if items["paddle"]["status"] == "manual":
        assert items["paddle"]["manual"]["dailyTotal"] == 20_000
    assert "api_key" not in str(data).lower()


def test_paddle_manual_daily_quota_can_be_updated_from_admin(client):
    _, csrf = login_admin(client)
    providers = client.get("/api/admin/providers").json()["items"]
    paddle = next(item for item in providers if item["provider"] == "paddle")
    assert paddle["manualDailyQuotaPages"] == 20_000
    updated = client.put(
        "/api/admin/providers/paddle",
        json={
            "enabled": paddle["enabled"],
            "baseUrl": paddle["baseUrl"],
            "disabledModels": paddle["disabledModels"],
            "manualDailyQuotaPages": 25_500,
        },
        headers=csrf_headers(csrf),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["provider"]["manualDailyQuotaPages"] == 25_500
    snapshot = client.get("/api/admin/quotas").json()
    quota = next(item for item in snapshot["items"] if item["provider"] == "paddle")
    if quota["status"] == "manual":
        assert quota["manual"]["dailyTotal"] == 25_500
    restore = client.put(
        "/api/admin/providers/paddle",
        json={
            "enabled": paddle["enabled"],
            "baseUrl": paddle["baseUrl"],
            "disabledModels": paddle["disabledModels"],
            "manualDailyQuotaPages": 20_000,
        },
        headers=csrf_headers(csrf),
    )
    assert restore.status_code == 200
    assert restore.json()["provider"]["manualDailyQuotaPages"] == 20_000


def test_image_upload_is_validated_and_creates_recognition_job(client):
    _, csrf = login_admin(client)
    created = client.post(
        "/api/jobs",
        data={
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "input_mode": "upload",
            "options": "{}",
        },
        files={"file": ("invoice-scan.png", image_bytes(), "image/png")},
        headers=csrf_headers(csrf),
    )
    assert created.status_code == 200, created.text
    job = created.json()["job"]
    assert job["originalFilename"] == "invoice-scan.png"
    assert job["pageCount"] == 1
    cancelled = client.post(f"/api/jobs/{job['id']}/cancel", headers=csrf_headers(csrf))
    assert cancelled.status_code == 200
    removed = client.delete(f"/api/jobs/{job['id']}", headers=csrf_headers(csrf))
    assert removed.status_code == 200

    invalid = client.post(
        "/api/jobs",
        data={
            "provider": "mineru",
            "feature": "agent",
            "model": "pipeline",
            "input_mode": "upload",
            "options": "{}",
        },
        files={"file": ("broken.png", b"not an image", "image/png")},
        headers=csrf_headers(csrf),
    )
    assert invalid.status_code == 400