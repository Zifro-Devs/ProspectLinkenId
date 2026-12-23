from __future__ import annotations

import time
from dataclasses import replace

import pytest

from app.config import settings as base_settings
from app.errors import FilterError
from app.filters import EstimateRequest, Filters, SearchRequest
from app.service import SearchService

TEST_SETTINGS = replace(
    base_settings,
    apify_token="apify-test",
    app_password="",
    auth_secret="",
    database_url="postgresql://prospecta:test@127.0.0.1:5432/prospecta_test",
    max_requested_count=10000,
    profile_price_per_1000_usd=6.0,
    default_execution_mode="run",
    run_timeout_seconds=30,
    poll_interval_seconds=0.01,
    cost_settle_attempts=0,
    cost_settle_seconds=0.0,
)


class FakeRepo:
    def __init__(self, *, datasets=None, person_ids=None, existing_ids=None, existing_urls=None):
        self.datasets = datasets or []
        self.person_ids = person_ids or []
        self.existing_ids = set(existing_ids or [])
        self.existing_urls = set(existing_urls or [])
        self.searches = {}
        self.inserted_profiles = []
        self.registered_datasets = []
        self.insert_search_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def ping(self):
        return None

    def insert_search(self, row):
        self.insert_search_calls += 1
        self.searches[row["id"]] = dict(row)
        return dict(row)

    def update_search(self, search_id, patch):
        self.searches[search_id].update(patch)
        return dict(self.searches[search_id])

    def get_search(self, search_id):
        row = self.searches.get(search_id)
        return dict(row) if row else None

    def register_dataset(self, search_id, dataset_id):
        self.registered_datasets.append((search_id, dataset_id))

    def list_search_datasets(self, search_id=None, limit=5000):
        return [{"dataset_id": d, "search_id": "s-old", "created_at": "2026-01-01T00:00:00+00:00"} for d in self.datasets]

    def get_all_dataset_ids(self, limit=5000):
        return list(self.datasets)

    def get_all_person_ids(self, limit=10000):
        return list(self.person_ids)

    def find_existing_keys(self, person_ids, profile_urls):
        return set(self.existing_ids), set(self.existing_urls)

    def insert_profiles(self, rows):
        self.inserted_profiles.extend(rows)
        return len(rows), 0

    def get_stats(self):
        return {"profiles_count": len(self.inserted_profiles)}


class FakeApify:
    def __init__(self, *, instant_response=None, run_final=None, dataset_items=None, account=None):
        self.instant_response = instant_response or {"items": [], "summary": {"costUsd": 0.0}}
        self.run_final = run_final or {
            "id": "run-1",
            "status": "SUCCEEDED",
            "defaultDatasetId": "ds-1",
            "usageTotalUsd": 0.03,
        }
        self.dataset_items = dataset_items or []
        self.account = account or {"username": "demo", "plan": "Starter", "credit_usd": 10.0, "credit_label": "Crédito disponible"}
        self.instant_payloads = []
        self.count_payloads = []
        self.run_inputs = []
        self.dataset_calls = []
        self.get_run_responses = []
        self.get_run_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def close(self):
        return None

    def instant_search(self, actor_input):
        self.instant_payloads.append(actor_input)
        return {
            "items": self.instant_response.get("items", []),
            "summary": self.instant_response.get("summary", {}),
        }

    def instant_count(self, actor_input):
        self.count_payloads.append(actor_input)
        return {"items": [{"count": 1234}], "summary": {"total": 1234, "costUsd": 0}}

    def start_run(self, actor_input):
        self.run_inputs.append(actor_input)
        return {
            "id": self.run_final.get("id", "run-1"),
            "status": "READY",
            "defaultDatasetId": self.run_final.get("defaultDatasetId", "ds-1"),
        }

    def wait_for_run(self, run_id, *, timeout_seconds, poll_interval_seconds, on_update=None):
        if on_update:
            on_update(self.run_final)
        return self.run_final

    def get_run(self, run_id):
        self.get_run_calls += 1
        if self.get_run_responses:
            return self.get_run_responses.pop(0)
        return self.run_final

    def get_dataset_items(self, dataset_id, page_size=1000):
        self.dataset_calls.append(dataset_id)
        return self.dataset_items

    def get_account(self):
        return self.account


def person_item(person_id: str, name: str, **extra):
    item = {
        "personId": person_id,
        "fullName": name,
        "headline": f"{name} headline",
        "jobTitle": "CTO",
        "companyName": "Acme",
        "profileUrl": f"https://www.linkedin.com/in/{person_id}",
        "experience": [{"title": "CTO", "companyName": "Acme"}],
    }
    item.update(extra)
    return item


def make_service(repo: FakeRepo, apify: FakeApify):
    return SearchService(TEST_SETTINGS, repo_factory=lambda: repo, apify_factory=lambda: apify, max_workers=1)


def test_estimate_reports_cost_exclusions_and_instant_cap():
    repo = FakeRepo(datasets=["ds-1", "ds-2"], person_ids=["p1", "p2", "p3"])
    apify = FakeApify()
    service = make_service(repo, apify)
    try:
        est = service.estimate(
            EstimateRequest(filters=Filters(title_keywords=["CEO"], countries=["co"]), requested_count=30, execution_mode="run")
        )
        assert est["estimated_cost_usd"] == 0.18
        assert est["price_per_profile_usd"] == 0.006
        assert est["exclusions"]["datasets"] == 2
        assert est["exclusions"]["person_ids"] == 3
        assert est["errors"] == []
        assert est["actor_input_preview"]["excludeDatasets"] == ["<2 dataset_id(s) guardados>"]
        assert est["actor_input_preview"]["excludePersonIds"] == ["<3 person_id(s) guardados>"]
        assert est["actor_input_preview"]["profileDetail"] == "profile"
        assert est["actor_input_preview"]["compact"] is False

        est_instant = service.estimate(
            EstimateRequest(filters=Filters(title_keywords=["CEO"]), requested_count=30, execution_mode="instant")
        )
        assert any("máximo de 25" in e for e in est_instant["errors"])
        assert est_instant["exclusions"]["datasets"] == 0

        est_instant_ok = service.estimate(
            EstimateRequest(filters=Filters(title_keywords=["CEO"]), requested_count=25, execution_mode="instant")
        )
        assert est_instant_ok["errors"] == []
    finally:
        service.shutdown()


def test_requested_count_is_capped_by_settings():
    repo = FakeRepo()
    service = SearchService(
        replace(TEST_SETTINGS, max_requested_count=25),
        repo_factory=lambda: repo,
        apify_factory=lambda: FakeApify(),
        max_workers=1,
    )
    try:
        est = service.estimate(
            EstimateRequest(filters=Filters(title_keywords=["CEO"]), requested_count=30, execution_mode="run")
        )
        assert any("máximo 25" in e for e in est["errors"])
        est_ok = service.estimate(
            EstimateRequest(filters=Filters(title_keywords=["CEO"]), requested_count=25, execution_mode="run")
        )
        assert est_ok["errors"] == []
        req = SearchRequest(
            filters=Filters(title_keywords=["CEO"]),
            requested_count=30,
            execution_mode="run",
            confirm_estimate=True,
        )
        with pytest.raises(FilterError) as exc:
            service.create_search(req)
        assert "máximo 25" in str(exc.value)
    finally:
        service.shutdown()


def test_estimate_invalid_filters_returns_errors_without_crashing():
    repo = FakeRepo()
    service = make_service(repo, FakeApify())
    try:
        est = service.estimate(EstimateRequest(filters=Filters(countries=["co"]), requested_count=30))
        assert any("Escribe un cargo" in e for e in est["errors"])
    finally:
        service.shutdown()


def test_create_search_requires_confirmation():
    repo = FakeRepo()
    apify = FakeApify()
    service = make_service(repo, apify)
    try:
        req = SearchRequest(filters=Filters(title_keywords=["CEO"]), requested_count=30, confirm_estimate=False)
        with pytest.raises(FilterError) as exc:
            service.create_search(req)
        assert "estimación" in str(exc.value).lower()
        assert repo.insert_search_calls == 0
        assert apify.run_inputs == []
    finally:
        service.shutdown()


def test_create_search_standard_run_uses_exclusions_and_completes():
    repo = FakeRepo(datasets=["ds-old"], person_ids=["p-old"])
    apify = FakeApify(dataset_items=[person_item("p-new", "Ada Lovelace")])
    service = make_service(repo, apify)
    try:
        req = SearchRequest(
            filters=Filters(title_keywords=["CEO"], countries=["co"]),
            requested_count=1,
            execution_mode="run",
            confirm_estimate=True,
        )
        row = service.create_search(req)
        search_id = row["id"]
        assert row["status"] == "pending"
        deadline = time.time() + 3
        while time.time() < deadline:
            current = repo.get_search(search_id)
            if current["status"] in {"completed", "failed"}:
                break
            time.sleep(0.02)
        current = repo.get_search(search_id)
        assert current["status"] == "completed"
        assert len(apify.run_inputs) == 1
        sent = apify.run_inputs[0]
        assert sent["mode"] == "people"
        assert sent["profileDetail"] == "profile"
        assert sent["compact"] is False
        assert sent["maxResults"] == 1
        assert sent["excludeDatasets"] == ["ds-old"]
        assert sent["excludePersonIds"] == ["p-old"]
        assert current["delivered_count"] == 1
        assert current["returned_count"] == 1
        assert current["cost_usd"] == 0.03
        assert current["apify_run_id"] == "run-1"
        assert current["apify_dataset_id"] == "ds-1"
        assert repo.registered_datasets == [(search_id, "ds-1")]
        assert repo.inserted_profiles[0]["person_id"] == "p-new"
        assert current["summary"]["exclusions_applied"] == {"datasets": 1, "person_ids": 1}
    finally:
        service.shutdown()


def test_create_search_instant_mode_uses_local_exclude_person_ids_and_dedupes():
    repo = FakeRepo(datasets=["ds-old"], person_ids=["p1"], existing_ids={"p1"})
    instant_items = [
        person_item("p1", "Existing"),
        person_item("p2", "New One"),
        person_item("p3", "New Two"),
        {"_status": "skipped_must_have", "_note": "5 skipped"},
    ]
    apify = FakeApify(instant_response={"items": instant_items, "summary": {"costUsd": 0.012, "delivered": 2}})
    service = make_service(repo, apify)
    try:
        req = SearchRequest(
            filters=Filters(title_keywords=["CEO"]),
            requested_count=3,
            execution_mode="instant",
            confirm_estimate=True,
        )
        row = service.create_search(req)
        search_id = row["id"]
        deadline = time.time() + 3
        while time.time() < deadline:
            current = repo.get_search(search_id)
            if current["status"] in {"completed", "failed"}:
                break
            time.sleep(0.02)
        current = repo.get_search(search_id)
        assert current["status"] == "completed"
        sent = apify.instant_payloads[0]
        assert "excludeDatasets" not in sent
        assert sent["excludePersonIds"] == ["p1"]
        assert current["returned_count"] == 3
        assert current["delivered_count"] == 2
        assert current["skipped_count"] == 2  # 1 duplicado + 1 nota
        assert current["cost_usd"] == 0.012
        assert [r["person_id"] for r in repo.inserted_profiles] == ["p2", "p3"]
        assert current["summary"]["skipped_existing"] == 1
        assert current["summary"]["skipped_notes"] == 1
        assert repo.registered_datasets == []
    finally:
        service.shutdown()


def test_settle_run_cost_waits_for_async_pay_per_event_billing():
    repo = FakeRepo()
    pricing = {
        "pricingModel": "PAY_PER_EVENT",
        "pricingPerEvent": {
            "actorChargeEvents": {
                "apify-actor-start": {"eventPriceUsd": 0.0002},
                "person-row": {"eventPriceUsd": 0.002},
                "person-row-profile": {"eventPriceUsd": 0.006},
            }
        },
    }
    stale_run = {
        "id": "run-1",
        "status": "SUCCEEDED",
        "defaultDatasetId": "ds-1",
        "usageTotalUsd": 0.0002,
        "chargedEventCounts": {"apify-actor-start": 1, "person-row": 1, "person-row-profile": 0},
        "pricingInfo": pricing,
    }
    settled_run = {
        "id": "run-1",
        "status": "SUCCEEDED",
        "defaultDatasetId": "ds-1",
        "usageTotalUsd": 0.0602,
        "chargedEventCounts": {"apify-actor-start": 1, "person-row": 1, "person-row-profile": 0},
        "pricingInfo": pricing,
    }
    apify = FakeApify(run_final=stale_run, dataset_items=[person_item("p-new", "Ada Lovelace")])
    apify.get_run_responses = [settled_run]
    settings = replace(TEST_SETTINGS, cost_settle_attempts=3, cost_settle_seconds=0.0)
    service = SearchService(settings, repo_factory=lambda: repo, apify_factory=lambda: apify, max_workers=1)
    try:
        req = SearchRequest(
            filters=Filters(title_keywords=["CEO"]),
            requested_count=1,
            execution_mode="run",
            confirm_estimate=True,
        )
        row = service.create_search(req)
        search_id = row["id"]
        deadline = time.time() + 3
        while time.time() < deadline:
            current = repo.get_search(search_id)
            if current["status"] in {"completed", "failed"}:
                break
            time.sleep(0.02)
        current = repo.get_search(search_id)
        assert current["status"] == "completed"
        assert apify.get_run_calls >= 1
        assert current["cost_usd"] == 0.0602
        assert current["summary"]["apify"]["usageTotalUsd"] == 0.0602
    finally:
        service.shutdown()


def test_sync_search_costs_updates_previous_search():
    repo = FakeRepo()
    repo.searches["s-1"] = {
        "id": "s-1",
        "status": "completed",
        "cost_usd": 0.0002,
        "apify_run_id": "run-1",
        "summary": {"apify": {"usageTotalUsd": 0.0002}},
    }
    repo.list_searches = lambda limit=100: [dict(repo.searches["s-1"])]
    apify = FakeApify()
    apify.run_final = {
        "id": "run-1",
        "status": "SUCCEEDED",
        "usageTotalUsd": 0.0602,
        "chargedEventCounts": {"apify-actor-start": 1, "person-row-profile": 10},
    }
    service = make_service(repo, apify)
    try:
        result = service.sync_search_costs()
        assert result["checked"] == 1
        assert result["updated"] == 1
        assert repo.searches["s-1"]["cost_usd"] == 0.0602
        assert repo.searches["s-1"]["summary"]["apify"]["usageTotalUsd"] == 0.0602
    finally:
        service.shutdown()


def test_instant_mode_rejects_more_than_cap():
    repo = FakeRepo()
    apify = FakeApify()
    service = make_service(repo, apify)
    try:
        req = SearchRequest(
            filters=Filters(title_keywords=["CEO"]),
            requested_count=30,
            execution_mode="instant",
            confirm_estimate=True,
        )
        with pytest.raises(FilterError) as exc:
            service.create_search(req)
        assert "25" in str(exc.value)
        assert apify.instant_payloads == []
    finally:
        service.shutdown()


def test_failed_run_is_recorded_with_cost_and_error():
    repo = FakeRepo()
    failed_run = {
        "id": "run-bad",
        "status": "FAILED",
        "statusMessage": "Boom",
        "exitCode": 1,
        "defaultDatasetId": "ds-bad",
        "usageTotalUsd": 0.001,
    }
    apify = FakeApify(run_final=failed_run)
    service = make_service(repo, apify)
    search_id = "11111111-1111-1111-1111-111111111111"
    repo.searches[search_id] = {"id": search_id, "status": "pending", "requested_count": 5, "summary": {}}
    service.execute_search(search_id, {"mode": "people", "maxResults": 5}, "run", 5)
    current = repo.get_search(search_id)
    assert current["status"] == "failed"
    assert "FAILED" in current["error"]
    assert "Boom" in current["error"]
    assert current["cost_usd"] == 0.001
    assert current["apify_run_id"] == "run-bad"
    assert current["apify_dataset_id"] == "ds-bad"
    assert repo.registered_datasets == [(search_id, "ds-bad")]
    assert repo.inserted_profiles == []


def test_count_preview_calls_instant_count():
    repo = FakeRepo()
    apify = FakeApify()
    service = make_service(repo, apify)
    try:
        result = service.count_preview(Filters(countries=["co"]))
        assert result["total"] == 1234
        assert result["cost_usd"] == 0
        assert apify.count_payloads[0]["mode"] == "count"
        assert apify.count_payloads[0]["countries"] == ["co"]
    finally:
        service.shutdown()


def test_get_status_reports_services():
    repo = FakeRepo()
    apify = FakeApify()
    service = make_service(repo, apify)
    try:
        status = service.get_status()
        assert status["apify"]["ok"] is True
        assert status["apify"]["username"] == "demo"
        assert status["apify"]["credit_usd"] == 10.0
        assert status["database"]["ok"] is True
        assert status["config"]["price_per_1000_usd"] == 6.0
    finally:
        service.shutdown()
