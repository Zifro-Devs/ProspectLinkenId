from __future__ import annotations

from app.normalizer import is_person_row, normalize_profile


def test_is_person_row_distinguishes_meta_rows():
    assert is_person_row({"personId": "p1", "fullName": "Ada"}) is True
    assert is_person_row({"profileUrl": "https://www.linkedin.com/in/ada"}) is True
    assert is_person_row({"_status": "skipped_must_have", "_note": "10 people skipped"}) is False
    assert is_person_row({"count": 42}) is False
    assert is_person_row("text") is False


def test_normalize_profile_extracts_standard_fields():
    raw = {
        "personId": "P-123",
        "fullName": "Ada Lovelace",
        "headline": "CTO at Analytical Engines",
        "about": "Construyo sistemas.",
        "profileUrl": "https://www.linkedin.com/in/ada-lovelace/?trk=abc",
        "jobTitle": "CTO",
        "companyName": "Analytical Engines",
        "companyDomain": "analytical.example",
        "location": {"city": "Bogotá", "region": "Cundinamarca", "country": "Colombia", "countryCode": "CO"},
        "experience": [
            {"title": "CTO", "companyName": "Analytical Engines", "startYear": 2020, "description": "Liderazgo"},
            {"title": "Engineer", "companyName": "Babbage", "startYear": 2015, "endYear": 2020},
        ],
        "education": [{"schoolName": "Universidad de Antioquia", "degree": "Ingeniería"}],
        "skills": [{"name": "Python"}, {"name": "Liderazgo"}],
        "connections": "1,250",
        "updatedAt": "2026-11-30T12:00:00Z",
        "hasPersonalEmail": True,
    }
    row = normalize_profile(raw, search_id="00000000-0000-0000-0000-000000000001")
    assert row is not None
    assert row["person_id"] == "P-123"
    assert row["profile_url"] == "https://www.linkedin.com/in/ada-lovelace"
    assert row["full_name"] == "Ada Lovelace"
    assert row["job_title"] == "CTO"
    assert row["company_name"] == "Analytical Engines"
    assert row["company_domain"] == "analytical.example"
    assert row["location"] == "Bogotá, Cundinamarca, Colombia"
    assert row["country_code"] == "co"
    assert len(row["experience"]) == 2
    assert row["education"] == [{"schoolName": "Universidad de Antioquia", "degree": "Ingeniería"}]
    assert [s["name"] for s in row["skills"]] == ["Python", "Liderazgo"]
    assert row["connections"] == 1250
    assert row["source_updated_at"] == "2026-11-30T12:00:00+00:00"
    assert row["search_id"] == "00000000-0000-0000-0000-000000000001"
    assert row["raw"] is raw


def test_normalize_profile_handles_alternate_field_names():
    raw = {
        "profile_url": "https://www.linkedin.com/in/alternate/",
        "name": "Grace Hopper",
        "title": "Rear Admiral",
        "company": "US Navy",
        "workExperience": [{"position": "COBOL", "organization": "Navy", "start": "1943-01", "current": True}],
        "topSkills": ["Compilers"],
        "connectionCount": 500,
        "location": "Arlington, Virginia",
        "country_code": "US",
        "updated_at": "2026-10-01",
    }
    row = normalize_profile(raw)
    assert row is not None
    assert row["person_id"] == "slug:alternate"
    assert row["profile_url"] == "https://www.linkedin.com/in/alternate"
    assert row["full_name"] == "Grace Hopper"
    assert row["job_title"] == "Rear Admiral"
    assert row["company_name"] == "US Navy"
    assert row["experience"][0]["position"] == "COBOL"
    assert row["skills"] == ["Compilers"]
    assert row["location"] == "Arlington, Virginia"
    assert row["country_code"] == "us"
    assert row["source_updated_at"] == "2026-10-01T00:00:00+00:00"


def test_normalize_profile_flattens_nested_work_experience():
    raw = {
        "personId": -2066588833,
        "fullName": "Jaime Herrera",
        "profileUrl": "https://www.linkedin.com/in/jaime",
        "experience": [
            {
                "work": [
                    {"title": "CEO / Founder", "company": "3er OJO", "startDate": "2004-07-01", "endDate": None},
                    {"title": "Full Stack Developer", "company": "TradeQuo", "startDate": "2024-05-01", "endDate": None},
                ],
                "volunteer": [],
            }
        ],
        "education": [{"school": "Universidad Demo", "degreeName": "Ingeniería"}],
        "skills": None,
    }
    row = normalize_profile(raw)
    assert row is not None
    assert row["person_id"] == "-2066588833"
    assert len(row["experience"]) == 2
    assert row["experience"][0]["title"] == "CEO / Founder"
    assert row["experience"][1]["company"] == "TradeQuo"
    assert row["skills"] == []
    assert row["raw"] is raw


def test_normalize_profile_returns_none_for_meta():
    assert normalize_profile({"_status": "ok", "_note": "filters_skipped"}) is None
