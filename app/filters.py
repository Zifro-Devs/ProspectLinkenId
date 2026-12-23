from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

SENIORITY_VALUES = {
    "cxo",
    "vp",
    "director",
    "manager",
    "founder",
    "other",
    "owner",
    "head",
    "partner",
    "senior",
    "entry",
    "intern",
}
SENIORITY_TITLE_TAGS = {"owner", "head", "partner", "senior", "entry", "intern"}
COUNTRY_GROUPS = {
    "eu",
    "eea",
    "dach",
    "nordics",
    "baltics",
    "benelux",
    "cee",
    "cis",
    "post_soviet",
    "mena",
    "gcc",
    "latam",
}
MUST_HAVE_VALUES = {"email", "personalEmail", "workEmail"}
TITLE_MATCH_VALUES = {"", "substring", "word"}

_DATE_RE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")
_COUNTRY_RE = re.compile(r"^[a-z]{2}$")
_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.[a-z]{2,}$")


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _dedupe(items: list[str], *, key=lambda s: s) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        k = key(item)
        if k in seen:
            continue
        seen.add(k)
        result.append(item)
    return result


def normalize_domain(value: str) -> str:
    domain = value.strip().lower()
    domain = re.sub(r"^[a-z]+://", "", domain)
    domain = domain.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if domain.startswith("www."):
        domain = domain[4:]
    domain = domain.split(":", 1)[0].strip().strip(".")
    return domain


class Filters(BaseModel):
    title_keywords: list[str] = Field(default_factory=list)
    title_match: str = ""
    seniority: list[str] = Field(default_factory=list)
    departments: list[str] = Field(default_factory=list)
    headline_keywords: list[str] = Field(default_factory=list)
    headline_also_keywords: list[str] = Field(default_factory=list)
    exclude_headline_keywords: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    country_groups: list[str] = Field(default_factory=list)
    exclude_countries: list[str] = Field(default_factory=list)
    locality_keywords: list[str] = Field(default_factory=list)
    employer_industries: list[str] = Field(default_factory=list)
    company_domains: list[str] = Field(default_factory=list)
    exclude_company_domains: list[str] = Field(default_factory=list)
    employee_count_min: int | None = None
    employee_count_max: int | None = None
    include_unknown_employer_size: bool = False
    employer_hq_countries: list[str] = Field(default_factory=list)
    career_start_year_min: int | None = None
    career_start_year_max: int | None = None
    current_role_started_after_year: int | None = None
    current_role_started_before_year: int | None = None
    current_role_started_after_date: str = ""
    schools: list[str] = Field(default_factory=list)
    past_employer_domains: list[str] = Field(default_factory=list)
    past_title_keywords: list[str] = Field(default_factory=list)
    past_employer_countries: list[str] = Field(default_factory=list)
    left_past_employer_after_year: int | None = None
    left_past_employer_before_year: int | None = None
    still_there_counts: bool = False
    exclude_title_keywords: list[str] = Field(default_factory=list)
    must_have: list[str] = Field(default_factory=list)
    connections_min: int | None = None
    connections_max: int | None = None
    active_after: str = ""
    updated_after: str = ""
    exclude_low_signal: bool = False
    require_current_position: bool = False
    only_between_jobs: bool = False
    max_per_company: int | None = None
    sample_seed: int | None = None

    @field_validator(
        "title_keywords",
        "departments",
        "headline_keywords",
        "headline_also_keywords",
        "exclude_headline_keywords",
        "exclude_title_keywords",
        "past_title_keywords",
        "schools",
        "locality_keywords",
        "employer_industries",
        "must_have",
        mode="before",
    )
    @classmethod
    def _clean_text_list(cls, value: Any, info: Any) -> list[str]:
        items = [str(v).strip() for v in _as_list(value) if str(v).strip()]
        if info.field_name in {"departments"}:
            items = [v.lower() for v in items]
        if info.field_name == "must_have":
            lookup = {v.lower(): v for v in MUST_HAVE_VALUES}
            cleaned: list[str] = []
            for v in items:
                canonical = lookup.get(v.lower())
                cleaned.append(canonical if canonical else v)
            items = cleaned
        return _dedupe(items, key=lambda s: s.lower())

    @field_validator(
        "countries",
        "exclude_countries",
        "employer_hq_countries",
        "past_employer_countries",
        mode="before",
    )
    @classmethod
    def _clean_countries(cls, value: Any) -> list[str]:
        items = [str(v).strip().lower() for v in _as_list(value) if str(v).strip()]
        invalid = [v for v in items if not _COUNTRY_RE.match(v)]
        if invalid:
            raise ValueError(
                "Códigos de país inválidos: " + ", ".join(invalid) + ". Usa códigos ISO de dos letras (ej. co, mx, us)."
            )
        return _dedupe(items)

    @field_validator("company_domains", "exclude_company_domains", "past_employer_domains", mode="before")
    @classmethod
    def _clean_domains(cls, value: Any) -> list[str]:
        items = []
        for v in _as_list(value):
            domain = normalize_domain(str(v))
            if domain:
                items.append(domain)
        return _dedupe(items)

    @field_validator("seniority", mode="before")
    @classmethod
    def _clean_seniority(cls, value: Any) -> list[str]:
        items = [str(v).strip().lower() for v in _as_list(value) if str(v).strip()]
        invalid = [v for v in items if v not in SENIORITY_VALUES]
        if invalid:
            raise ValueError(
                "Valores de seniority inválidos: " + ", ".join(invalid) + ". "
                "Usa: " + ", ".join(sorted(SENIORITY_VALUES)) + "."
            )
        return _dedupe(items)

    @field_validator("country_groups", mode="before")
    @classmethod
    def _clean_country_groups(cls, value: Any) -> list[str]:
        items = [str(v).strip().lower() for v in _as_list(value) if str(v).strip()]
        invalid = [v for v in items if v not in COUNTRY_GROUPS]
        if invalid:
            raise ValueError(
                "Grupos de países inválidos: " + ", ".join(invalid) + ". "
                "Usa: " + ", ".join(sorted(COUNTRY_GROUPS)) + "."
            )
        return _dedupe(items)

    @field_validator("title_match", mode="before")
    @classmethod
    def _clean_title_match(cls, value: Any) -> str:
        text = str(value or "").strip().lower()
        if text not in TITLE_MATCH_VALUES:
            raise ValueError("titleMatch debe ser 'substring', 'word' o vacío.")
        return text

    @field_validator("current_role_started_after_date", "active_after", "updated_after", mode="before")
    @classmethod
    def _clean_date(cls, value: Any) -> str:
        text = str(value or "").strip()
        if text and not _DATE_RE.match(text):
            raise ValueError("Las fechas deben tener formato YYYY-MM o YYYY-MM-DD.")
        return text

    @model_validator(mode="after")
    def _validate_semantics(self) -> "Filters":
        errors = semantic_filter_errors(self)
        if errors:
            raise ValueError(" ".join(errors))
        return self


def semantic_filter_errors(f: Filters, *, require_who: bool = False) -> list[str]:
    errors: list[str] = []

    def check_keywords(name: str, values: list[str], *, max_count: int = 10, min_len: int = 3, max_len: int = 64) -> None:
        if len(values) > max_count:
            errors.append(f"{name}: máximo {max_count} valores (hay {len(values)}).")
        for value in values:
            if len(value) < min_len or len(value) > max_len:
                errors.append(
                    f"{name}: '{value}' debe tener entre {min_len} y {max_len} caracteres."
                )

    check_keywords("Cargos (titleKeywords)", f.title_keywords)
    check_keywords("Palabras del titular (headlineKeywords)", f.headline_keywords)
    check_keywords("Titular AND (headlineAlsoKeywords)", f.headline_also_keywords)
    check_keywords("Titular excluido (excludeHeadlineKeywords)", f.exclude_headline_keywords)
    check_keywords("Cargos excluidos (excludeTitleKeywords)", f.exclude_title_keywords)
    check_keywords("Cargos pasados (pastTitleKeywords)", f.past_title_keywords)
    check_keywords("Escuelas (schools)", f.schools)
    check_keywords("Ciudades o regiones (localityKeywords)", f.locality_keywords)

    if len(f.employer_industries) > 20:
        errors.append("Industrias: máximo 20 valores.")
    if len(f.countries) > 60:
        errors.append("Países: máximo 60 códigos.")
    if len(f.company_domains) > 1000:
        errors.append("Empresas actuales: máximo 1000 dominios.")
    if len(f.exclude_company_domains) > 1000:
        errors.append("Empresas excluidas: máximo 1000 dominios.")
    if len(f.past_employer_domains) > 100:
        errors.append("Ex empleadores: máximo 100 dominios.")

    invalid_must = [v for v in f.must_have if v not in MUST_HAVE_VALUES]
    if invalid_must:
        errors.append(
            "mustHave no compatible con profileDetail=profile: "
            + ", ".join(invalid_must)
            + ". Esta app usa 'profile' (sin contactos); solo se admiten email, personalEmail y workEmail."
        )

    if f.seniority and "other" in f.seniority and any(v in SENIORITY_TITLE_TAGS for v in f.seniority):
        errors.append(
            "Seniority 'other' no se puede combinar con owner, head, partner, senior, entry o intern."
        )

    if require_who:
        errors.extend(people_mode_errors(f))

    for label, year in [
        ("careerStartYearMin", f.career_start_year_min),
        ("careerStartYearMax", f.career_start_year_max),
        ("currentRoleStartedAfterYear", f.current_role_started_after_year),
        ("currentRoleStartedBeforeYear", f.current_role_started_before_year),
        ("leftPastEmployerAfterYear", f.left_past_employer_after_year),
        ("leftPastEmployerBeforeYear", f.left_past_employer_before_year),
    ]:
        if year is not None and not (1900 <= year <= 2100):
            errors.append(f"{label} debe estar entre 1900 y 2100.")

    for label, value in [
        ("employeeCountMin", f.employee_count_min),
        ("employeeCountMax", f.employee_count_max),
        ("connectionsMin", f.connections_min),
        ("connectionsMax", f.connections_max),
    ]:
        if value is not None and value < 0:
            errors.append(f"{label} no puede ser negativo.")

    if (
        f.employee_count_min is not None
        and f.employee_count_max is not None
        and f.employee_count_min > f.employee_count_max
    ):
        errors.append("El tamaño mínimo de empresa no puede superar el máximo.")
    if (
        f.career_start_year_min is not None
        and f.career_start_year_max is not None
        and f.career_start_year_min > f.career_start_year_max
    ):
        errors.append("El año mínimo de inicio profesional no puede superar el máximo.")
    if (
        f.current_role_started_after_year is not None
        and f.current_role_started_before_year is not None
        and f.current_role_started_after_year > f.current_role_started_before_year
    ):
        errors.append("La antigüedad en el cargo: el año 'desde' no puede superar el año 'hasta'.")
    if (
        f.connections_min is not None
        and f.connections_max is not None
        and f.connections_min > f.connections_max
    ):
        errors.append("El mínimo de conexiones no puede superar el máximo.")
    if f.max_per_company is not None and f.max_per_company < 1:
        errors.append("maxPerCompany debe ser al menos 1.")

    if f.only_between_jobs:
        conflicts = []
        if f.seniority:
            conflicts.append("seniority")
        if f.departments:
            conflicts.append("departamentos")
        if f.company_domains:
            conflicts.append("empresas actuales")
        if f.exclude_company_domains:
            conflicts.append("empresas excluidas")
        if f.employer_industries:
            conflicts.append("industrias")
        if f.employer_hq_countries:
            conflicts.append("país de sede")
        if f.employee_count_min is not None or f.employee_count_max is not None:
            conflicts.append("tamaño de empresa")
        if f.include_unknown_employer_size:
            conflicts.append("tamaño desconocido")
        if f.require_current_position:
            conflicts.append("requerir cargo actual")
        if f.max_per_company is not None:
            conflicts.append("máximo por empresa")
        if conflicts:
            errors.append(
                "'Solo entre trabajos' (onlyBetweenJobs) no se puede combinar con filtros de empleo actual: "
                + ", ".join(conflicts)
                + "."
            )
    return errors


def people_mode_errors(f: Filters) -> list[str]:
    who_filters = any(
        [
            f.title_keywords,
            f.headline_keywords,
            f.company_domains,
            f.past_employer_domains,
            f.employer_industries,
            f.locality_keywords,
            f.past_employer_countries,
        ]
    )
    if who_filters:
        return []
    return ["Escribe un cargo, ciudad, empresa o sector para buscar."]


def build_actor_input(filters: Filters, requested_count: int) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "mode": "people",
        "profileDetail": "profile",
        "compact": False,
        "maxResults": int(requested_count),
    }

    list_fields: list[tuple[str, list[str]]] = [
        ("titleKeywords", filters.title_keywords),
        ("seniority", filters.seniority),
        ("departments", filters.departments),
        ("headlineKeywords", filters.headline_keywords),
        ("headlineAlsoKeywords", filters.headline_also_keywords),
        ("excludeHeadlineKeywords", filters.exclude_headline_keywords),
        ("excludeTitleKeywords", filters.exclude_title_keywords),
        ("pastTitleKeywords", filters.past_title_keywords),
        ("schools", filters.schools),
        ("countries", filters.countries),
        ("countryGroups", filters.country_groups),
        ("excludeCountries", filters.exclude_countries),
        ("localityKeywords", filters.locality_keywords),
        ("employerIndustries", filters.employer_industries),
        ("companyDomains", filters.company_domains),
        ("excludeCompanyDomains", filters.exclude_company_domains),
        ("employerHqCountries", filters.employer_hq_countries),
        ("pastEmployerDomains", filters.past_employer_domains),
        ("pastEmployerCountries", filters.past_employer_countries),
        ("mustHave", filters.must_have),
    ]
    for key, values in list_fields:
        if values:
            payload[key] = list(values)

    if filters.title_match:
        payload["titleMatch"] = filters.title_match

    int_fields: list[tuple[str, int | None]] = [
        ("employeeCountMin", filters.employee_count_min),
        ("employeeCountMax", filters.employee_count_max),
        ("careerStartYearMin", filters.career_start_year_min),
        ("careerStartYearMax", filters.career_start_year_max),
        ("currentRoleStartedAfterYear", filters.current_role_started_after_year),
        ("currentRoleStartedBeforeYear", filters.current_role_started_before_year),
        ("leftPastEmployerAfterYear", filters.left_past_employer_after_year),
        ("leftPastEmployerBeforeYear", filters.left_past_employer_before_year),
        ("connectionsMin", filters.connections_min),
        ("connectionsMax", filters.connections_max),
        ("maxPerCompany", filters.max_per_company),
        ("sampleSeed", filters.sample_seed),
    ]
    for key, value in int_fields:
        if value is not None:
            payload[key] = int(value)

    str_fields: list[tuple[str, str]] = [
        ("currentRoleStartedAfterDate", filters.current_role_started_after_date),
        ("activeAfter", filters.active_after),
        ("updatedAfter", filters.updated_after),
    ]
    for key, value in str_fields:
        if value:
            payload[key] = value

    bool_fields: list[tuple[str, bool]] = [
        ("includeUnknownEmployerSize", filters.include_unknown_employer_size),
        ("stillThereCounts", filters.still_there_counts),
        ("excludeLowSignal", filters.exclude_low_signal),
        ("requireCurrentPosition", filters.require_current_position),
        ("onlyBetweenJobs", filters.only_between_jobs),
    ]
    for key, value in bool_fields:
        if value:
            payload[key] = True

    return payload


def build_count_input(filters: Filters) -> dict[str, Any]:
    payload = build_actor_input(filters, 1)
    for key in ("maxResults", "profileDetail", "compact", "mode"):
        payload.pop(key, None)
    payload["mode"] = "count"
    return payload


class SearchRequest(BaseModel):
    filters: Filters = Field(default_factory=Filters)
    requested_count: int = 30
    execution_mode: str | None = None
    confirm_estimate: bool = False

    @field_validator("requested_count", mode="before")
    @classmethod
    def _clean_requested(cls, value: Any) -> int:
        if isinstance(value, bool):
            raise ValueError("requested_count debe ser un entero.")
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("La cantidad de perfiles debe ser un número entero.") from exc
        if number < 1 or number > 10000:
            raise ValueError("La cantidad de perfiles debe estar entre 1 y 10 000 (límite del tier profile).")
        return number

    @field_validator("execution_mode", mode="before")
    @classmethod
    def _clean_mode(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip().lower()
        if text not in {"run", "instant"}:
            raise ValueError("execution_mode debe ser 'run' o 'instant'.")
        return text

    @field_validator("confirm_estimate", mode="before")
    @classmethod
    def _clean_confirm(cls, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on", "si", "sí"}

    @model_validator(mode="after")
    def _validate_people_mode(self) -> "SearchRequest":
        errors = people_mode_errors(self.filters)
        if errors:
            raise ValueError(" ".join(errors))
        return self


class EstimateRequest(BaseModel):
    filters: Filters = Field(default_factory=Filters)
    requested_count: int = 30
    execution_mode: str | None = None

    @field_validator("requested_count", mode="before")
    @classmethod
    def _clean_requested(cls, value: Any) -> int:
        try:
            number = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("La cantidad de perfiles debe ser un número entero.") from exc
        if number < 1 or number > 10000:
            raise ValueError("La cantidad de perfiles debe estar entre 1 y 10 000.")
        return number

    @field_validator("execution_mode", mode="before")
    @classmethod
    def _clean_mode(cls, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip().lower()
        if text not in {"run", "instant"}:
            raise ValueError("execution_mode debe ser 'run' o 'instant'.")
        return text
