from __future__ import annotations

from conftest import csrf_headers, login, login_admin


def test_admin_can_create_users_manually(client):
    _, csrf = login_admin(client)
    payload = {
        "email": "manually-created@example.com",
        "name": "手动创建用户",
        "password": "CreatedUser123",
        "role": "user",
        "isActive": True,
    }
    created = client.post("/api/admin/users", json=payload, headers=csrf_headers(csrf))
    assert created.status_code == 200, created.text
    user = created.json()["user"]
    assert user["email"] == payload["email"]
    assert user["name"] == payload["name"]
    assert user["role"] == "user"
    assert user["isActive"] is True

    logged_in, _ = login(client, payload["email"], payload["password"])
    assert logged_in["email"] == payload["email"]
    assert logged_in["isAdmin"] is False

    _, csrf = login_admin(client)
    duplicate = client.post("/api/admin/users", json=payload, headers=csrf_headers(csrf))
    assert duplicate.status_code == 409
    weak = client.post(
        "/api/admin/users",
        json={**payload, "email": "weak@example.com", "password": "123"},
        headers=csrf_headers(csrf),
    )
    assert weak.status_code == 400
    invalid_role = client.post(
        "/api/admin/users",
        json={**payload, "email": "role@example.com", "role": "owner"},
        headers=csrf_headers(csrf),
    )
    assert invalid_role.status_code == 400


def test_regular_user_cannot_create_users(client):
    login(client, "manually-created@example.com", "CreatedUser123")
    response = client.post(
        "/api/admin/users",
        json={"email": "forbidden@example.com", "name": "No", "password": "Password123", "role": "user", "isActive": True},
    )
    assert response.status_code in {401, 403}
