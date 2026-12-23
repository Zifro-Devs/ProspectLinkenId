from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .config import BASE_DIR, Settings
from .criteria import DEFAULT_ANSWERS, QUESTIONS, build_criteria_markdown, normalize_answers
from .errors import ConfigError, FilterError, ProviderError
from .openrouter_client import OpenRouterClient
from .repository import Repository

logger = logging.getLogger("prospecta.ai")

BAND_ALTA = "alta"
BAND_MEDIA = "media"
BAND_BAJA = "baja"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def band_for(probability: int) -> str:
    if probability >= 75:
        return BAND_ALTA
    if probability >= 45:
        return BAND_MEDIA
    return BAND_BAJA


def _first(*values: Any) -> Any:
    for value in values:
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, dict)) and len(value) == 0:
            continue
        return value
    return None


def _truncate(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _date_point(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        year = value.get("year")
        month = value.get("month")
        if year and month:
            return f"{int(year):04d}-{int(month):02d}"
        if year:
            return f"{int(year):04d}"
        return _truncate(_first(value.get("date"), value.get("text")), 30)
    if isinstance(value, (str, int)):
        return _truncate(value, 30)
    return None


def _clean_experience(value: Any, *, desc_limit: int = 450, max_items: int = 15) -> list[dict[str, Any]]:
    entries = value if isinstance(value, list) else ([value] if isinstance(value, dict) else [])
    flat: list[Any] = []
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("work"), list):
            flat.extend(entry["work"])
        else:
            flat.append(entry)
    result: list[dict[str, Any]] = []
    for entry in flat[:max_items]:
        if isinstance(entry, str):
            text = _truncate(entry, desc_limit)
            if text:
                result.append({"description": text})
            continue
        if not isinstance(entry, dict):
            continue
        item: dict[str, Any] = {}
        title = _truncate(_first(entry.get("title"), entry.get("position"), entry.get("role"), entry.get("jobTitle")), 160)
        company = _truncate(
            _first(entry.get("company"), entry.get("companyName"), entry.get("company_name"), entry.get("organization"), entry.get("employer")),
            160,
        )
        start = _date_point(_first(entry.get("startDate"), entry.get("start_date"), entry.get("start"), entry.get("startYear")))
        end = _date_point(_first(entry.get("endDate"), entry.get("end_date"), entry.get("end"), entry.get("endYear")))
        if end is None and (
            entry.get("current")
            or entry.get("isCurrent")
            or entry.get("present")
            or "endDate" in entry
            or "end_date" in entry
        ):
            end = "Presente"
        location = _truncate(entry.get("location"), 120)
        description = _truncate(_first(entry.get("description"), entry.get("summary")), desc_limit)
        if title:
            item["title"] = title
        if company:
            item["company"] = company
        if start:
            item["start"] = start
        if end:
            item["end"] = end
        if location:
            item["location"] = location
        if entry.get("employmentType"):
            item["employment_type"] = _truncate(entry.get("employmentType"), 40)
        if entry.get("jobFunction"):
            item["job_function"] = _truncate(entry.get("jobFunction"), 60)
        if entry.get("normalizedSeniority"):
            item["seniority"] = _truncate(entry.get("normalizedSeniority"), 40)
        if description:
            item["description"] = description
        if item:
            result.append(item)
    return result


def _clean_education(value: Any, *, max_items: int = 10) -> list[dict[str, Any]]:
    entries = value if isinstance(value, list) else ([value] if isinstance(value, dict) else [])
    result: list[dict[str, Any]] = []
    for entry in entries[:max_items]:
        if isinstance(entry, str):
            text = _truncate(entry, 200)
            if text:
                result.append({"school": text})
            continue
        if not isinstance(entry, dict):
            continue
        item: dict[str, Any] = {}
        school = _truncate(_first(entry.get("school"), entry.get("schoolName"), entry.get("school_name"), entry.get("institution"), entry.get("name")), 180)
        degree = _truncate(_first(entry.get("degreeName"), entry.get("degree"), entry.get("studyType"), entry.get("program")), 160)
        field = _truncate(_first(entry.get("fieldOfStudy"), entry.get("field_of_study"), entry.get("field")), 160)
        start = _date_point(_first(entry.get("startDate"), entry.get("start_date"), entry.get("startYear"), entry.get("start")))
        end = _date_point(_first(entry.get("endDate"), entry.get("end_date"), entry.get("endYear"), entry.get("end")))
        if school:
            item["school"] = school
        if degree:
            item["degree"] = degree
        if field:
            item["field"] = field
        if start:
            item["start"] = start
        if end:
            item["end"] = end
        if item:
            result.append(item)
    return result


def _clean_skills(value: Any, *, max_items: int = 40) -> list[str]:
    entries = value if isinstance(value, list) else ([value] if isinstance(value, str) else [])
    names: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            text = entry.strip()
        elif isinstance(entry, dict):
            text = str(_first(entry.get("name"), entry.get("skill"), entry.get("label"), entry.get("title")) or "").strip()
        else:
            text = ""
        if text and text not in names:
            names.append(text[:80])
        if len(names) >= max_items:
            break
    return names


def _clean_certifications(value: Any, *, max_items: int = 10) -> list[dict[str, Any]]:
    entries = value if isinstance(value, list) else []
    result: list[dict[str, Any]] = []
    for entry in entries[:max_items]:
        if isinstance(entry, str):
            text = _truncate(entry, 160)
            if text:
                result.append({"name": text})
            continue
        if not isinstance(entry, dict):
            continue
        item: dict[str, Any] = {}
        name = _truncate(_first(entry.get("name"), entry.get("title"), entry.get("certification")), 160)
        authority = _truncate(_first(entry.get("authority"), entry.get("issuer"), entry.get("organization")), 140)
        if name:
            item["name"] = name
        if authority:
            item["authority"] = authority
        if item:
            result.append(item)
    return result


def build_profile_context(profile: dict[str, Any], max_chars: int = 12000) -> dict[str, Any]:
    raw = profile.get("raw") if isinstance(profile.get("raw"), dict) else {}
    experience = _clean_experience(profile.get("experience") or raw.get("experience"))
    education = _clean_education(profile.get("education") or raw.get("education"))
    skills = _clean_skills(profile.get("skills") or raw.get("skills"))
    certifications = _clean_certifications(raw.get("certifications"))

    ctx: dict[str, Any] = {
        "person_id": str(_first(profile.get("person_id"), raw.get("personId")) or ""),
        "full_name": _truncate(_first(profile.get("full_name"), raw.get("fullName")), 160),
        "headline": _truncate(_first(profile.get("headline"), raw.get("headline")), 500),
        "about": _truncate(_first(profile.get("about"), raw.get("about")), 1800),
        "job_title": _truncate(_first(profile.get("job_title"), raw.get("jobTitle"), raw.get("primaryTitle")), 180),
        "company_name": _truncate(_first(profile.get("company_name"), raw.get("companyName"), raw.get("primaryCompany")), 180),
        "company_domain": _truncate(_first(profile.get("company_domain"), raw.get("companyDomain")), 120),
        "company_industry": _truncate(raw.get("companyIndustry"), 120),
        "company_employee_count": raw.get("companyEmployeeCount"),
        "company_founded": raw.get("companyFounded"),
        "company_description": _truncate(_first(raw.get("companyDescription"), raw.get("companyDescription")), 500),
        "location": _truncate(_first(profile.get("location"), raw.get("location"), raw.get("locality")), 160),
        "country_code": _truncate(_first(profile.get("country_code"), raw.get("countryCode")), 10),
        "industry": _truncate(raw.get("industry"), 120),
        "seniority": _truncate(raw.get("seniority"), 60),
        "job_title_normalized": _truncate(raw.get("jobTitleNormalized"), 120),
        "connections": _first(profile.get("connections"), raw.get("connectionsCount")),
        "followers": raw.get("followersCount"),
        "first_position_year": raw.get("firstPositionYear"),
        "inferred_salary": raw.get("inferredSalary"),
        "low_signal": raw.get("lowSignal"),
        "has_current_position": raw.get("hasCurrentPosition"),
        "updated_at": _first(profile.get("source_updated_at"), raw.get("updatedAt")),
        "experience": experience,
        "education": education,
        "skills": skills,
        "certifications": certifications,
    }
    ctx = {key: value for key, value in ctx.items() if value not in (None, "", [], {})}

    def size() -> int:
        return len(json.dumps(ctx, ensure_ascii=False, separators=(",", ":")))

    if size() > max_chars:
        if "about" in ctx:
            ctx["about"] = str(ctx["about"])[:1100]
        if "company_description" in ctx:
            ctx["company_description"] = str(ctx["company_description"])[:280]
        for item in ctx.get("experience", []):
            if isinstance(item, dict) and item.get("description"):
                item["description"] = str(item["description"])[:170]
        if len(ctx.get("experience", [])) > 10:
            ctx["experience"] = ctx["experience"][:10]
        if len(ctx.get("education", [])) > 7:
            ctx["education"] = ctx["education"][:7]
        if len(ctx.get("skills", [])) > 25:
            ctx["skills"] = ctx["skills"][:25]
        ctx.pop("certifications", None)

    if size() > max_chars:
        ctx.pop("about", None)
        ctx.pop("company_description", None)
        ctx.pop("company_website", None)
        for item in ctx.get("experience", []):
            if isinstance(item, dict):
                item.pop("description", None)
        if len(ctx.get("experience", [])) > 7:
            ctx["experience"] = ctx["experience"][:7]
        if len(ctx.get("education", [])) > 5:
            ctx["education"] = ctx["education"][:5]
        if len(ctx.get("skills", [])) > 15:
            ctx["skills"] = ctx["skills"][:15]

    while size() > max_chars and len(ctx.get("experience", [])) > 3:
        ctx["experience"] = ctx["experience"][:-1]
    while size() > max_chars and len(ctx.get("skills", [])) > 5:
        ctx["skills"] = ctx["skills"][:-1]
    if size() > max_chars and "skills" in ctx:
        ctx.pop("skills", None)
    if size() > max_chars and "education" in ctx:
        ctx.pop("education", None)
    if size() > max_chars and "headline" in ctx:
        ctx["headline"] = str(ctx["headline"])[:220]
    if size() > max_chars and "experience" in ctx:
        ctx.pop("experience", None)
    return ctx


def parse_analyses(content: str, expected_ids: set[str]) -> dict[str, dict[str, Any]]:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    data: Any = None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
            except (ValueError, TypeError):
                data = None
    if data is None:
        raise ValueError("La IA no devolvió JSON válido.")

    items: Any = None
    if isinstance(data, dict):
        if isinstance(data.get("analyses"), list):
            items = data["analyses"]
        else:
            collected = []
            for key, value in data.items():
                if isinstance(value, dict):
                    entry = dict(value)
                    entry.setdefault("person_id", key)
                    collected.append(entry)
            items = collected
    elif isinstance(data, list):
        items = data
    if not isinstance(items, list):
        raise ValueError("Formato de análisis inesperado.")

    parsed: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = _first(item.get("person_id"), item.get("personId"))
        person_id = str(raw_id).strip() if raw_id is not None else ""
        if not person_id or person_id not in expected_ids:
            continue
        raw_probability = _first(item.get("probability"), item.get("probabilidad"), item.get("score"))
        try:
            probability = int(round(float(raw_probability)))
        except (TypeError, ValueError):
            continue
        probability = max(0, min(100, probability))
        reason = _truncate(_first(item.get("reason"), item.get("why")), 1500)
        if not reason:
            continue
        brief = _truncate(_first(item.get("profile_brief"), item.get("brief"), item.get("summary")), 600)

        factors: list[dict[str, str]] = []
        raw_factors = item.get("factors")
        if isinstance(raw_factors, list):
            for factor in raw_factors[:5]:
                if isinstance(factor, dict):
                    label = _truncate(_first(factor.get("label"), factor.get("name")), 100)
                    detail = _truncate(_first(factor.get("detail"), factor.get("description")), 400)
                    impact = str(factor.get("impact") or "neutral").strip().lower()
                    if impact not in {"positive", "neutral", "negative"}:
                        impact = "neutral"
                    if label or detail:
                        factors.append({"label": label or "Factor", "impact": impact, "detail": detail or ""})
                elif isinstance(factor, str) and factor.strip():
                    factors.append({"label": "Factor", "impact": "neutral", "detail": factor.strip()[:400]})

        risk_flags: list[str] = []
        raw_flags = item.get("risk_flags")
        if isinstance(raw_flags, list):
            for flag in raw_flags[:3]:
                text_flag = _truncate(flag, 300)
                if text_flag:
                    risk_flags.append(text_flag)

        parsed[person_id] = {
            "person_id": person_id,
            "probability": probability,
            "profile_brief": brief,
            "reason": reason,
            "factors": factors,
            "risk_flags": risk_flags,
            "raw": item,
        }
    return parsed


class AIService:
    def __init__(
        self,
        settings: Settings,
        *,
        repo_factory: Callable[[], Repository],
        client_factory: Callable[[], OpenRouterClient],
        max_workers: int = 1,
    ):
        self.settings = settings
        self._repo_factory = repo_factory
        self._client_factory = client_factory
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="prospecta-ai")
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=False)

    # -------------------------------------------------------------- prompt/config
    def _prompt_path(self) -> Path:
        path = Path(self.settings.ai_prompt_path)
        return path if path.is_absolute() else BASE_DIR / path

    def _internal_prompt_path(self) -> Path:
        # Vive junto al código (no en el volumen editable) para que se actualice con la imagen.
        return BASE_DIR / "app" / "internal_prompt.md"

    def _criteria_answers_path(self) -> Path:
        path = Path(self.settings.ai_criteria_path)
        return path if path.is_absolute() else BASE_DIR / path

    @staticmethod
    def _write_text_atomic(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def get_criteria(self) -> dict[str, Any]:
        answers_path = self._criteria_answers_path()
        answers = dict(DEFAULT_ANSWERS)
        updated_at: str | None = None
        if answers_path.exists():
            try:
                raw = json.loads(answers_path.read_text(encoding="utf-8"))
                answers = normalize_answers(raw)
                updated_at = datetime.fromtimestamp(answers_path.stat().st_mtime, tz=timezone.utc).isoformat()
            except Exception:  # noqa: BLE001
                answers = dict(DEFAULT_ANSWERS)
        return {
            "questions": QUESTIONS,
            "answers": answers,
            "updated_at": updated_at,
        }

    def save_criteria(self, raw_answers: dict[str, Any]) -> dict[str, Any]:
        answers = normalize_answers(raw_answers)
        answers_path = self._criteria_answers_path()
        prompt_path = self._prompt_path()
        try:
            self._write_text_atomic(
                answers_path,
                json.dumps(answers, ensure_ascii=False, indent=2) + "\n",
            )
            self._write_text_atomic(prompt_path, build_criteria_markdown(answers))
        except OSError as exc:
            raise ConfigError(f"No se pudieron guardar los criterios: {exc}") from exc
        saved = self.get_criteria()
        try:
            prompt = self.load_prompt()
            saved["hash"] = prompt["hash"]
            saved["updated_at"] = prompt["updated_at"]
        except ConfigError:
            pass
        saved["saved"] = True
        logger.info("ai.criteria_saved answers_path=%s prompt_path=%s", answers_path.name, prompt_path.name)
        return saved

    def load_prompt(self) -> dict[str, Any]:
        path = self._prompt_path()
        if not path.exists() or not path.is_file():
            raise ConfigError(
                f"No se encontró el archivo de criterios en '{self.settings.ai_prompt_path}'. "
                "Crea el archivo o ajusta AI_PROMPT_PATH en .env."
            )
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ConfigError(f"No se pudo leer los criterios de IA: {exc}") from exc
        if not text:
            raise ConfigError("Los criterios de IA están vacíos.")

        internal_path = self._internal_prompt_path()
        try:
            internal_text = internal_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise ConfigError(f"No se pudo leer la configuración interna de IA: {exc}") from exc
        if not internal_text:
            raise ConfigError("La configuración interna de IA está vacía.")

        if "{{CRITERIOS}}" in internal_text:
            system_prompt = internal_text.replace("{{CRITERIOS}}", text)
        else:
            system_prompt = internal_text + "\n\n## Criterios de evaluación del negocio\n\n" + text

        stat = path.stat()
        combined_hash = hashlib.sha256((internal_text + "\n\n" + text).encode("utf-8")).hexdigest()
        return {
            "text": text,
            "system_prompt": system_prompt,
            "hash": combined_hash,
            "path": self.settings.ai_prompt_path,
            "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        }

    def _require_ready(self) -> dict[str, Any]:
        if not self.settings.database_configured:
            raise ConfigError("PostgreSQL no está configurado: falta DATABASE_URL en .env.")
        if not self.settings.openrouter_configured:
            raise ConfigError("OpenRouter no está configurado: define OPENROUTER_API_KEY en .env.")
        return self.load_prompt()

    def get_prompt(self) -> dict[str, Any]:
        return self.load_prompt()

    def save_prompt(self, content: str) -> dict[str, Any]:
        text = (content or "").replace("\r\n", "\n").strip()
        if len(text) < 40:
            raise FilterError("El prompt es demasiado corto. Escribe las instrucciones completas para la IA.")
        path = self._prompt_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(text + "\n", encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:
            raise ConfigError(f"No se pudo guardar el prompt: {exc}") from exc
        saved = self.load_prompt()
        logger.info("ai.prompt_saved path=%s hash=%s", saved["path"], saved["hash"][:12])
        return saved

    # ------------------------------------------------------------------ estimation
    def _estimate_contexts(self, prompt_text: str, profiles: list[dict[str, Any]]) -> dict[str, Any]:
        if not profiles:
            return {"estimated_cost_usd": 0.0, "estimated_input_tokens": 0, "estimated_output_tokens": 0, "batches": 0}
        batch_size = max(1, self.settings.ai_batch_size)
        batches = math.ceil(len(profiles) / batch_size)
        chars = 0
        for profile in profiles:
            ctx = build_profile_context(profile, self.settings.ai_max_profile_chars)
            chars += len(json.dumps(ctx, ensure_ascii=False, separators=(",", ":")))
        profile_tokens = math.ceil(chars / 3.4)
        prompt_tokens = math.ceil(len(prompt_text) / 3.4)
        input_tokens = profile_tokens + batches * (prompt_tokens + 60)
        output_tokens = min(
            max(1, batches) * self.settings.ai_max_output_tokens,
            len(profiles) * 280 + batches * 80,
        )
        cost = (
            input_tokens * self.settings.openrouter_input_price_per_1m / 1_000_000
            + output_tokens * self.settings.openrouter_output_price_per_1m / 1_000_000
        )
        return {
            "estimated_cost_usd": round(cost, 6),
            "estimated_input_tokens": input_tokens,
            "estimated_output_tokens": output_tokens,
            "batches": batches,
        }

    def get_status(self) -> dict[str, Any]:
        prompt_text: str | None = None
        prompt_hash: str | None = None
        prompt_updated_at: str | None = None
        prompt_error: str | None = None
        prompt_path = self.settings.ai_prompt_path
        try:
            prompt = self.load_prompt()
            prompt_text = prompt["system_prompt"]
            prompt_hash = prompt["hash"]
            prompt_updated_at = prompt["updated_at"]
            prompt_path = prompt["path"]
        except ConfigError as exc:
            prompt_error = str(exc)

        stats = {
            "total_profiles": 0,
            "analyzed_any": 0,
            "analyzed_current": 0,
            "failed_count": 0,
            "total_ai_cost_usd": 0.0,
        }
        db_error: str | None = None
        pending_rows: list[dict[str, Any]] = []
        if self.settings.database_configured:
            try:
                with self._repo_factory() as repo:
                    stats = repo.get_ai_stats(prompt_hash)
                    if prompt_hash and prompt_text is not None:
                        pending_rows = repo.list_profiles_for_ai(
                            prompt_hash,
                            limit=self.settings.ai_max_profiles_per_run,
                        )
            except Exception as exc:  # noqa: BLE001
                db_error = str(exc)

        if prompt_hash and prompt_text is not None:
            analyzed_count = stats["analyzed_current"]
            pending_count = max(0, stats["total_profiles"] - stats["analyzed_current"])
            estimate = self._estimate_contexts(prompt_text, pending_rows)
        elif prompt_error:
            # Sin prompt válido no se puede analizar; se informa el total sin analizar.
            analyzed_count = stats["analyzed_any"]
            pending_count = max(0, stats["total_profiles"] - stats["analyzed_any"])
            estimate = {"estimated_cost_usd": 0.0, "estimated_input_tokens": 0, "estimated_output_tokens": 0, "batches": 0}
        else:
            analyzed_count = stats["analyzed_current"]
            pending_count = max(0, stats["total_profiles"] - stats["analyzed_current"])
            estimate = {"estimated_cost_usd": 0.0, "estimated_input_tokens": 0, "estimated_output_tokens": 0, "batches": 0}

        with self._lock:
            active_job = next(
                (self._copy_job(job) for job in self._jobs.values() if job["status"] in {"queued", "running"}),
                None,
            )
        return {
            "configured": self.settings.openrouter_configured,
            "database_configured": self.settings.database_configured,
            "model": self.settings.openrouter_model,
            "prompt_path": prompt_path,
            "prompt_hash": prompt_hash,
            "prompt_updated_at": prompt_updated_at,
            "prompt_error": prompt_error,
            "database_error": db_error,
            "total_profiles": stats["total_profiles"],
            "analyzed_count": analyzed_count,
            "analyzed_any_count": stats["analyzed_any"],
            "failed_count": stats["failed_count"],
            "pending_count": pending_count,
            "to_analyze_count": len(pending_rows),
            "remaining_count": max(0, pending_count - len(pending_rows)),
            "batch_size": self.settings.ai_batch_size,
            "max_profiles_per_run": self.settings.ai_max_profiles_per_run,
            "estimated_cost_usd": estimate["estimated_cost_usd"],
            "estimated_input_tokens": estimate["estimated_input_tokens"],
            "estimated_output_tokens": estimate["estimated_output_tokens"],
            "batches": estimate["batches"],
            "total_ai_cost_usd": stats["total_ai_cost_usd"],
            "input_price_per_1m_usd": self.settings.openrouter_input_price_per_1m,
            "output_price_per_1m_usd": self.settings.openrouter_output_price_per_1m,
            "active_job": active_job,
        }

    # ------------------------------------------------------------------ start job
    @staticmethod
    def _copy_job(job: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in job.items() if key not in {"prompt_text"}}

    def start_analysis(
        self,
        *,
        profile_ids: list[str] | None = None,
        search_id: str | None = None,
        force: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        prompt = self._require_ready()
        prompt_hash = prompt["hash"]
        clean_search_id: str | None = None
        if search_id:
            try:
                clean_search_id = str(uuid.UUID(str(search_id)))
            except (ValueError, TypeError, AttributeError) as exc:
                raise FilterError("La búsqueda indicada no es válida.") from exc
        cap = max(1, self.settings.ai_max_profiles_per_run)
        if limit is not None:
            try:
                cap = min(cap, max(1, int(limit)))
            except (TypeError, ValueError):
                pass

        clean_ids: list[str] | None = None
        if profile_ids:
            clean_ids = []
            for raw_id in profile_ids:
                try:
                    clean_ids.append(str(uuid.UUID(str(raw_id))))
                except (ValueError, TypeError, AttributeError):
                    continue
            if not clean_ids:
                raise FilterError("Los perfiles indicados no son válidos.")

        with self._lock:
            for job in self._jobs.values():
                if job["status"] in {"queued", "running"}:
                    raise FilterError("Ya hay un análisis con IA en curso. Espera a que termine.")

        with self._repo_factory() as repo:
            rows = repo.list_profiles_for_ai(
                prompt_hash,
                profile_ids=clean_ids,
                search_id=clean_search_id,
                force=force,
                limit=cap,
            )
        if not rows:
            if clean_ids:
                raise FilterError("El perfil no existe o ya está analizado con el prompt actual.")
            if force:
                raise FilterError("No hay perfiles en la base de datos para analizar.")
            raise FilterError("No hay perfiles pendientes por analizar.")

        job_id = str(uuid.uuid4())
        now = _now_iso()
        job: dict[str, Any] = {
            "id": job_id,
            "status": "queued",
            "total": len(rows),
            "processed": 0,
            "analyzed": 0,
            "failed": 0,
            "batches_total": math.ceil(len(rows) / max(1, self.settings.ai_batch_size)),
            "batches_done": 0,
            "cost_usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "model": self.settings.openrouter_model,
            "prompt_hash": prompt_hash,
            "prompt_path": prompt["path"],
            "prompt_updated_at": prompt["updated_at"],
            "error": None,
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
        }
        with self._lock:
            self._jobs[job_id] = job
        logger.info(
            "ai.job_started id=%s profiles=%s batches=%s model=%s prompt_hash=%s",
            job_id,
            len(rows),
            job["batches_total"],
            self.settings.openrouter_model,
            prompt_hash[:12],
        )
        self._executor.submit(self._run_job, job_id, rows, prompt["system_prompt"], prompt_hash, prompt["path"])
        return self._copy_job(job)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return self._copy_job(job) if job else None

    def _patch_job(self, job_id: str, **patch: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.update(patch)
            job["updated_at"] = _now_iso()

    # -------------------------------------------------------------------- run job
    def _call_model(
        self,
        client: Any,
        prompt_text: str,
        contexts: list[dict[str, Any]],
    ) -> tuple[str, dict[str, int], float, str | None]:
        max_tokens = min(
            self.settings.ai_max_output_tokens,
            max(900, len(contexts) * 1100 + 400),
        )
        user_payload = json.dumps({"profiles": contexts}, ensure_ascii=False, separators=(",", ":"))
        messages = [
            {"role": "system", "content": prompt_text},
            {
                "role": "user",
                "content": "Analiza todos los perfiles del siguiente JSON y responde SOLO con el JSON solicitado:\n"
                + user_payload,
            },
        ]
        response = client.chat_completion(
            messages,
            max_tokens=max_tokens,
            temperature=self.settings.ai_temperature,
        )
        usage = response.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        cost = usage.get("cost_usd")
        if cost is None:
            cost = (
                prompt_tokens * self.settings.openrouter_input_price_per_1m / 1_000_000
                + completion_tokens * self.settings.openrouter_output_price_per_1m / 1_000_000
            )
        return (
            str(response.get("content") or ""),
            {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
            float(cost),
            response.get("finish_reason"),
        )

    def _analyze_batch(
        self,
        client: Any,
        prompt_text: str,
        batch_rows: list[dict[str, Any]],
    ) -> tuple[dict[str, dict[str, Any]], dict[str, str], dict[str, Any]]:
        expected_ids = [str(row["person_id"]) for row in batch_rows]
        contexts_by_id: dict[str, dict[str, Any]] = {}
        ordered_contexts: list[dict[str, Any]] = []
        for row in batch_rows:
            pid = str(row["person_id"])
            ctx = build_profile_context(row, self.settings.ai_max_profile_chars)
            ctx["person_id"] = pid
            contexts_by_id[pid] = ctx
            ordered_contexts.append(ctx)

        totals = {"prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0, "calls": 0}

        def attempt(ids: list[str]) -> tuple[dict[str, dict[str, Any]], str | None]:
            content, usage, cost, finish_reason = self._call_model(
                client,
                prompt_text,
                [contexts_by_id[pid] for pid in ids],
            )
            totals["prompt_tokens"] += usage["prompt_tokens"]
            totals["completion_tokens"] += usage["completion_tokens"]
            totals["cost_usd"] += cost
            totals["calls"] += 1
            try:
                parsed = parse_analyses(content, set(ids))
                error = None
            except ValueError as exc:
                parsed = {}
                error = str(exc)
            if finish_reason == "length":
                error = ((error + " ") if error else "") + "La respuesta de la IA se cortó por longitud."
            return parsed, error

        results: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}

        def recover(ids: list[str], depth: int) -> None:
            if not ids:
                return
            parsed, error = attempt(ids)
            results.update(parsed)
            missing = [pid for pid in ids if pid not in results]
            if not missing:
                return
            if depth >= 2:
                for pid in missing:
                    errors[pid] = error or "La IA no devolvió análisis para este perfil."
                return
            # Si un lote falla o se corta, se divide en grupos más pequeños; si falta uno, se reintenta solo ese.
            if len(missing) > 1:
                mid = len(missing) // 2
                recover(missing[:mid], depth + 1)
                recover(missing[mid:], depth + 1)
            else:
                recover(missing, depth + 1)

        recover(expected_ids, 0)
        errors = {pid: err for pid, err in errors.items() if pid not in results}
        return results, errors, totals

    def _run_job(
        self,
        job_id: str,
        rows: list[dict[str, Any]],
        prompt_text: str,
        prompt_hash: str,
        prompt_path: str,
    ) -> None:
        self._patch_job(job_id, status="running")
        batch_size = max(1, self.settings.ai_batch_size)
        total_cost = 0.0
        total_input = 0
        total_output = 0
        analyzed_total = 0
        failed_total = 0
        processed_total = 0
        batches_done = 0
        try:
            with self._client_factory() as client:
                for start in range(0, len(rows), batch_size):
                    batch = rows[start : start + batch_size]
                    results, errors, totals = self._analyze_batch(client, prompt_text, batch)
                    total_cost += totals["cost_usd"]
                    total_input += totals["prompt_tokens"]
                    total_output += totals["completion_tokens"]
                    success_count = max(1, len(results))
                    cost_share = round(totals["cost_usd"] / success_count, 6) if results else 0.0
                    in_share = int(round(totals["prompt_tokens"] / success_count)) if results else 0
                    out_share = int(round(totals["completion_tokens"] / success_count)) if results else 0
                    now = _now_iso()

                    with self._repo_factory() as repo:
                        for row in batch:
                            pid = str(row["person_id"])
                            profile_db_id = str(row["id"])
                            if pid in results:
                                item = results[pid]
                                probability = item["probability"]
                                repo.upsert_ai_analysis(
                                    {
                                        "profile_id": profile_db_id,
                                        "status": "completed",
                                        "probability": probability,
                                        "band": band_for(probability),
                                        "profile_brief": item.get("profile_brief"),
                                        "reason": item["reason"],
                                        "factors": item.get("factors") or [],
                                        "risk_flags": item.get("risk_flags") or [],
                                        "model": self.settings.openrouter_model,
                                        "prompt_hash": prompt_hash,
                                        "error": None,
                                        "input_tokens": in_share,
                                        "output_tokens": out_share,
                                        "cost_usd": cost_share,
                                        "raw_response": item.get("raw") or item,
                                        "analyzed_at": now,
                                    }
                                )
                            else:
                                repo.upsert_ai_analysis(
                                    {
                                        "profile_id": profile_db_id,
                                        "status": "failed",
                                        "probability": None,
                                        "band": None,
                                        "profile_brief": None,
                                        "reason": None,
                                        "factors": [],
                                        "risk_flags": [],
                                        "model": self.settings.openrouter_model,
                                        "prompt_hash": prompt_hash,
                                        "error": errors.get(pid) or "La IA no devolvió análisis para este perfil.",
                                        "input_tokens": 0,
                                        "output_tokens": 0,
                                        "cost_usd": 0.0,
                                        "raw_response": None,
                                        "analyzed_at": now,
                                    }
                                )
                    analyzed_total += len(results)
                    failed_total += len(errors)
                    processed_total += len(batch)
                    batches_done += 1
                    self._patch_job(
                        job_id,
                        processed=processed_total,
                        analyzed=analyzed_total,
                        failed=failed_total,
                        batches_done=batches_done,
                        cost_usd=round(total_cost, 6),
                        input_tokens=total_input,
                        output_tokens=total_output,
                    )
            self._patch_job(
                job_id,
                status="completed",
                completed_at=_now_iso(),
                cost_usd=round(total_cost, 6),
                input_tokens=total_input,
                output_tokens=total_output,
            )
            logger.info(
                "ai.job_completed id=%s analyzed=%s failed=%s cost_usd=%.6f input_tokens=%s output_tokens=%s model=%s",
                job_id,
                analyzed_total,
                failed_total,
                total_cost,
                total_input,
                total_output,
                self.settings.openrouter_model,
            )
        except Exception as exc:  # noqa: BLE001
            message = str(exc) if isinstance(exc, (ProviderError, ConfigError, FilterError)) else f"Error inesperado: {exc}"
            self._patch_job(
                job_id,
                status="failed",
                error=message[:1500],
                completed_at=_now_iso(),
                processed=processed_total,
                analyzed=analyzed_total,
                failed=failed_total,
                cost_usd=round(total_cost, 6),
            )
            logger.exception("ai.job_failed id=%s error=%s", job_id, message)
