from __future__ import annotations

import json
import time
from dataclasses import replace

import httpx
import pytest

from app.ai_service import (
    AIService,
    band_for,
    build_profile_context,
    parse_analyses,
)
from app.config import settings as base_settings
from app.errors import ConfigError, FilterError, ProviderError
from app.openrouter_client import OpenRouterClient


# ---------------------------------------------------------------------------
# OpenRouter client
# ---------------------------------------------------------------------------
def make_or_client(handler, sleeps=None):
    sleeps = sleeps if sleeps is not None else []
    client = OpenRouterClient(
        api_key="or-test-key",
        model="deepseek/deepseek-v4.1-flash",
        base_url="https://openrouter.ai/api/v1",
        timeout_seconds=30,
        transport=httpx.MockTransport(handler),
        sleep=lambda seconds: sleeps.append(seconds),
        max_retries=3,
    )
    return client, sleeps


def test_openrouter_chat_completion_request_and_parse():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.read().decode())
        return httpx.Response(
            200,
            json={
                "model": "deepseek/deepseek-v4.1-flash",
                "choices": [{"message": {"role": "assistant", "content": '{"analyses": []}'}}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150, "cost": 0.00042},
            },
        )

    client, _ = make_or_client(handler)
    result = client.chat_completion(
        [{"role": "system", "content": "prompt"}, {"role": "user", "content": "data"}],
        max_tokens=900,
        temperature=0.1,
    )
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["auth"] == "Bearer or-test-key"
    assert captured["body"]["model"] == "deepseek/deepseek-v4.1-flash"
    assert captured["body"]["max_tokens"] == 900
    assert captured["body"]["usage"] == {"include": True}
    assert captured["body"]["reasoning"] == {"enabled": False}
    assert result["content"] == '{"analyses": []}'
    assert result["usage"] == {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150, "cost_usd": 0.00042}
    client.close()


def test_openrouter_retries_429_with_retry_after():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": {"message": "rate limit"}})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
        )

    client, sleeps = make_or_client(handler)
    result = client.chat_completion([{"role": "user", "content": "hola"}], max_tokens=10)
    assert result["content"] == "ok"
    assert sleeps == [1.0]
    assert calls["n"] == 2
    client.close()


def test_openrouter_402_message_mentions_credit():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": {"message": "Insufficient credits"}})

    client, _ = make_or_client(handler)
    with pytest.raises(ProviderError) as exc:
        client.chat_completion([{"role": "user", "content": "hola"}], max_tokens=10)
    assert "crédito" in str(exc.value).lower()
    client.close()


# ---------------------------------------------------------------------------
# Prompt / contexto / parser
# ---------------------------------------------------------------------------
def test_prompt_file_is_loaded_and_changes_hash(tmp_path):
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Evalúa seguros de vida v1", encoding="utf-8")
    settings = replace(base_settings, ai_prompt_path=str(prompt))
    service = AIService(
        settings,
        repo_factory=lambda: None,  # no se usa para load_prompt
        client_factory=lambda: None,
    )
    try:
        first = service.load_prompt()
        assert first["text"] == "Evalúa seguros de vida v1"
        assert len(first["hash"]) == 64
        prompt.write_text("Evalúa seguros de vida v2", encoding="utf-8")
        second = service.load_prompt()
        assert second["hash"] != first["hash"]
    finally:
        service.shutdown()

    missing = replace(settings, ai_prompt_path=str(tmp_path / "nope.md"))
    service2 = AIService(missing, repo_factory=lambda: None, client_factory=lambda: None)
    try:
        with pytest.raises(ConfigError):
            service2.load_prompt()
    finally:
        service2.shutdown()


def test_criteria_answers_generate_prompt(tmp_path):
    prompt_path = tmp_path / "evaluation_criteria.md"
    answers_path = tmp_path / "criteria_answers.json"
    settings = replace(
        base_settings,
        ai_prompt_path=str(prompt_path),
        ai_criteria_path=str(answers_path),
    )
    service = AIService(settings, repo_factory=lambda: None, client_factory=lambda: None)
    try:
        data = service.get_criteria()
        assert len(data["questions"]) >= 6
        assert data["answers"]["strictness"] == "equilibrado"
        assert data["answers"]["important_factors"] == ["role", "company", "stability", "activity"]

        new_answers = dict(data["answers"])
        new_answers.update(
            {
                "priority": "Dar más peso a dueños de empresas grandes de tecnología.",
                "strictness": "exigente",
                "important_factors": ["role", "company"],
                "extra_instructions": "Ignorar perfiles junior.",
            }
        )
        saved = service.save_criteria(new_answers)
        assert saved["saved"] is True
        assert answers_path.exists()
        text = prompt_path.read_text(encoding="utf-8")
        assert "Dar más peso a dueños de empresas grandes de tecnología." in text
        assert "Sé exigente" in text
        assert "- Cargo y nivel económico" in text
        assert "- Empresa y sector" in text
        assert "Ignorar perfiles junior." in text
        prompt = service.load_prompt()
        first_hash = prompt["hash"]
        assert service.get_criteria()["answers"]["strictness"] == "exigente"
        service.save_criteria({**new_answers, "extra_instructions": "Otra indicación distinta."})
        assert service.load_prompt()["hash"] != first_hash

        with pytest.raises(FilterError):
            service.save_criteria({**new_answers, "priority": ""})
        with pytest.raises(FilterError):
            service.save_criteria({**new_answers, "important_factors": []})
        with pytest.raises(FilterError):
            service.save_criteria({**new_answers, "strictness": "otro"})
    finally:
        service.shutdown()


def test_prompt_can_be_saved_and_changes_hash(tmp_path):
    prompt = tmp_path / "prompt.md"
    prompt.write_text("Evalúa seguros de vida con esta rúbrica inicial.", encoding="utf-8")
    settings = replace(base_settings, ai_prompt_path=str(prompt))
    service = AIService(settings, repo_factory=lambda: None, client_factory=lambda: None)
    try:
        initial = service.get_prompt()
        new_text = "Nuevo prompt completo para evaluar capacidad de pago y probabilidad de compra con pesos distintos."
        saved = service.save_prompt(new_text)
        assert saved["text"] == new_text
        assert saved["hash"] != initial["hash"]
        assert prompt.read_text(encoding="utf-8").strip() == new_text
        assert service.get_prompt()["hash"] == saved["hash"]
        with pytest.raises(FilterError):
            service.save_prompt("corto")
    finally:
        service.shutdown()


def test_prompt_is_split_between_external_criteria_and_internal_format():
    service = AIService(base_settings, repo_factory=lambda: None, client_factory=lambda: None)
    try:
        prompt = service.load_prompt()
        external = prompt["text"]
        system = prompt["system_prompt"]
        assert "seguro de vida" in external.lower()
        assert "porcentaje" in external.lower()
        for technical in ("analyses", "person_id", "risk_flags", "json", "profile_brief"):
            assert technical not in external.lower()
        assert "analyses" in system
        assert "person_id" in system
        assert "profile_brief" in system
        assert "risk_flags" in system
        assert external in system
        assert len(prompt["hash"]) == 64
    finally:
        service.shutdown()


def test_build_profile_context_flattens_and_limits_size():
    profile = {
        "id": "db-1",
        "person_id": "p-1",
        "full_name": "Ada Lovelace",
        "headline": "CTO & Founder",
        "about": "x" * 5000,
        "job_title": "CTO",
        "company_name": "Analytical Engines",
        "company_domain": "analytical.example",
        "location": "Bogotá, Colombia",
        "country_code": "co",
        "connections": 900,
        "experience": [
            {"work": [{"title": "CTO", "company": "Analytical", "startDate": "2020-01-01", "endDate": None}]}
        ],
        "education": [{"school": "UdeA", "degreeName": "Ingeniería"}],
        "skills": [{"name": "Python"}],
        "source_updated_at": "2026-11-30T12:00:00+00:00",
        "raw": {
            "companyIndustry": "Software Development",
            "companyEmployeeCount": 40,
            "seniority": "cxo",
            "firstPositionYear": 2012,
            "inferredSalary": "high",
            "updatedAt": "2026-11-30T12:00:00+00:00",
            "groups": ["ruido"] * 200,
        },
    }
    ctx = build_profile_context(profile, max_chars=20000)
    assert ctx["person_id"] == "p-1"
    assert ctx["company_industry"] == "Software Development"
    assert ctx["company_employee_count"] == 40
    assert ctx["first_position_year"] == 2012
    assert ctx["experience"] == [{"title": "CTO", "company": "Analytical", "start": "2020-01-01", "end": "Presente"}]
    assert "groups" not in ctx

    small = build_profile_context(profile, max_chars=2000)
    serialized = json.dumps(small, ensure_ascii=False, separators=(",", ":"))
    assert len(serialized) <= 2000
    assert small["person_id"] == "p-1"


def test_parse_analyses_accepts_fences_clamps_and_ignores_unknown():
    content = """```json
    {"analyses": [
      {"person_id": "p1", "probability": 130, "profile_brief": "Brief", "reason": "Motivo",
       "factors": [{"label": "Cargo", "impact": "POSITIVE", "detail": "CEO"}], "risk_flags": ["x"]},
      {"person_id": "p2", "probability": "48", "reason": "Otro motivo",
       "factors": [{"label": "Empresa", "impact": "raro", "detail": "Pequeña"}]},
      {"person_id": "desconocido", "probability": 90, "reason": "No pedido"}
    ]}
    ```"""
    parsed = parse_analyses(content, {"p1", "p2"})
    assert set(parsed) == {"p1", "p2"}
    assert parsed["p1"]["probability"] == 100
    assert parsed["p1"]["factors"][0]["impact"] == "positive"
    assert parsed["p2"]["probability"] == 48
    assert parsed["p2"]["factors"][0]["impact"] == "neutral"
    assert parsed["p1"]["raw"]["person_id"] == "p1"


def test_parse_analyses_raises_on_invalid_json():
    with pytest.raises(ValueError):
        parse_analyses("no es json", {"p1"})


def test_band_for_thresholds():
    assert band_for(75) == "alta"
    assert band_for(74) == "media"
    assert band_for(45) == "media"
    assert band_for(44) == "baja"


# ---------------------------------------------------------------------------
# AIService con dobles
# ---------------------------------------------------------------------------
def make_profile(index: int):
    pid = f"P-{index:02d}"
    return {
        "id": f"00000000-0000-0000-0000-{index:012d}",
        "person_id": pid,
        "full_name": f"Persona {index}",
        "headline": "Headline",
        "about": "Acerca de",
        "job_title": "CTO",
        "company_name": "Acme",
        "company_domain": "acme.com",
        "location": "Bogotá, Colombia",
        "country_code": "co",
        "experience": [{"title": "CTO", "company": "Acme", "start": "2020-01-01", "end": "Presente"}],
        "education": [],
        "skills": [],
        "connections": 500,
        "source_updated_at": None,
        "raw": {"personId": pid, "fullName": f"Persona {index}", "seniority": "cxo"},
    }


class FakeRepoAI:
    def __init__(self, profiles):
        self.profiles = [dict(p) for p in profiles]
        self.analyses = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def list_profiles_for_ai(self, prompt_hash, *, profile_ids=None, search_id=None, force=False, limit=None):
        rows = []
        for profile in self.profiles:
            if search_id and profile.get("search_id") != search_id:
                continue
            if profile_ids and profile["id"] not in profile_ids:
                continue
            existing = self.analyses.get(profile["id"])
            if not force and existing and existing.get("status") == "completed" and existing.get("prompt_hash") == prompt_hash:
                continue
            rows.append(dict(profile))
        if limit is not None:
            rows = rows[:limit]
        return rows

    def upsert_ai_analysis(self, row):
        self.analyses[row["profile_id"]] = dict(row)
        return dict(row)

    def get_ai_stats(self, prompt_hash):
        values = list(self.analyses.values())
        return {
            "total_profiles": len(self.profiles),
            "analyzed_any": sum(1 for a in values if a.get("status") == "completed"),
            "analyzed_current": sum(
                1 for a in values if a.get("status") == "completed" and a.get("prompt_hash") == prompt_hash
            ),
            "failed_count": sum(1 for a in values if a.get("status") == "failed"),
            "total_ai_cost_usd": round(sum(float(a.get("cost_usd") or 0) for a in values), 6),
        }

    def get_profile_analysis(self, profile_id):
        return self.analyses.get(profile_id)

    def list_ai_analyses(self, *, q="", band="", page=1, page_size=25):
        rows = []
        for profile in self.profiles:
            analysis = self.analyses.get(profile["id"])
            if not analysis or analysis.get("status") != "completed":
                continue
            if q and q.lower() not in (profile.get("full_name") or "").lower():
                continue
            if band and analysis.get("band") != band:
                continue
            rows.append({**profile, **analysis, "profile_id": profile["id"]})
        rows.sort(key=lambda r: (-(r.get("probability") or 0)))
        total = len(rows)
        start = (page - 1) * page_size
        return rows[start : start + page_size], total


class FakeOpenRouter:
    def __init__(self, *, omit_first_once=False, cost=0.002, fail_with=None):
        self.calls = []
        self.omit_first_once = omit_first_once
        self.cost = cost
        self.fail_with = fail_with

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def chat_completion(self, messages, *, max_tokens, temperature=0.1):
        self.calls.append({"messages": messages, "max_tokens": max_tokens, "temperature": temperature})
        if self.fail_with:
            raise self.fail_with
        content = messages[-1]["content"]
        payload = json.loads(content[content.find("{") :])
        profiles = payload["profiles"]
        ids = [str(p["person_id"]) for p in profiles]
        if self.omit_first_once and ids:
            ids = ids[1:]
            self.omit_first_once = False
        analyses = []
        for idx, pid in enumerate(ids):
            analyses.append(
                {
                    "person_id": pid,
                    "probability": 82 if idx % 2 == 0 else 50,
                    "profile_brief": f"Contexto de {pid}",
                    "reason": f"Motivo de {pid}",
                    "factors": [{"label": "Cargo", "impact": "positive", "detail": "Alto cargo"}],
                    "risk_flags": [],
                }
            )
        return {
            "content": json.dumps({"analyses": analyses}),
            "model": "fake-deepseek",
            "usage": {
                "prompt_tokens": 100 * len(profiles),
                "completion_tokens": 30 * len(profiles),
                "total_tokens": 130 * len(profiles),
                "cost_usd": self.cost,
            },
            "raw": {},
        }


def make_ai_service(tmp_path, profiles, client, *, batch_size=2, max_profiles=10):
    prompt = tmp_path / "prompt.md"
    if not prompt.exists():
        prompt.write_text("Analiza seguros de vida. Devuelve JSON.", encoding="utf-8")
    settings = replace(
        base_settings,
        openrouter_api_key="or-test",
        openrouter_model="deepseek/deepseek-v4.1-flash",
        ai_prompt_path=str(prompt),
        ai_batch_size=batch_size,
        ai_max_profiles_per_run=max_profiles,
        ai_max_output_tokens=1200,
        ai_max_profile_chars=8000,
    )
    repo = FakeRepoAI(profiles)
    service = AIService(settings, repo_factory=lambda: repo, client_factory=lambda: client)
    return service, repo, settings, prompt


def wait_job(service, job_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = service.get_job(job_id)
        if job and job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError("El job de IA no terminó a tiempo")


def test_ai_service_bulk_analysis_batches_and_costs(tmp_path):
    profiles = [make_profile(i) for i in range(1, 6)]
    client = FakeOpenRouter()
    service, repo, settings, prompt = make_ai_service(tmp_path, profiles, client)
    try:
        status = service.get_status()
        assert status["pending_count"] == 5
        assert status["to_analyze_count"] == 5
        assert status["estimated_cost_usd"] > 0
        assert status["configured"] is True

        job = service.start_analysis()
        assert job["total"] == 5
        final = wait_job(service, job["id"])
        assert final["status"] == "completed"
        assert final["analyzed"] == 5
        assert final["failed"] == 0
        assert final["cost_usd"] == pytest.approx(0.006)
        assert len(client.calls) == 3  # lotes de 2, 2 y 1
        assert all(call["max_tokens"] <= 1200 for call in client.calls)
        assert len(repo.analyses) == 5
        for stored in repo.analyses.values():
            assert stored["status"] == "completed"
            assert stored["probability"] in {82, 50}
            assert stored["band"] == band_for(stored["probability"])
            assert stored["reason"].startswith("Motivo de P-")
            assert stored["prompt_hash"] == status["prompt_hash"]
            assert stored["cost_usd"] > 0

        status2 = service.get_status()
        assert status2["pending_count"] == 0
        assert status2["analyzed_count"] == 5
        with pytest.raises(FilterError):
            service.start_analysis()

        # Cambiar el prompt deja los perfiles pendientes de nuevo
        prompt.write_text("Nuevo prompt de seguros de vida.", encoding="utf-8")
        status3 = service.get_status()
        assert status3["pending_count"] == 5
        assert status3["analyzed_any_count"] == 5
    finally:
        service.shutdown()


def test_ai_service_retries_only_missing_profiles(tmp_path):
    profiles = [make_profile(i) for i in range(1, 4)]
    client = FakeOpenRouter(omit_first_once=True)
    service, repo, _, _ = make_ai_service(tmp_path, profiles, client, batch_size=3)
    try:
        job = service.start_analysis()
        final = wait_job(service, job["id"])
        assert final["status"] == "completed"
        assert final["analyzed"] == 3
        assert final["failed"] == 0
        assert len(client.calls) == 2  # lote inicial + reintento solo por el faltante
        retry_payload = client.calls[1]["messages"][-1]["content"]
        assert retry_payload.count('"person_id"') == 1
        assert len(repo.analyses) == 3
        assert all(a["status"] == "completed" for a in repo.analyses.values())
    finally:
        service.shutdown()


def test_ai_service_splits_batch_when_json_is_invalid_or_truncated(tmp_path):
    class InvalidForBatches(FakeOpenRouter):
        def chat_completion(self, messages, *, max_tokens, temperature=0.1):
            content = messages[-1]["content"]
            payload = json.loads(content[content.find("{") :])
            if len(payload["profiles"]) > 1:
                self.calls.append({"messages": messages, "max_tokens": max_tokens, "temperature": temperature})
                return {
                    "content": "{\"analyses\": [{\"person_id\": \"P-01\", \"probability\": 70, \"reason\": \"cort",
                    "finish_reason": "length",
                    "model": "fake",
                    "usage": {"prompt_tokens": 50, "completion_tokens": 40, "total_tokens": 90, "cost_usd": 0.001},
                    "raw": {},
                }
            return super().chat_completion(messages, max_tokens=max_tokens, temperature=temperature)

    profiles = [make_profile(1), make_profile(2)]
    client = InvalidForBatches()
    service, repo, _, _ = make_ai_service(tmp_path, profiles, client, batch_size=2)
    try:
        job = service.start_analysis()
        final = wait_job(service, job["id"])
        assert final["status"] == "completed"
        assert final["analyzed"] == 2
        assert final["failed"] == 0
        assert len(client.calls) == 3  # lote inválido + dos intentos individuales
        assert all(a["status"] == "completed" for a in repo.analyses.values())
    finally:
        service.shutdown()


def test_ai_service_marks_failed_job_on_provider_error(tmp_path):
    profiles = [make_profile(1)]
    client = FakeOpenRouter(fail_with=ProviderError("OpenRouter [401]: API key inválida"))
    service, repo, _, _ = make_ai_service(tmp_path, profiles, client)
    try:
        job = service.start_analysis()
        final = wait_job(service, job["id"])
        assert final["status"] == "failed"
        assert "401" in final["error"]
        assert repo.analyses == {}
    finally:
        service.shutdown()


def test_ai_service_can_restrict_analysis_to_one_search(tmp_path):
    profiles = [make_profile(1), make_profile(2)]
    sid_a = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    sid_b = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
    profiles[0]["search_id"] = sid_a
    profiles[1]["search_id"] = sid_b
    client = FakeOpenRouter()
    service, repo, _, _ = make_ai_service(tmp_path, profiles, client)
    try:
        job = service.start_analysis(search_id=sid_a)
        final = wait_job(service, job["id"])
        assert final["status"] == "completed"
        assert final["analyzed"] == 1
        assert set(repo.analyses) == {profiles[0]["id"]}
        assert len(client.calls) == 1
    finally:
        service.shutdown()


def test_ai_service_explicit_profile_ids_and_force(tmp_path):
    profiles = [make_profile(1), make_profile(2)]
    client = FakeOpenRouter()
    service, repo, _, _ = make_ai_service(tmp_path, profiles, client)
    try:
        id_one = profiles[0]["id"]
        job = service.start_analysis(profile_ids=[id_one])
        final = wait_job(service, job["id"])
        assert final["analyzed"] == 1
        assert set(repo.analyses) == {id_one}

        with pytest.raises(FilterError):
            service.start_analysis(profile_ids=[id_one])  # ya analizado

        job2 = service.start_analysis(profile_ids=[id_one], force=True)
        final2 = wait_job(service, job2["id"])
        assert final2["analyzed"] == 1
        assert len(client.calls) == 2
    finally:
        service.shutdown()
