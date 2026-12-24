from __future__ import annotations

import os
import uuid

import psycopg
import pytest

from app.config import settings as loaded_settings  # noqa: F401  (carga .env)
from app.repository import Repository


def _dsn() -> str:
    dsn = os.getenv("TEST_DATABASE_URL", "").strip()
    if not dsn:
        pytest.skip("TEST_DATABASE_URL no está configurado (.env).")
    return dsn


@pytest.fixture()
def repo():
    dsn = _dsn()
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute("truncate table profiles, search_datasets, searches cascade")
        instance = Repository(dsn)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL de pruebas no disponible: {exc}")
    try:
        yield instance
    finally:
        instance.close()


def profile_row(person_id: str, name: str, *, title="CTO", company="Acme", location="Bogotá, Colombia", url=None, **extra):
    row = {
        "person_id": person_id,
        "profile_url": url or f"https://www.linkedin.com/in/{person_id}",
        "full_name": name,
        "headline": f"{name} · {title}",
        "about": f"Acerca de {name}",
        "job_title": title,
        "company_name": company,
        "company_domain": "acme.com",
        "location": location,
        "country_code": "co",
        "experience": [{"title": title, "companyName": company}],
        "education": [{"schoolName": "Universidad Demo"}],
        "skills": ["Python"],
        "connections": 500,
        "source_updated_at": "2026-11-30T12:00:00+00:00",
        "raw": {"personId": person_id, "fullName": name},
        "search_id": None,
    }
    row.update(extra)
    return row


def create_search(repo: Repository, **extra):
    row = {
        "id": str(uuid.uuid4()),
        "filters": {"title_keywords": ["CEO"]},
        "actor_input": {"mode": "people", "profileDetail": "profile", "compact": False, "maxResults": 30},
        "requested_count": 30,
        "estimated_cost_usd": 0.18,
        "status": "pending",
        "execution_mode": "run",
        "summary": {"mode": "run"},
    }
    row.update(extra)
    return repo.insert_search(row)


def test_search_lifecycle(repo: Repository):
    row = create_search(repo)
    stored = repo.get_search(row["id"])
    assert stored is not None
    assert isinstance(stored["id"], str)
    assert stored["status"] == "pending"
    assert stored["filters"] == {"title_keywords": ["CEO"]}
    assert stored["estimated_cost_usd"] == 0.18
    assert stored["requested_count"] == 30

    updated = repo.update_search(
        row["id"],
        {
            "status": "completed",
            "returned_count": 2,
            "delivered_count": 2,
            "skipped_count": 1,
            "cost_usd": 0.012,
            "summary": {"ok": True, "apify": {"costUsd": 0.012}},
            "completed_at": "2026-12-22T10:00:00+00:00",
        },
    )
    assert updated["status"] == "completed"
    assert updated["delivered_count"] == 2
    assert updated["cost_usd"] == 0.012
    assert updated["summary"] == {"ok": True, "apify": {"costUsd": 0.012}}
    assert updated["completed_at"].startswith("2026-12-22T10:00:00")
    assert repo.get_search("00000000-0000-0000-0000-000000000000") is None
    assert repo.get_search("no-es-uuid") is None

    second = create_search(repo, status="failed", error="boom")
    searches = repo.list_searches(limit=10)
    assert [s["id"] for s in searches] == [second["id"], row["id"]]


def test_register_dataset_dedupes_and_lists_by_search(repo: Repository):
    search_a = create_search(repo)
    search_b = create_search(repo)
    repo.register_dataset(search_a["id"], "ds-1")
    repo.register_dataset(search_a["id"], "ds-2")
    repo.register_dataset(search_a["id"], "ds-1")  # duplicado ignorado
    repo.register_dataset(search_b["id"], "ds-3")

    all_ids = repo.get_all_dataset_ids()
    assert set(all_ids) == {"ds-1", "ds-2", "ds-3"}
    assert len(all_ids) == 3

    datasets_a = repo.list_search_datasets(search_id=search_a["id"])
    assert {d["dataset_id"] for d in datasets_a} == {"ds-1", "ds-2"}
    assert all(d["search_id"] == search_a["id"] for d in datasets_a)


def test_insert_profiles_dedupes_by_person_id_and_profile_url(repo: Repository):
    inserted, skipped = repo.insert_profiles([profile_row("p1", "Ada"), profile_row("p2", "Grace")])
    assert (inserted, skipped) == (2, 0)

    batch = [
        profile_row("p1", "Ada duplicada"),
        profile_row("p2", "Grace duplicada"),
        profile_row("p3", "Linus"),
        profile_row("p3", "Linus repetido en lote"),
        profile_row("p4", "Clon con URL de Ada", url="https://www.linkedin.com/in/p1"),
    ]
    inserted, skipped = repo.insert_profiles(batch)
    assert inserted == 1
    assert skipped == 4
    assert repo.get_profile_stats_count() == 3

    ids, urls = repo.find_existing_keys(["p1", "p3", "p9"], ["https://www.linkedin.com/in/p2", "https://www.linkedin.com/in/nope"])
    assert ids == {"p1", "p2", "p3"}
    assert urls == {
        "https://www.linkedin.com/in/p1",
        "https://www.linkedin.com/in/p2",
        "https://www.linkedin.com/in/p3",
    }

    assert repo.get_all_person_ids() == ["p3", "p1", "p2"] or set(repo.get_all_person_ids()) == {"p1", "p2", "p3"}


def test_profile_jsonb_fields_and_detail(repo: Repository):
    search = create_search(repo)
    row = profile_row(
        "p1",
        "Ada Lovelace",
        search_id=search["id"],
        raw={"personId": "p1", "fullName": "Ada Lovelace", "customField": [1, 2, 3]},
    )
    inserted, _ = repo.insert_profiles([row])
    assert inserted == 1

    rows, total = repo.list_profiles()
    assert total == 1
    listed = rows[0]
    assert isinstance(listed["id"], str)
    assert listed["person_id"] == "p1"
    assert listed["experience"] == [{"title": "CTO", "companyName": "Acme"}]
    assert listed["education"] == [{"schoolName": "Universidad Demo"}]
    assert listed["skills"] == ["Python"]
    assert listed["search_id"] == search["id"]
    assert listed["source_updated_at"].startswith("2026-11-30T12:00:00")
    assert "raw" not in listed

    detail = repo.get_profile(listed["id"])
    assert detail["raw"]["customField"] == [1, 2, 3]
    assert repo.get_profile("no-es-uuid") is None


def test_list_profiles_filters_sort_and_pagination(repo: Repository):
    repo.insert_profiles(
        [
            profile_row("p1", "Ana", title="CTO", location="Bogotá, Colombia"),
            profile_row("p2", "Bruno", title="Software Engineer", location="Medellín, Colombia"),
            profile_row("p3", "Carla", title="CTO", location="Madrid, España"),
        ]
    )

    rows, total = repo.list_profiles(q="ana")
    assert total == 1 and rows[0]["full_name"] == "Ana"

    rows, total = repo.list_profiles(job_title="cto")
    assert total == 2 and {r["full_name"] for r in rows} == {"Ana", "Carla"}

    rows, total = repo.list_profiles(location="colombia")
    assert total == 2 and {r["full_name"] for r in rows} == {"Ana", "Bruno"}

    page1, total = repo.list_profiles(sort="name", order="asc", page=1, page_size=2)
    assert total == 3
    assert [r["full_name"] for r in page1] == ["Ana", "Bruno"]
    page2, total = repo.list_profiles(sort="name", order="asc", page=2, page_size=2)
    assert total == 3
    assert [r["full_name"] for r in page2] == ["Carla"]

    # Caracteres especiales de ILIKE se escapan
    rows, total = repo.list_profiles(q="%")
    assert total == 0
    rows, total = repo.list_profiles(q="a_o")
    assert total == 0


def test_profile_contacted_state_persists(repo: Repository):
    repo.insert_profiles([profile_row("p1", "Ana", search_id=None)])
    rows, _ = repo.list_profiles()
    profile_id = rows[0]["id"]
    assert rows[0]["contacted_at"] is None

    updated = repo.set_profile_contacted(profile_id, True)
    assert updated["contacted_at"] is not None
    assert repo.get_profile(profile_id)["contacted_at"] is not None
    listed, _ = repo.list_results()
    assert listed[0]["contacted_at"] == repo.get_profile(profile_id)["contacted_at"]

    unset = repo.set_profile_contacted(profile_id, False)
    assert unset["contacted_at"] is None
    assert repo.get_profile(profile_id)["contacted_at"] is None


def test_export_iterator_and_stats(repo: Repository):
    search = create_search(repo, status="completed", returned_count=3, delivered_count=3, cost_usd=0.018)
    repo.register_dataset(search["id"], "ds-1")
    repo.update_search(search["id"], {"completed_at": "2026-12-22T10:00:00+00:00"})
    repo.insert_profiles(
        [
            profile_row("p1", "Ana", location="Bogotá, Colombia"),
            profile_row("p2", "Bruno", location="Medellín, Colombia"),
            profile_row("p3", "Carla", location="Madrid, España"),
        ]
    )

    exported = list(repo.iter_profiles_for_export(location="Madrid"))
    assert [r["full_name"] for r in exported] == ["Carla"]
    assert len(list(repo.iter_profiles_for_export())) == 3

    stats = repo.get_stats()
    assert stats["profiles_count"] == 3
    assert stats["searches_count"] == 1
    assert stats["completed_searches"] == 1
    assert stats["failed_searches"] == 0
    assert stats["delivered_total"] == 3
    assert stats["requested_total"] == 30
    assert stats["cost_total_usd"] == 0.018
    assert stats["estimated_cost_total_usd"] == 0.18
    assert stats["datasets_count"] == 1


def test_ai_analyses_pending_upsert_list_and_stats(repo: Repository):
    repo.insert_profiles(
        [
            profile_row("p1", "Ana", title="CEO"),
            profile_row("p2", "Bruno", title="CTO"),
            profile_row("p3", "Carla", title="Founder"),
        ]
    )
    rows, _ = repo.list_profiles(sort="name", order="asc")
    by_name = {r["full_name"]: r for r in rows}
    ana_id = by_name["Ana"]["id"]
    bruno_id = by_name["Bruno"]["id"]
    carla_id = by_name["Carla"]["id"]

    pending = repo.list_profiles_for_ai("hash-1")
    assert len(pending) == 3
    assert all("raw" in row for row in pending)

    stored = repo.upsert_ai_analysis(
        {
            "profile_id": ana_id,
            "status": "completed",
            "probability": 82,
            "band": "alta",
            "profile_brief": "CEO de Acme.",
            "reason": "Alto cargo y empresa consolidada.",
            "factors": [{"label": "Cargo", "impact": "positive", "detail": "CEO"}],
            "risk_flags": ["Empresa pequeña"],
            "model": "deepseek/deepseek-v4.1-flash",
            "prompt_hash": "hash-1",
            "error": None,
            "input_tokens": 500,
            "output_tokens": 120,
            "cost_usd": 0.0012,
            "raw_response": {"probability": 82},
            "analyzed_at": "2026-12-22T12:00:00+00:00",
        }
    )
    assert stored["probability"] == 82
    assert stored["band"] == "alta"
    assert stored["factors"] == [{"label": "Cargo", "impact": "positive", "detail": "CEO"}]
    assert stored["analyzed_at"].startswith("2026-12-22T12:00:00")

    repo.upsert_ai_analysis(
        {
            "profile_id": bruno_id,
            "status": "failed",
            "probability": None,
            "band": None,
            "reason": None,
            "factors": [],
            "risk_flags": [],
            "model": "deepseek/deepseek-v4.1-flash",
            "prompt_hash": "hash-1",
            "error": "Sin respuesta",
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "raw_response": None,
        }
    )

    # Pendientes con hash-1: fallido (Bruno) y no analizado (Carla)
    pending_hash1 = repo.list_profiles_for_ai("hash-1")
    assert {row["person_id"] for row in pending_hash1} == {"p2", "p3"}
    # Cambiar el prompt deja a Ana pendiente otra vez
    assert {row["person_id"] for row in repo.list_profiles_for_ai("hash-2")} == {"p1", "p2", "p3"}
    # force y filtros
    assert len(repo.list_profiles_for_ai("hash-1", force=True)) == 3
    assert [row["person_id"] for row in repo.list_profiles_for_ai("hash-1", profile_ids=[ana_id], force=True)] == ["p1"]
    assert len(repo.list_profiles_for_ai("hash-1", force=True, limit=1)) == 1

    reloaded = repo.get_profile_analysis(ana_id)
    assert reloaded["reason"] == "Alto cargo y empresa consolidada."
    assert reloaded["risk_flags"] == ["Empresa pequeña"]
    assert repo.get_profile_analysis(carla_id) is None

    listed, total = repo.list_ai_analyses()
    assert total == 1
    assert listed[0]["profile_id"] == ana_id
    assert listed[0]["full_name"] == "Ana"
    assert listed[0]["probability"] == 82
    assert listed[0]["reason"] == "Alto cargo y empresa consolidada."
    assert listed[0]["job_title"] == "CEO"
    assert listed[0]["band"] == "alta"

    assert repo.list_ai_analyses(band="alta")[1] == 1
    assert repo.list_ai_analyses(band="media")[1] == 0
    assert repo.list_ai_analyses(q="ana")[1] == 1
    assert repo.list_ai_analyses(q="zzz")[1] == 0

    stats = repo.get_ai_stats("hash-1")
    assert stats["total_profiles"] == 3
    assert stats["analyzed_any"] == 1
    assert stats["analyzed_current"] == 1
    assert stats["failed_count"] == 1
    assert stats["total_ai_cost_usd"] == 0.0012
    assert repo.get_ai_stats("hash-2")["analyzed_current"] == 0

    # Upsert sobre el mismo perfil actualiza, no duplica
    updated = repo.upsert_ai_analysis(
        {
            "profile_id": ana_id,
            "status": "completed",
            "probability": 60,
            "band": "media",
            "profile_brief": "Brief 2",
            "reason": "Motivo 2",
            "factors": [],
            "risk_flags": [],
            "model": "deepseek/deepseek-v4.1-flash",
            "prompt_hash": "hash-2",
            "input_tokens": 100,
            "output_tokens": 20,
            "cost_usd": 0.0004,
            "raw_response": {"ok": True},
        }
    )
    assert updated["probability"] == 60
    assert repo.list_ai_analyses()[1] == 1
    assert repo.list_ai_analyses(band="media")[1] == 1
    assert repo.get_ai_stats("hash-2")["analyzed_current"] == 1


def test_results_are_scoped_to_the_latest_search(repo: Repository):
    search_old = create_search(repo, status="completed", created_at="2026-12-22T10:00:00+00:00")
    search_new = create_search(repo, status="completed", created_at="2026-12-22T11:00:00+00:00")
    repo.insert_profiles(
        [
            profile_row("p-old", "Perfil Bogotá", location="Bogotá, Colombia", search_id=str(search_old["id"])),
            profile_row("p-new", "Perfil Medellín", location="Medellín, Colombia", search_id=str(search_new["id"])),
        ]
    )
    rows, _ = repo.list_profiles(sort="name", order="asc")
    med_id = next(r["id"] for r in rows if r["person_id"] == "p-new")
    repo.upsert_ai_analysis(
        {
            "profile_id": med_id,
            "status": "completed",
            "probability": 80,
            "band": "alta",
            "reason": "Motivo",
            "factors": [],
            "risk_flags": [],
            "model": "deepseek/deepseek-v4.1-flash",
            "prompt_hash": "h1",
        }
    )

    assert repo.get_latest_search_id() == str(search_new["id"])
    scoped, total = repo.list_results(search_id=str(search_new["id"]))
    assert total == 1
    assert [r["person_id"] for r in scoped] == ["p-new"]
    assert scoped[0]["probability"] == 80
    summary_new = repo.get_results_ai_summary(str(search_new["id"]))
    assert summary_new == {"total": 1, "with_ai": 1, "failed": 0, "pending": 0}
    summary_old = repo.get_results_ai_summary(str(search_old["id"]))
    assert summary_old == {"total": 1, "with_ai": 0, "failed": 0, "pending": 1}
    assert repo.get_results_ai_summary(None)["total"] == 2


def test_hide_search_hides_view_but_keeps_profiles_for_dedupe(repo: Repository):
    search = create_search(repo, status="completed")
    repo.insert_profiles([profile_row("p1", "Ana", search_id=str(search["id"]))])
    latest = repo.get_latest_search()
    assert latest["id"] == str(search["id"])
    assert latest["hidden_at"] is None

    hidden = repo.hide_search(str(search["id"]))
    assert hidden["id"] == str(search["id"])
    assert hidden["hidden_at"] is not None
    assert repo.get_latest_search()["hidden_at"] is not None
    # Los perfiles siguen guardados y disponibles para la deduplicación
    assert repo.get_profile_stats_count() == 1
    assert repo.get_all_person_ids() == ["p1"]
    ids, urls = repo.find_existing_keys(["p1"], ["https://www.linkedin.com/in/p1"])
    assert ids == {"p1"}


def test_list_results_joins_ai_and_orders_by_probability(repo: Repository):
    repo.insert_profiles(
        [
            profile_row("p1", "Ana", title="CEO"),
            profile_row("p2", "Bruno", title="CTO"),
            profile_row("p3", "Carla", title="Founder"),
        ]
    )
    rows, _ = repo.list_profiles(sort="name", order="asc")
    ids = {r["full_name"]: r["id"] for r in rows}

    repo.upsert_ai_analysis(
        {
            "profile_id": ids["Ana"],
            "status": "completed",
            "probability": 82,
            "band": "alta",
            "profile_brief": "Brief Ana",
            "reason": "Motivo Ana",
            "factors": [{"label": "Cargo", "impact": "positive", "detail": "CEO"}],
            "risk_flags": [],
            "model": "deepseek/deepseek-v4.1-flash",
            "prompt_hash": "h1",
            "cost_usd": 0.0005,
        }
    )
    repo.upsert_ai_analysis(
        {
            "profile_id": ids["Bruno"],
            "status": "completed",
            "probability": 50,
            "band": "media",
            "profile_brief": "Brief Bruno",
            "reason": "Motivo Bruno",
            "factors": [],
            "risk_flags": ["Dato faltante"],
            "model": "deepseek/deepseek-v4.1-flash",
            "prompt_hash": "h1",
            "cost_usd": 0.0005,
        }
    )

    results, total = repo.list_results()
    assert total == 3
    assert [r["full_name"] for r in results] == ["Ana", "Bruno", "Carla"]
    ana, bruno, carla = results
    assert ana["ai_status"] == "completed"
    assert ana["probability"] == 82 and ana["band"] == "alta"
    assert ana["reason"] == "Motivo Ana"
    assert ana["factors"][0]["label"] == "Cargo"
    assert ana["job_title"] == "CEO"
    assert "raw" not in ana
    assert bruno["probability"] == 50 and bruno["ai_status"] == "completed"
    assert carla["ai_status"] is None
    assert carla["probability"] is None
    assert carla["reason"] is None

    filtered, total_filtered = repo.list_results(q="bruno")
    assert total_filtered == 1 and filtered[0]["full_name"] == "Bruno"
    by_name, _ = repo.list_results(sort="name", order="asc")
    assert [r["full_name"] for r in by_name] == ["Ana", "Bruno", "Carla"]
    page, total_page = repo.list_results(page=2, page_size=2)
    assert total_page == 3 and [r["full_name"] for r in page] == ["Carla"]
