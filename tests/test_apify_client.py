from __future__ import annotations

import httpx
import pytest

from app.apify_client import ApifyClient, extract_instant_cost, extract_run_cost
from app.errors import ProviderError


def make_client(handler, sleeps=None):
    sleeps = sleeps if sleeps is not None else []
    transport = httpx.MockTransport(handler)
    client = ApifyClient(
        token="apify-test-token",
        api_base="https://api.apify.com",
        instant_url="https://b2bsearch--people-database-search.apify.actor/",
        actor_slug="b2bsearch~people-database-search",
        transport=transport,
        sleep=lambda s: sleeps.append(s),
    )
    return client, sleeps


def test_instant_search_posts_expected_payload_and_bearer():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = request.read().decode()
        return httpx.Response(
            200,
            json={
                "items": [{"personId": "p1", "fullName": "Ada"}],
                "summary": {"requested": 30, "delivered": 1, "costUsd": 0.006},
            },
        )

    client, _ = make_client(handler)
    payload = {"mode": "people", "profileDetail": "profile", "compact": False, "maxResults": 30, "titleKeywords": ["CEO"]}
    response = client.instant_search(payload)
    assert captured["method"] == "POST"
    assert captured["url"] == "https://b2bsearch--people-database-search.apify.actor/"
    assert captured["auth"] == "Bearer apify-test-token"
    assert '"compact":false' in captured["body"].replace(" ", "")
    assert response["items"][0]["personId"] == "p1"
    assert response["summary"]["costUsd"] == 0.006
    client.close()


def test_instant_search_retries_on_503_and_429_respecting_retry_after():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, headers={"Retry-After": "2"}, json={"error": {"message": "unavailable"}})
        if calls["n"] == 2:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": "rate limited"})
        return httpx.Response(200, json={"items": [], "summary": {"costUsd": 0}})

    client, sleeps = make_client(handler)
    data = client.instant_search({"mode": "people"})
    assert data["items"] == []
    assert sleeps == [2.0, 1.0]
    assert calls["n"] == 3
    client.close()


def test_instant_search_raises_400_with_request_id():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Unknown field"}, "requestId": "req-123"})

    client, _ = make_client(handler)
    with pytest.raises(ProviderError) as exc:
        client.instant_search({"mode": "people", "bad": 1})
    assert "Unknown field" in str(exc.value)
    assert "req-123" in str(exc.value)
    client.close()


def test_instant_count_sets_mode_and_removes_max_results():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.read().decode()
        return httpx.Response(200, json={"items": [{"segment": "all", "count": 1234}], "summary": {"total": 1234}})

    client, _ = make_client(handler)
    client.instant_count({"mode": "people", "maxResults": 30, "profileDetail": "profile", "compact": False, "countries": ["co"]})
    body = captured["body"]
    assert '"mode": "count"' in body or '"mode":"count"' in body
    assert "maxResults" not in body
    assert "profileDetail" not in body
    client.close()


def test_standard_run_flow_and_dataset_pagination():
    seen = {"run_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/runs"):
            assert request.url.path == "/v2/acts/b2bsearch~people-database-search/runs"
            assert request.headers.get("authorization") == "Bearer apify-test-token"
            return httpx.Response(201, json={"data": {"id": "run-1", "status": "READY", "defaultDatasetId": "ds-1"}})
        if request.method == "GET" and request.url.path == "/v2/actor-runs/run-1":
            seen["run_calls"] += 1
            if seen["run_calls"] == 1:
                return httpx.Response(200, json={"data": {"id": "run-1", "status": "RUNNING"}})
            return httpx.Response(
                200,
                json={"data": {"id": "run-1", "status": "SUCCEEDED", "defaultDatasetId": "ds-1", "usageTotalUsd": 0.012}},
            )
        if request.method == "GET" and request.url.path == "/v2/datasets/ds-1/items":
            offset = int(request.url.params.get("offset", "0"))
            assert request.url.params.get("clean") == "false"
            if offset == 0:
                return httpx.Response(200, json=[{"personId": "p1"}, {"personId": "p2"}])
            return httpx.Response(200, json=[{"personId": "p3"}])
        return httpx.Response(404, json={"error": {"message": "not found"}})

    client, sleeps = make_client(handler)
    run = client.start_run({"mode": "people", "maxResults": 30})
    assert run["id"] == "run-1"
    final = client.wait_for_run("run-1", timeout_seconds=10, poll_interval_seconds=1)
    assert final["status"] == "SUCCEEDED"
    assert sleeps == [1]
    items = client.get_dataset_items("ds-1", page_size=2)
    assert [i["personId"] for i in items] == ["p1", "p2", "p3"]
    assert extract_run_cost(final) == 0.012
    client.close()


def test_get_account_extracts_plan_and_credit():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v2/users/me"
        return httpx.Response(
            200,
            json={
                "data": {
                    "username": "demo",
                    "email": "demo@example.com",
                    "plan": {"id": "starter", "name": "Starter", "monthlyUsageCreditsUsd": 19.0},
                    "availableCreditUsd": 12.5,
                }
            },
        )

    client, _ = make_client(handler)
    account = client.get_account()
    assert account["username"] == "demo"
    assert account["plan"] == "Starter"
    assert account["credit_usd"] == 12.5
    assert account["credit_label"] == "Crédito disponible"
    client.close()


def test_cost_extractors_handle_missing_values():
    assert extract_instant_cost({"costUsd": "0.18"}) == 0.18
    assert extract_instant_cost({}) is None
    assert extract_run_cost({"usageTotalUsd": 0.5}) == 0.5
    assert extract_run_cost({}) is None
