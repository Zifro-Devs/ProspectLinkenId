from __future__ import annotations

import json
import os
import time
from dataclasses import replace

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import BASE_DIR, settings as base_settings
from app.main import create_app
from app.repository import Repository

TEST_DSN = os.getenv("TEST_DATABASE_URL", "").strip()


class FakeOpenRouter:
    def __init__(self):
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def chat_completion(self, messages, *, max_tokens, temperature=0.1):
        self.calls += 1
        content = messages[-1]["content"]
        payload = json.loads(content[content.find("{") :])
        analyses = []
        for idx, profile in enumerate(payload["profiles"]):
            analyses.append(
                {
                    "person_id": profile["person_id"],
                    "probability": 88 if idx % 2 == 0 else 52,
                    "profile_brief": "Perfil con buen cargo y trayectoria estable.",
                    "reason": "Tiene capacidad económica probable y estabilidad profesional.",
                    "factors": [{"label": "Cargo", "impact": "positive", "detail": "Alto cargo directivo"}],
                    "risk_flags": ["Información salarial inferida"],
                }
            )
        return {
            "content": json.dumps({"analyses": analyses}),
            "model": "deepseek/deepseek-v4.1-flash",
            "usage": {"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120, "cost_usd": 0.0011},
            "raw": {},
        }


def profile_row(person_id: str, name: str, title: str):
    return {
        "person_id": person_id,
        "profile_url": f"https://www.linkedin.com/in/{person_id}",
        "full_name": name,
        "headline": f"{title} en Acme",
        "about": "Perfil de prueba",
        "job_title": title,
        "company_name": "Acme",
        "company_domain": "acme.com",
        "location": "Bogotá, Colombia",
        "country_code": "co",
        "experience": [{"title": title, "company": "Acme", "start": "2020-01-01", "end": "Presente"}],
        "education": [],
        "skills": ["Python"],
        "connections": 500,
        "source_updated_at": "2026-11-30T12:00:00+00:00",
        "raw": {"personId": person_id, "fullName": name, "seniority": "cxo", "companyEmployeeCount": 30},
        "search_id": None,
    }


@pytest.fixture()
def ai_client():
    if not TEST_DSN:
        pytest.skip("TEST_DATABASE_URL no configurado")
    try:
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute("truncate table profiles, search_datasets, searches cascade")
        repo = Repository(TEST_DSN)
        repo.insert_profiles(
            [
                profile_row("P-1", "Ada Lovelace", "CEO"),
                profile_row("P-2", "Grace Hopper", "CTO"),
            ]
        )
        repo.close()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL de pruebas no disponible: {exc}")

    prompt_file = BASE_DIR / "prompts" / "evaluation_criteria.md"
    settings = replace(
        base_settings,
        apify_token="apify-test",
        app_password="",
        auth_secret="",
        database_url=TEST_DSN,
        openrouter_api_key="or-test",
        openrouter_model="deepseek/deepseek-v4.1-flash",
        ai_prompt_path=str(prompt_file),
        ai_batch_size=2,
        ai_max_profiles_per_run=10,
        openrouter_input_price_per_1m=0.13,
        openrouter_output_price_per_1m=0.59,
    )
    fake = FakeOpenRouter()
    app = create_app(settings, openrouter_factory=lambda: fake)
    with TestClient(app) as client:
        yield client, fake, TEST_DSN
    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        conn.execute("truncate table profiles, search_datasets, searches cascade")


def test_criteria_endpoints_return_questions_and_save_answers(tmp_path):
    prompt_file = tmp_path / "evaluation_criteria.md"
    answers_file = tmp_path / "criteria_answers.json"
    settings = replace(
        base_settings,
        apify_token="apify-test",
        openrouter_api_key="or-test",
        app_password="",
        auth_secret="",
        ai_prompt_path=str(prompt_file),
        ai_criteria_path=str(answers_file),
    )
    app = create_app(settings, openrouter_factory=FakeOpenRouter)
    with TestClient(app) as client:
        res = client.get("/api/ai/criteria")
        assert res.status_code == 200
        data = res.json()
        assert len(data["questions"]) >= 6
        assert data["questions"][0]["type"] == "textarea"
        assert any(q["type"] == "checkboxes" for q in data["questions"])
        assert any(q["type"] == "radio" for q in data["questions"])
        assert data["answers"]["priority"]

        new_answers = dict(data["answers"])
        new_answers.update(
            {
                "priority": "Dar más valor a gerentes de empresas grandes.",
                "important_factors": ["company"],
                "strictness": "amplio",
                "extra_instructions": "Preferir sector tecnología.",
            }
        )
        saved = client.put("/api/ai/criteria", json={"answers": new_answers})
        assert saved.status_code == 200
        assert saved.json()["saved"] is True
        assert answers_file.exists()
        generated = prompt_file.read_text(encoding="utf-8")
        assert "Dar más valor a gerentes de empresas grandes." in generated
        assert "Sé más flexible" in generated
        assert "- Empresa y sector" in generated
        assert "Preferir sector tecnología." in generated

        reopened = client.get("/api/ai/criteria")
        assert reopened.status_code == 200
        reopened_data = reopened.json()
        assert reopened_data["answers"]["priority"] == "Dar más valor a gerentes de empresas grandes."
        assert reopened_data["answers"]["important_factors"] == ["company"]
        assert reopened_data["answers"]["strictness"] == "amplio"
        assert reopened_data["answers"]["extra_instructions"] == "Preferir sector tecnología."
        assert reopened_data["updated_at"]

        invalid = client.put("/api/ai/criteria", json={"answers": {**new_answers, "priority": ""}})
        assert invalid.status_code == 422
        invalid_factors = client.put("/api/ai/criteria", json={"answers": {**new_answers, "important_factors": []}})
        assert invalid_factors.status_code == 422


def test_prompt_endpoints_read_and_update_file(tmp_path):
    prompt_file = tmp_path / "prompt.md"
    prompt_file.write_text("Prompt inicial con instrucciones suficientes para evaluar perfiles.", encoding="utf-8")
    settings = replace(
        base_settings,
        apify_token="apify-test",
        openrouter_api_key="or-test",
        app_password="",
        auth_secret="",
        ai_prompt_path=str(prompt_file),
    )
    app = create_app(settings, openrouter_factory=FakeOpenRouter)
    with TestClient(app) as client:
        res = client.get("/api/ai/prompt")
        assert res.status_code == 200
        data = res.json()
        assert "Prompt inicial" in data["content"]
        assert data["hash"]

        new_content = "Nuevo prompt para seguros de vida: evalúa ingresos, estabilidad y capacidad de pago con claridad."
        saved = client.put("/api/ai/prompt", json={"content": new_content})
        assert saved.status_code == 200
        assert saved.json()["saved"] is True
        assert saved.json()["hash"] != data["hash"]
        assert prompt_file.read_text(encoding="utf-8").strip() == new_content

        too_short = client.put("/api/ai/prompt", json={"content": "corto"})
        assert too_short.status_code == 422


def test_ai_status_analyze_poll_list_and_profile_detail(ai_client):
    client, fake, _ = ai_client
    status = client.get("/api/ai/status").json()
    assert status["configured"] is True
    assert status["pending_count"] == 2
    assert status["analyzed_count"] == 0
    assert status["to_analyze_count"] == 2
    assert status["estimated_cost_usd"] > 0
    assert status["prompt_hash"]

    started = client.post("/api/ai/analyze", json={})
    assert started.status_code == 200
    job = started.json()
    assert job["status"] in {"queued", "running", "completed"}
    job_id = job["id"]
    final = None
    deadline = time.time() + 5
    while time.time() < deadline:
        final = client.get(f"/api/ai/jobs/{job_id}").json()
        if final["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert final is not None and final["status"] == "completed", final
    assert final["analyzed"] == 2
    assert final["failed"] == 0
    assert final["cost_usd"] == pytest.approx(0.0011)
    assert fake.calls == 1

    status2 = client.get("/api/ai/status").json()
    assert status2["analyzed_count"] == 2
    assert status2["pending_count"] == 0
    assert status2["total_ai_cost_usd"] == pytest.approx(0.0011)

    analyses = client.get("/api/ai/analyses").json()
    assert analyses["total"] == 2
    items = analyses["items"]
    assert items[0]["probability"] >= items[1]["probability"]
    top = items[0]
    assert top["profile_id"]
    assert top["full_name"] in {"Ada Lovelace", "Grace Hopper"}
    assert top["job_title"] in {"CEO", "CTO"}
    assert top["reason"].startswith("Tiene capacidad económica")
    assert top["band"] in {"alta", "media"}
    assert top["factors"][0]["label"] == "Cargo"

    alta = client.get("/api/ai/analyses", params={"band": "alta"}).json()
    assert alta["total"] == 1
    assert alta["items"][0]["probability"] == 88

    by_name = client.get("/api/ai/analyses", params={"q": "ada"}).json()
    assert by_name["total"] == 1
    assert by_name["items"][0]["full_name"] == "Ada Lovelace"

    detail = client.get(f"/api/profiles/{top['profile_id']}").json()
    ai_analysis = detail["ai_analysis"]
    assert ai_analysis["status"] == "completed"
    assert ai_analysis["probability"] == top["probability"]
    assert ai_analysis["reason"] == top["reason"]
    assert ai_analysis["risk_flags"] == ["Información salarial inferida"]

    again = client.post("/api/ai/analyze", json={})
    assert again.status_code == 422
    assert "pendientes" in again.json()["detail"].lower()

    bad_band = client.get("/api/ai/analyses", params={"band": "otra"})
    assert bad_band.status_code == 422
