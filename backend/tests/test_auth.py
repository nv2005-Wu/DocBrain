"""认证与 API Key 用例。"""

from __future__ import annotations

import pytest

from tests.conftest import register


@pytest.mark.asyncio
async def test_register_login_me(client):
    info = await register(client, role="user")
    resp = await client.get("/api/v1/auth/me", headers=info["headers"])
    assert resp.status_code == 200
    assert resp.json()["email"] == info["email"]

    resp = await client.post("/api/v1/auth/login", json={"email": info["email"], "password": "Passw0rd!"})
    assert resp.status_code == 200
    assert resp.json()["access_token"]

    resp = await client.post("/api/v1/auth/login", json={"email": info["email"], "password": "wrong-pass1!"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_weak_password_rejected(client):
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "password": "12345678", "nickname": "弱密码"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_refresh_token(client):
    info = await register(client)
    resp = await client.post("/api/v1/auth/login", json={"email": info["email"], "password": "Passw0rd!"})
    refresh = resp.json()["refresh_token"]
    resp2 = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})
    assert resp2.status_code == 200
    assert resp2.json()["access_token"]


@pytest.mark.asyncio
async def test_api_key_masked_once(client):
    info = await register(client, role="doc_engineer")
    resp = await client.post("/api/v1/users/api-keys", json={"name": "batch"}, headers=info["headers"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["plain_key"].startswith("dbs_")
    assert "****" in body["masked"]

    listing = await client.get("/api/v1/users/api-keys", headers=info["headers"])
    assert listing.status_code == 200
    assert listing.json()[0]["masked"] == body["masked"]
    assert "plain_key" not in listing.json()[0]


@pytest.mark.asyncio
async def test_plain_user_cannot_create_api_key(client):
    info = await register(client, role="user")
    resp = await client.post("/api/v1/users/api-keys", json={"name": "x"}, headers=info["headers"])
    assert resp.status_code == 403
