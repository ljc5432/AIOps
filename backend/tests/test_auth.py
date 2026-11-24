"""认证：PBKDF2 / JWT 原语 + 开启认证后的接口行为。"""
import time

import pytest
from fastapi.testclient import TestClient

from aiops_platform.config import get_settings
from aiops_platform.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from aiops_platform.main import app

SECRET = "test-secret"


# ---------- 原语 ----------

def test_password_hash_roundtrip():
    stored = hash_password("s3cret!")
    assert stored.startswith("pbkdf2_sha256$")
    assert verify_password("s3cret!", stored)
    assert not verify_password("wrong", stored)
    assert not verify_password("s3cret!", "not-a-valid-hash")


def test_password_hash_unique_salt():
    assert hash_password("same") != hash_password("same")  # 随机盐


def test_jwt_roundtrip_and_expiry():
    token = create_access_token("admin", SECRET, expires_minutes=1, role="admin")
    payload = decode_access_token(token, SECRET)
    assert payload and payload["sub"] == "admin" and payload["role"] == "admin"

    expired = create_access_token("admin", SECRET, expires_minutes=-1)
    assert decode_access_token(expired, SECRET) is None


def test_jwt_rejects_tampering_and_bad_signature():
    token = create_access_token("admin", SECRET, expires_minutes=5)
    header, payload, signature = token.split(".")
    # 篡改 payload
    assert decode_access_token(f"{header}.{payload[:-2]}aa.{signature}", SECRET) is None
    # 错误密钥
    assert decode_access_token(token, "other-secret") is None
    # 非法格式
    assert decode_access_token("garbage", SECRET) is None
    assert decode_access_token("", SECRET) is None


# ---------- 接口行为（显式开启认证） ----------

@pytest.fixture
def auth_client(monkeypatch):
    """开启认证的 TestClient；users 表由 _clean_tables 清空，lifespan 会重建初始 admin。"""
    monkeypatch.setenv("AUTH_ENABLED", "true")
    monkeypatch.setenv("JWT_SECRET_KEY", SECRET)
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "admin123")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def _login(client, username="admin", password="admin123"):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_protected_route_requires_token(auth_client):
    assert auth_client.get("/api/tasks").status_code == 401
    assert auth_client.get("/api/auth/me").status_code == 401
    # health 不需要认证
    assert auth_client.get("/health").status_code == 200


def test_login_success_and_token_grants_access(auth_client):
    resp = _login(auth_client)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["username"] == "admin" and body["role"] == "admin"
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    assert auth_client.get("/api/auth/me", headers=headers).json()["username"] == "admin"
    assert auth_client.get("/api/tasks", headers=headers).status_code == 200


def test_login_wrong_password_same_message_as_unknown_user(auth_client):
    wrong = _login(auth_client, password="nope")
    unknown = _login(auth_client, username="ghost")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]  # 防用户名枚举


def test_garbage_and_expired_token_rejected(auth_client):
    assert auth_client.get("/api/tasks", headers={"Authorization": "Bearer garbage"}).status_code == 401
    expired = create_access_token("admin", SECRET, expires_minutes=-1)
    assert auth_client.get("/api/tasks", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_change_password_flow(auth_client):
    token = _login(auth_client).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    resp = auth_client.post(
        "/api/auth/change-password", json={"old_password": "admin123", "new_password": "newpass123"}, headers=headers
    )
    assert resp.status_code == 200
    assert _login(auth_client, password="admin123").status_code == 401
    assert _login(auth_client, password="newpass123").status_code == 200
