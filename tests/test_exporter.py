from __future__ import annotations

import io

from openpyxl import load_workbook

from app.exporter import (
    EXPORT_HEADERS,
    format_education,
    format_experience,
    format_skills,
    make_csv_bytes,
    make_xlsx_bytes,
    profile_to_export_row,
)

SAMPLE_PROFILE = {
    "full_name": "Ada Lovelace",
    "job_title": "CTO",
    "company_name": "Analytical Engines",
    "company_domain": "analytical.example",
    "location": "Bogotá, Colombia",
    "country_code": "co",
    "headline": "CTO & matemática",
    "about": "Construyo motores analíticos.",
    "experience": [
        {
            "title": "CTO",
            "companyName": "Analytical Engines",
            "startDate": {"year": 2020, "month": 3},
            "current": True,
            "description": "Liderazgo técnico",
        },
        {"position": "Engineer", "company": "Babbage", "startYear": 2015, "endYear": 2020},
    ],
    "education": [
        {"schoolName": "Universidad de Antioquia", "degree": "Ingeniería", "fieldOfStudy": "Sistemas", "startYear": 2010, "endYear": 2015}
    ],
    "skills": [{"name": "Python"}, "Liderazgo"],
    "connections": 1250,
    "profile_url": "https://www.linkedin.com/in/ada",
    "person_id": "P-123",
    "created_at": "2026-12-22T10:00:00+00:00",
    "source_updated_at": "2026-11-30T12:00:00+00:00",
}


def test_format_experience_education_skills():
    exp = format_experience(SAMPLE_PROFILE["experience"])
    assert "CTO — Analytical Engines (2020-03 – Presente)" in exp
    assert "Liderazgo técnico" in exp
    assert "Engineer — Babbage (2015 – 2020)" in exp
    edu = format_education(SAMPLE_PROFILE["education"])
    assert "Ingeniería, Sistemas — Universidad de Antioquia (2010 – 2015)" in edu
    assert format_skills(SAMPLE_PROFILE["skills"]) == "Python, Liderazgo"


def test_export_row_has_expected_columns():
    row = profile_to_export_row(SAMPLE_PROFILE)
    assert len(row) == len(EXPORT_HEADERS)
    data = dict(zip(EXPORT_HEADERS, row))
    assert data["Nombre"] == "Ada Lovelace"
    assert data["URL LinkedIn"] == "https://www.linkedin.com/in/ada"
    assert data["Conexiones"] == 1250
    assert data["Fecha de extracción"] == "2026-12-22 10:00 UTC"
    assert "Universidad de Antioquia" in data["Educación"]


def test_csv_export_has_bom_and_headers():
    content = make_csv_bytes([SAMPLE_PROFILE])
    assert content.startswith(b"\xef\xbb\xbf")
    text = content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith('"Nombre","Cargo","Empresa"')
    assert "Ada Lovelace" in text
    assert "analytical.example" in text


def test_xlsx_export_is_valid_workbook():
    content = make_xlsx_bytes([SAMPLE_PROFILE])
    workbook = load_workbook(io.BytesIO(content))
    sheet = workbook["Perfiles"]
    assert sheet.max_row == 2
    assert sheet.cell(row=1, column=1).value == "Nombre"
    assert sheet.cell(row=2, column=1).value == "Ada Lovelace"
    assert sheet.cell(row=2, column=13).value == "https://www.linkedin.com/in/ada"
    assert sheet.freeze_panes == "A2"
