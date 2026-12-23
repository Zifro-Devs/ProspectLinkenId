from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

EXPORT_HEADERS = [
    "Nombre",
    "Cargo",
    "Empresa",
    "Dominio de empresa",
    "Ubicación",
    "País",
    "Descripción profesional",
    "Acerca de",
    "Experiencia",
    "Educación",
    "Habilidades",
    "Conexiones",
    "URL LinkedIn",
    "Person ID",
    "Fecha de extracción",
    "Registro actualizado (Apify)",
]

_EXPORT_KEYS = [
    "full_name",
    "job_title",
    "company_name",
    "company_domain",
    "location",
    "country_code",
    "headline",
    "about",
    "experience",
    "education",
    "skills",
    "connections",
    "profile_url",
    "person_id",
    "created_at",
    "source_updated_at",
]


def _fmt_dt(value: Any) -> str:
    if not value:
        return ""
    text = str(value)
    try:
        candidate = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return text


def _point(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        year = value.get("year")
        month = value.get("month")
        if year and month:
            return f"{int(year):04d}-{int(month):02d}"
        if year:
            return f"{int(year):04d}"
        return str(value.get("date") or value.get("text") or "").strip()
    if isinstance(value, int):
        return f"{value:04d}"
    return str(value).strip()


def _period(entry: dict[str, Any]) -> str:
    start = (
        _point(entry.get("startDate"))
        or _point(entry.get("start_date"))
        or _point(entry.get("start"))
        or _point(entry.get("from"))
        or _point(entry.get("startYear"))
        or _point(entry.get("start_year"))
    )
    if not start and isinstance(entry.get("dateRange"), dict):
        start = _point(entry["dateRange"].get("start"))
    end = (
        _point(entry.get("endDate"))
        or _point(entry.get("end_date"))
        or _point(entry.get("end"))
        or _point(entry.get("to"))
        or _point(entry.get("endYear"))
        or _point(entry.get("end_year"))
    )
    if not end and isinstance(entry.get("dateRange"), dict):
        end = _point(entry["dateRange"].get("end"))
    is_current = bool(entry.get("current") or entry.get("isCurrent") or entry.get("present"))
    if is_current or str(end).lower() in {"present", "presente", "actualidad", "now"}:
        end = "Presente"
    if start and end:
        return f"{start} – {end}"
    if start:
        return f"desde {start}"
    if end:
        return end
    duration = entry.get("duration") or entry.get("tenure")
    return str(duration).strip() if duration else ""


def format_experience(value: Any) -> str:
    if not value:
        return ""
    entries = value if isinstance(value, list) else [value]
    lines: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            text = entry.strip()
            if text:
                lines.append(text)
            continue
        if not isinstance(entry, dict):
            continue
        title = str(
            entry.get("title")
            or entry.get("position")
            or entry.get("role")
            or entry.get("jobTitle")
            or ""
        ).strip()
        company = str(
            entry.get("companyName")
            or entry.get("company_name")
            or entry.get("company")
            or entry.get("organization")
            or entry.get("employer")
            or ""
        ).strip()
        period = _period(entry)
        head_parts = [p for p in (title, company) if p]
        line = " — ".join(head_parts)
        if period:
            line = f"{line} ({period})" if line else f"({period})"
        description = str(entry.get("description") or entry.get("summary") or "").strip()
        if description:
            if len(description) > 300:
                description = description[:297].rstrip() + "..."
            line = f"{line}\n    {description}" if line else description
        if line:
            lines.append(line)
    return "\n".join(lines)


def format_education(value: Any) -> str:
    if not value:
        return ""
    entries = value if isinstance(value, list) else [value]
    lines: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            if entry.strip():
                lines.append(entry.strip())
            continue
        if not isinstance(entry, dict):
            continue
        school = str(
            entry.get("schoolName")
            or entry.get("school_name")
            or entry.get("school")
            or entry.get("name")
            or entry.get("institution")
            or ""
        ).strip()
        degree = str(
            entry.get("degree")
            or entry.get("degreeName")
            or entry.get("studyType")
            or entry.get("program")
            or ""
        ).strip()
        field = str(entry.get("fieldOfStudy") or entry.get("field_of_study") or entry.get("field") or "").strip()
        period = _period(entry)
        program = ", ".join(p for p in (degree, field) if p)
        line = " — ".join(p for p in (program, school) if p)
        if period:
            line = f"{line} ({period})" if line else f"({period})"
        if line:
            lines.append(line)
    return "\n".join(lines)


def format_skills(value: Any) -> str:
    if not value:
        return ""
    entries = value if isinstance(value, list) else [value]
    names: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            text = entry.strip()
        elif isinstance(entry, dict):
            text = str(
                entry.get("name")
                or entry.get("skill")
                or entry.get("label")
                or entry.get("title")
                or ""
            ).strip()
        else:
            text = str(entry).strip()
        if text:
            names.append(text)
    return ", ".join(names)


def _cell_value(key: str, value: Any) -> Any:
    if key == "experience":
        return format_experience(value)
    if key == "education":
        return format_education(value)
    if key == "skills":
        return format_skills(value)
    if key in {"created_at", "source_updated_at", "updated_at"}:
        return _fmt_dt(value)
    if key == "connections":
        return value if value is not None else ""
    if isinstance(value, (dict, list)):
        return format_skills(value) if key == "skills" else str(value)
    return value if value is not None else ""


def profile_to_export_row(profile: dict[str, Any]) -> list[Any]:
    row: list[Any] = []
    for key in _EXPORT_KEYS:
        value = profile.get(key)
        if key == "headline" and not value:
            value = profile.get("about") or ""
        row.append(_cell_value(key, value))
    return row


def make_csv_bytes(profiles: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL)
    writer.writerow(EXPORT_HEADERS)
    for profile in profiles:
        writer.writerow(profile_to_export_row(profile))
    return buffer.getvalue().encode("utf-8-sig")


def make_xlsx_bytes(profiles: list[dict[str, Any]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Perfiles"
    header_fill = PatternFill("solid", fgColor="171716")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    sheet.append(EXPORT_HEADERS)
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 22

    for profile in profiles:
        sheet.append(profile_to_export_row(profile))

    widths = {
        1: 26,
        2: 28,
        3: 26,
        4: 22,
        5: 26,
        6: 10,
        7: 40,
        8: 50,
        9: 60,
        10: 40,
        11: 32,
        12: 12,
        13: 44,
        14: 24,
        15: 22,
        16: 22,
    }
    for index, width in widths.items():
        sheet.column_dimensions[get_column_letter(index)].width = width
    wrap_columns = {7, 8, 9, 10, 11}
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if cell.column in wrap_columns:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            else:
                cell.alignment = Alignment(vertical="top")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(EXPORT_HEADERS))}{max(1, sheet.max_row)}"

    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()
