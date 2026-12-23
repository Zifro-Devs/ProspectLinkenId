from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from app.config import settings as base_settings
from app.main import create_app

PASSWORD = "ClaveSegura_12345"
SECRET = "secreto-de-prueba-para-firmar-cookies"


def make_auth_client():
    settings = replace(
        base_settings,
        app_username="admin",
        app_password=PASSWORD,
        auth_secret=SECRET,
        auth_session_hours=1.0,
    )
    app = create_app(settings)
    return TestClient(app)


def test_login_protects_pages_and_apis_and_health_stays_public():
    with make_auth_client() as client:
        # Sin sesión: la página redirige al login y las APIs responden 401
        home = client.get("/", follow_redirects=False)
        assert home.status_code in {303, 307}
        assert home.headers["location"] == "/login"
        assert client.get("/api/ai/prompt").status_code == 401
        assert client.get("/api/results").status_code == 401
        assert client.get("/healthz").status_code == 200
        assert client.get("/static/styles.css").status_code == 200

        login_page = client.get("/login")
        assert login_page.status_code == 200
        assert "Ingresar" in login_page.text

        wrong = client.post("/api/auth/login", json={"username": "admin", "password": "incorrecta"})
        assert wrong.status_code == 401
        assert "incorrectos" in wrong.json()["detail"].lower()

        wrong_user = client.post("/api/auth/login", json={"username": "otro", "password": PASSWORD})
        assert wrong_user.status_code == 401

        ok = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
        assert ok.status_code == 200
        assert ok.json() == {"ok": True}
        cookie = ok.headers.get("set-cookie", "")
        assert "prospecta_session=" in cookie
        assert "httponly" in cookie.lower()
        assert "samesite=lax" in cookie.lower()

        # Con sesión: se puede usar la app normalmente
        assert client.get("/login", follow_redirects=False).status_code in {303, 307}
        home_ok = client.get("/")
        assert home_ok.status_code == 200
        assert "Encuentra nuevos clientes" in home_ok.text
        prompt = client.get("/api/ai/prompt")
        assert prompt.status_code == 200
        assert "Cómo quiero que califiques" in prompt.json()["content"]

        logout = client.post("/api/auth/logout")
        assert logout.status_code == 200
        assert client.get("/api/ai/prompt").status_code == 401
        assert client.get("/", follow_redirects=False).status_code in {303, 307}


def test_login_rate_limit_blocks_after_five_failures():
    with make_auth_client() as client:
        for _ in range(5):
            res = client.post("/api/auth/login", json={"username": "admin", "password": "mala"})
            assert res.status_code == 401
        blocked = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
        assert blocked.status_code == 429
        assert "demasiados intentos" in blocked.json()["detail"].lower()


def test_tampered_session_cookie_is_rejected():
    with make_auth_client() as client:
        ok = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
        token = client.cookies.get("prospecta_session")
        assert token
        client.cookies.set("prospecta_session", token[:-2] + "xx")
        assert client.get("/api/ai/prompt").status_code == 401
