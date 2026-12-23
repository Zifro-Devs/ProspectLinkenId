from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.filters import (
    EstimateRequest,
    Filters,
    SearchRequest,
    build_actor_input,
    build_count_input,
)


def test_build_actor_input_maps_core_filters():
    filters = Filters(
        title_keywords=["CEO", "CTO"],
        title_match="word",
        seniority=["cxo", "founder"],
        departments=["Engineering"],
        headline_keywords=["fintech"],
        countries=["CO", "mx"],
        locality_keywords=["Bogotá"],
        employer_industries=["Software Development"],
        company_domains=["https://www.Stripe.com/jobs?x=1"],
        exclude_company_domains=["competitor.com"],
        employee_count_min=50,
        employee_count_max=1000,
        include_unknown_employer_size=True,
        career_start_year_min=2010,
        career_start_year_max=2018,
        current_role_started_before_year=2022,
        current_role_started_after_date="2024-01",
        past_employer_domains=["google.com"],
        only_between_jobs=False,
        max_per_company=2,
        must_have=["personalEmail"],
    )
    payload = build_actor_input(filters, 30)
    assert payload["mode"] == "people"
    assert payload["profileDetail"] == "profile"
    assert payload["compact"] is False
    assert payload["maxResults"] == 30
    assert payload["titleKeywords"] == ["CEO", "CTO"]
    assert payload["titleMatch"] == "word"
    assert payload["seniority"] == ["cxo", "founder"]
    assert payload["departments"] == ["engineering"]
    assert payload["countries"] == ["co", "mx"]
    assert payload["companyDomains"] == ["stripe.com"]
    assert payload["employeeCountMin"] == 50
    assert payload["maxPerCompany"] == 2
    assert payload["includeUnknownEmployerSize"] is True
    assert payload["mustHave"] == ["personalEmail"]
    assert "excludeDatasets" not in payload
    assert "employeeCountMax" in payload


def test_filters_dedupe_and_drop_false_flags():
    filters = Filters(title_keywords=["CEO", "ceo"], countries=["co", "CO"], still_there_counts=False)
    payload = build_actor_input(filters, 5)
    assert payload["titleKeywords"] == ["CEO"]
    assert payload["countries"] == ["co"]
    assert "stillThereCounts" not in payload


def test_invalid_seniority_raises():
    with pytest.raises(ValidationError) as exc:
        Filters(seniority=["chief"])
    assert "seniority" in str(exc.value).lower()


def test_invalid_country_raises():
    with pytest.raises(ValidationError):
        Filters(countries=["COL"])


def test_semantic_validation_who_filter_and_instant_cap():
    with pytest.raises(ValidationError) as exc:
        SearchRequest(filters=Filters(countries=["co"], seniority=["cxo"]), requested_count=30)
    assert "Escribe un cargo" in str(exc.value)

    req = EstimateRequest(filters=Filters(countries=["co"]), requested_count=30, execution_mode="instant")
    assert req.requested_count == 30  # estimate expone el error en errors, no rompe el formulario


def test_only_between_jobs_conflict():
    with pytest.raises(ValidationError) as exc:
        Filters(title_keywords=["product manager"], only_between_jobs=True, seniority=["director"])
    assert "onlyBetweenJobs" in str(exc.value)


def test_seniority_other_conflict():
    with pytest.raises(ValidationError):
        Filters(title_keywords=["developer"], seniority=["other", "senior"])


def test_title_keyword_limits():
    with pytest.raises(ValidationError) as exc:
        Filters(title_keywords=["ab"])
    assert "entre 3 y 64" in str(exc.value)
    with pytest.raises(ValidationError):
        Filters(title_keywords=[f"role {i}" for i in range(11)])


def test_must_have_rejects_contacts_only_values():
    with pytest.raises(ValidationError) as exc:
        Filters(title_keywords=["developer"], must_have=["phone"])
    assert "profileDetail=profile" in str(exc.value)


def test_build_count_input_accepts_country_only():
    payload = build_count_input(Filters(countries=["co"]))
    assert payload["mode"] == "count"
    assert payload["countries"] == ["co"]
    assert "maxResults" not in payload
    assert "profileDetail" not in payload


def test_estimate_request_does_not_require_confirm():
    req = EstimateRequest(filters=Filters(title_keywords=["CEO"]), requested_count=30)
    assert req.requested_count == 30
    assert not hasattr(req, "confirm_estimate")
