from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _text(value: Any) -> str | None:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _first(item: dict[str, Any], keys: list[str]) -> Any:
    for key in keys:
        value = item.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and len(value) == 0:
            continue
        return value
    return None


def _as_json_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return [value]


def _location(item: dict[str, Any]) -> tuple[str | None, str | None]:
    raw_loc = item.get("location")
    country_code: str | None = None
    parts: list[str] = []

    if isinstance(raw_loc, dict):
        city = _text(raw_loc.get("city") or raw_loc.get("locality"))
        region = _text(raw_loc.get("region") or raw_loc.get("state") or raw_loc.get("administrativeArea"))
        country = _text(raw_loc.get("country") or raw_loc.get("countryName"))
        cc = _text(raw_loc.get("countryCode") or raw_loc.get("country_code") or raw_loc.get("countryIso"))
        if cc and len(cc) == 2:
            country_code = cc.lower()
        for part in (city, region, country):
            if part and part not in parts:
                parts.append(part)
        formatted = _text(raw_loc.get("formatted") or raw_loc.get("full") or raw_loc.get("label"))
        if formatted and not parts:
            return formatted, country_code
    elif isinstance(raw_loc, str):
        if raw_loc.strip():
            parts.append(raw_loc.strip())

    if not parts:
        city = _text(item.get("locationCity") or item.get("city"))
        region = _text(item.get("locationRegion") or item.get("region") or item.get("state"))
        country = _text(item.get("locationCountry") or item.get("country"))
        for part in (city, region, country):
            if part and part not in parts:
                parts.append(part)

    if not country_code:
        cc = _text(item.get("countryCode") or item.get("country_code"))
        if cc and len(cc) == 2:
            country_code = cc.lower()

    location = ", ".join(parts) if parts else None
    return location, country_code


def _normalize_experience(value: Any) -> list[Any]:
    """El Actor entrega experience como [{"work": [...], "volunteer": []}]; se aplana a la lista de trabajos."""
    entries = _as_json_list(value)
    flattened: list[Any] = []
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("work"), list):
            flattened.extend(entry["work"])
        else:
            flattened.append(entry)
    return flattened


def _first_position(experience: Any) -> dict[str, Any] | None:
    if isinstance(experience, list):
        for entry in experience:
            if isinstance(entry, dict):
                return entry
    return None


def _slug_from_url(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    segment = cleaned.rsplit("/", 1)[-1].strip()
    return segment or None


def _parse_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        digits = "".join(ch for ch in value if ch.isdigit())
        if digits:
            try:
                return int(digits)
            except ValueError:
                return None
    return None


def _parse_iso_datetime(value: Any) -> str | None:
    text = _text(value)
    if not text:
        return None
    candidate = text.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def is_person_row(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    person_id = _text(item.get("personId") or item.get("person_id"))
    profile_url = _text(item.get("profileUrl") or item.get("profile_url") or item.get("linkedinUrl"))
    return bool(person_id or profile_url)


def normalize_profile(item: dict[str, Any], search_id: str | None = None) -> dict[str, Any] | None:
    if not is_person_row(item):
        return None

    profile_url = _text(
        item.get("profileUrl")
        or item.get("profile_url")
        or item.get("linkedinUrl")
        or item.get("linkedin_url")
        or item.get("url")
    )
    if profile_url:
        profile_url = profile_url.split("?", 1)[0].split("#", 1)[0].rstrip("/") or None

    slug = _text(item.get("slug") or item.get("publicIdentifier"))
    person_id = _text(item.get("personId") or item.get("person_id") or item.get("memberId"))
    if not person_id:
        fallback = slug or _slug_from_url(profile_url)
        person_id = f"slug:{fallback}" if fallback else None
    if not person_id:
        return None

    experience_raw = _first(
        item,
        [
            "experience",
            "experiences",
            "workExperience",
            "work_experience",
            "positions",
            "currentPositions",
            "employmentHistory",
            "employment_history",
            "jobs",
            "careerHistory",
        ],
    )
    experience = _normalize_experience(experience_raw)

    education_raw = _first(item, ["education", "educations", "educationHistory", "education_history"])
    education = _as_json_list(education_raw)

    skills_raw = _first(item, ["skills", "topSkills", "top_skills", "skillList"])
    skills = _as_json_list(skills_raw)

    first_pos = _first_position(experience)

    full_name = _text(_first(item, ["fullName", "full_name", "name", "displayName", "display_name"]))
    if not full_name:
        first_name = _text(item.get("firstName") or item.get("first_name"))
        last_name = _text(item.get("lastName") or item.get("last_name"))
        full_name = " ".join(p for p in (first_name, last_name) if p) or None

    headline = _text(_first(item, ["headline", "professionalHeadline", "tagline"]))
    about = _text(_first(item, ["about", "summary", "description", "bio"]))

    job_title = _text(
        _first(item, ["jobTitle", "job_title", "currentTitle", "current_title", "primaryTitle", "title"])
    )
    company_name = _text(_first(item, ["companyName", "company_name", "currentCompany", "primaryCompany", "company"]))
    company_domain = _text(_first(item, ["companyDomain", "company_domain", "companyWebsiteDomain"]))

    if first_pos:
        if not job_title:
            job_title = _text(first_pos.get("title") or first_pos.get("position") or first_pos.get("role"))
        if not company_name:
            company_name = _text(
                first_pos.get("companyName")
                or first_pos.get("company_name")
                or first_pos.get("company")
                or first_pos.get("organization")
            )
        if not company_domain:
            website = _text(first_pos.get("companyDomain") or first_pos.get("companyWebsite") or first_pos.get("company_website"))
            if website:
                domain = website.lower()
                for prefix in ("https://", "http://"):
                    if domain.startswith(prefix):
                        domain = domain[len(prefix):]
                domain = domain.split("/", 1)[0].removeprefix("www.")
                company_domain = domain or None

    location, country_code = _location(item)

    connections = _parse_int(
        _first(item, ["connections", "connectionCount", "connection_count", "connectionsCount"])
    )
    source_updated_at = _parse_iso_datetime(
        _first(item, ["updatedAt", "updated_at", "lastUpdated", "last_updated"])
    )

    row: dict[str, Any] = {
        "person_id": person_id,
        "profile_url": profile_url,
        "full_name": full_name,
        "headline": headline,
        "about": about,
        "job_title": job_title,
        "company_name": company_name,
        "company_domain": company_domain,
        "location": location,
        "country_code": country_code,
        "experience": experience,
        "education": education,
        "skills": skills,
        "connections": connections,
        "source_updated_at": source_updated_at,
        "raw": item,
    }
    if search_id is not None:
        row["search_id"] = search_id
    return row
