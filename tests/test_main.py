from __future__ import annotations

import io
from dataclasses import replace

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import settings as base_settings
from app.main import create_app

TEST_SETTINGS = replace(
    base_settings,
    apify_token="apify-test",
    app_password="",
    auth_secret="",
    database_url="postgresql://prospecta:test@127.0.0.1:5432/prospecta_test",
    max_requested_count=10000,
    profile_price_per_1000_usd=6.0,
)

PROFILE = {
    "id": "22222222-2222-2222-2222-222222222222",
    "person_id": "P-1",
    "profile_url": "https://www.linkedin.com/in/ada",
    "full_name": "Ada Lovelace",
    "headline": "CTO",
    "about": "Motores analíticos",
    "job_title": "CTO",
    "company_name": "Analytical Engines",
    "company_domain": "analytical.example",
    "location": "Bogotá, Colombia",
    "country_code": "co",
    "experience": [{"title": "CTO", "companyName": "Analytical Engines"}],
    "education": [],
    "skills": ["Python"],
    "connections": 100,
    "source_updated_at": "2026-11-30T12:00:00+00:00",
    "search_id": "33333333-3333-3333-3333-333333333333",
    "created_at": "2026-12-22T10:00:00+00:00",
    "updated_at": "2026-12-22T10:00:00+00:00",
    "raw": {"personId": "P-1", "fullName": "Ada Lovelace"},
}


class MainFakeRepo:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def ping(self):
        return None

    def get_all_dataset_ids(self, limit=5000):
        return ["ds-1"]

    def get_all_person_ids(self, limit=10000):
        return ["P-1"]

    def list_profiles(self, *, q="", job_title="", location="", sort="created_at", order="desc", page=1, page_size=25):
        assert page >= 1
        return [{k: v for k, v in PROFILE.items() if k != "raw"}], 1

    def get_profile(self, profile_id):
        return PROFILE if profile_id == PROFILE["id"] else None

    def iter_profiles_for_export(self, *, q="", job_title="", location="", search_id=None, batch_size=500):
        yield PROFILE

    def get_stats(self):
        return {
            "profiles_count": 1,
            "searches_count": 0,
            "completed_searches": 0,
            "failed_searches": 0,
            "delivered_total": 0,
            "requested_total": 0,
            "cost_total_usd": 0.0,
            "estimated_cost_total_usd": 0.0,
            "datasets_count": 1,
        }

    def list_searches(self, limit=100):
        return []

    def list_search_datasets(self, search_id=None, limit=5000):
        return [{"dataset_id": "ds-1", "search_id": "s-1"}]


class MainFakeApify:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def get_account(self):
        return {"username": "demo", "email": None, "plan": "Starter", "credit_usd": 19.0, "credit_label": "Crédito mensual del plan"}


def make_client():
    app = create_app(TEST_SETTINGS, repo_factory=MainFakeRepo, apify_factory=MainFakeApify)
    return TestClient(app)


def test_index_and_static_served():
    client = make_client()
    res = client.get("/")
    assert res.status_code == 200
    assert "Encuentra nuevos clientes" in res.text
    assert "Prospecta" not in res.text
    assert "historyBtn" not in res.text
    assert "/static/app.js" in res.text
    js = client.get("/static/app.js")
    assert js.status_code == 200
    assert "instant_search" not in js.text
    css = client.get("/static/styles.css")
    assert css.status_code == 200


def test_status_endpoint():
    with make_client() as client:
        res = client.get("/api/status")
        assert res.status_code == 200
        data = res.json()
        assert data["apify"]["ok"] is True
        assert data["database"]["ok"] is True
        assert data["config"]["price_per_1000_usd"] == 6.0
        assert "apify_token" not in res.text.lower()
        assert "postgresql://" not in res.text


def test_estimate_endpoint():
    with make_client() as client:
        res = client.post(
            "/api/estimate",
            json={
                "filters": {"title_keywords": ["CEO"], "countries": ["co"]},
                "requested_count": 30,
                "execution_mode": "run",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["estimated_cost_usd"] == 0.18
        assert data["errors"] == []
        assert data["exclusions"]["datasets"] == 1
        assert data["actor_input_preview"]["titleKeywords"] == ["CEO"]

        invalid = client.post(
            "/api/estimate",
            json={"filters": {"countries": ["co"]}, "requested_count": 30, "execution_mode": "instant"},
        )
        assert invalid.status_code == 200
        errors = invalid.json()["errors"]
        assert any("Escribe un cargo" in e for e in errors)
        assert any("25" in e for e in errors)


def test_create_search_requires_confirmation_and_short_circuits():
    with make_client() as client:
        res = client.post(
            "/api/searches",
            json={"filters": {"title_keywords": ["CEO"]}, "requested_count": 30, "confirm_estimate": False},
        )
        assert res.status_code == 422
        assert "estimación" in res.json()["detail"].lower()


def test_profiles_list_detail_and_exports():
    with make_client() as client:
        res = client.get("/api/profiles", params={"q": "Ada", "job_title": "CTO", "page": 1, "page_size": 25})
        assert res.status_code == 200
        data = res.json()
        assert data["total"] == 1
        assert data["items"][0]["full_name"] == "Ada Lovelace"
        assert "raw" not in data["items"][0]
        assert data["pages"] == 1

        detail = client.get(f"/api/profiles/{PROFILE['id']}")
        assert detail.status_code == 200
        assert detail.json()["raw"]["personId"] == "P-1"

        missing = client.get("/api/profiles/not-a-uuid")
        assert missing.status_code == 404

        csv_res = client.get("/api/export", params={"format": "csv", "q": "Ada"})
        assert csv_res.status_code == 200
        assert csv_res.headers["content-type"].startswith("text/csv")
        assert "perfiles_" in csv_res.headers["content-disposition"]
        assert csv_res.content.startswith(b"\xef\xbb\xbf")
        assert "Ada Lovelace".encode() in csv_res.content

        xlsx_res = client.get("/api/export", params={"format": "xlsx"})
        assert xlsx_res.status_code == 200
        workbook = load_workbook(io.BytesIO(xlsx_res.content))
        assert workbook["Perfiles"].cell(row=2, column=1).value == "Ada Lovelace"

        stats = client.get("/api/stats")
        assert stats.status_code == 200
        assert stats.json()["profiles_count"] == 1

        history = client.get("/api/history")
        assert history.status_code == 200
        assert history.json()["searches"] == []
        assert history.json()["stats"]["profiles_count"] == 1


def test_validation_error_is_friendly():
    with make_client() as client:
        res = client.post(
            "/api/estimate",
            json={"filters": {"title_keywords": ["ab"]}, "requested_count": 30},
        )
        assert res.status_code == 422
        detail = res.json()["detail"]
        assert isinstance(detail, str)
        assert "3 y 64" in detail
