from __future__ import annotations

import os
import tempfile

TEST_DATA = tempfile.mkdtemp(prefix="docflow-tests-")
os.environ.update({
    "APP_ENV": "test",
    "APP_SECRET_KEY": "unit-test-secret-key-not-for-production",
    "DATA_DIR": TEST_DATA,
    "DATABASE_URL": "sqlite:///" + (TEST_DATA.replace("\\", "/") + "/app.db"),
    "JOB_RUNNER_ENABLED": "false",
    "JOB_POLL_SECONDS": "0.2",
    "COOKIE_SECURE": "false",
    "BOOTSTRAP_ADMIN_EMAIL": "admin@test.local",
    "BOOTSTRAP_ADMIN_PASSWORD": "AdminPass123!",
    "BOOTSTRAP_ADMIN_NAME": "Test Admin",
    "MAX_UPLOAD_MB": "10",
})

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, email: str, password: str):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    data = response.json()
    return data["user"], response.headers.get("x-csrf-token") or data["csrfToken"]


def login_admin(client: TestClient):
    return login(client, "admin@test.local", "AdminPass123!")


def csrf_headers(token: str):
    return {"X-CSRF-Token": token}
