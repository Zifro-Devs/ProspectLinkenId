from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable

from .apify_client import (
    ApifyClient,
    compact_run_summary,
    extract_instant_cost,
    extract_run_cost,
)
from .config import Settings
from .errors import AppError, ConfigError, FilterError, SearchExecutionError
from .filters import (
    EstimateRequest,
    Filters,
    SearchRequest,
    build_actor_input,
    build_count_input,
    people_mode_errors,
    semantic_filter_errors,
)
from .normalizer import is_person_row, normalize_profile
from .repository import Repository

logger = logging.getLogger("prospecta.service")

MAX_EXCLUDE_DATASETS = 1000


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return None


def _extract_count_total(items: list[Any], summary: dict[str, Any]) -> int | None:
    for source in (summary,):
        for key in ("total", "totalCount", "count", "people", "matches", "totalPeople", "results"):
            value = _to_int(source.get(key))
            if value is not None:
                return value
    count_values: list[int] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("count", "total", "people", "matches", "peopleCount"):
            value = _to_int(item.get(key))
            if value is not None:
                count_values.append(value)
                break
    if count_values:
        return sum(count_values)
    return None


class SearchService:
    def __init__(
        self,
        settings: Settings,
        *,
        repo_factory: Callable[[], Repository],
        apify_factory: Callable[[], ApifyClient],
        max_workers: int = 2,
    ):
        self.settings = settings
        self._repo_factory = repo_factory
        self._apify_factory = apify_factory
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="prospecta-search")

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=False)

    # ------------------------------------------------------------------- helpers
    def _require_database(self) -> None:
        if not self.settings.database_configured:
            raise ConfigError(
                "PostgreSQL no está configurado. Define DATABASE_URL en .env y crea las tablas con db/schema.sql."
            )

    def _require_apify(self) -> None:
        if not self.settings.apify_configured:
            raise ConfigError("Apify no está configurado. Define APIFY_API_TOKEN en .env.")

    def _resolve_mode(self, mode: str | None) -> str:
        resolved = (mode or self.settings.default_execution_mode or "run").strip().lower()
        if resolved not in {"run", "instant"}:
            raise FilterError("Modo de ejecución inválido.")
        return resolved

    def _estimate_cost(self, requested_count: int) -> float:
        return round(requested_count * self.settings.profile_price_per_1000_usd / 1000.0, 6)

    def _instant_summary_warnings(self, summary: dict[str, Any]) -> list[str]:
        warnings: list[str] = []
        if summary.get("capped") is not None:
            warnings.append(f"Apify limitó la cantidad a {summary.get('capped')} perfiles.")
        if summary.get("hasMore"):
            warnings.append(
                "Apify indica que hay más resultados disponibles (hasMore=true). "
                "Usa ejecución estándar con una cantidad mayor para obtener más perfiles."
            )
        return warnings

    # ------------------------------------------------------------ estimate/count
    def estimate(self, req: EstimateRequest) -> dict[str, Any]:
        filters = req.filters
        mode = self._resolve_mode(req.execution_mode)
        errors: list[str] = []
        warnings: list[str] = []

        errors.extend(semantic_filter_errors(filters, require_who=False))
        errors.extend(people_mode_errors(filters))
        if req.requested_count > self.settings.max_requested_count:
            errors.append(
                f"Puedes buscar como máximo {self.settings.max_requested_count} clientes por búsqueda."
            )
        if req.requested_count > self.settings.profile_tier_cap:
            errors.append(
                f"El tier 'profile' admite como máximo {self.settings.profile_tier_cap} perfiles por ejecución."
            )
        if mode == "instant":
            if req.requested_count > self.settings.instant_cap:
                errors.append(
                    f"Instant API admite un máximo de {self.settings.instant_cap} perfiles por solicitud "
                    f"(pediste {req.requested_count}). Usa la ejecución estándar para cantidades mayores."
                )
            warnings.append(
                "Instant API no admite excludeDatasets: la exclusión en origen usa excludePersonIds "
                "con los person_id ya guardados localmente."
            )
        else:
            warnings.append(
                "La ejecución estándar guarda el dataset_id en PostgreSQL y lo envía en excludeDatasets "
                "para que Apify omita personas de búsquedas anteriores."
            )

        exclusion_datasets = 0
        exclusion_person_ids = 0
        if self.settings.database_configured:
            try:
                with self._repo_factory() as repo:
                    exclusion_datasets = len(repo.get_all_dataset_ids())
                    exclusion_person_ids = len(
                        repo.get_all_person_ids(limit=self.settings.max_exclude_person_ids)
                    )
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"No se pudo consultar el historial en PostgreSQL: {exc}")
        else:
            warnings.append("PostgreSQL no está configurado: no hay deduplicación local ni historial.")

        actor_input_preview = build_actor_input(filters, req.requested_count)
        if mode == "run" and exclusion_datasets:
            actor_input_preview["excludeDatasets"] = [f"<{exclusion_datasets} dataset_id(s) guardados>"]
        if exclusion_person_ids:
            actor_input_preview["excludePersonIds"] = [f"<{exclusion_person_ids} person_id(s) guardados>"]

        return {
            "requested_count": req.requested_count,
            "execution_mode": mode,
            "estimated_cost_usd": self._estimate_cost(req.requested_count),
            "price_per_1000_usd": self.settings.profile_price_per_1000_usd,
            "price_per_profile_usd": round(self.settings.profile_price_per_1000_usd / 1000.0, 6),
            "profile_detail": "profile",
            "instant_cap": self.settings.instant_cap,
            "profile_tier_cap": self.settings.profile_tier_cap,
            "exclusions": {
                "datasets": exclusion_datasets if mode == "run" else 0,
                "person_ids": exclusion_person_ids,
                "datasets_available": exclusion_datasets,
            },
            "warnings": warnings,
            "errors": errors,
            "actor_input_preview": actor_input_preview,
        }

    def count_preview(self, filters: Filters) -> dict[str, Any]:
        self._require_apify()
        payload = build_count_input(filters)
        with self._apify_factory() as apify:
            data = apify.instant_count(payload)
        items = data.get("items") if isinstance(data.get("items"), list) else []
        summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        cost = extract_instant_cost(summary)
        return {
            "total": _extract_count_total(items, summary),
            "items": items[:30],
            "summary": summary,
            "cost_usd": cost,
            "actor_input": payload,
        }

    # -------------------------------------------------------------- create search
    def create_search(self, req: SearchRequest) -> dict[str, Any]:
        self._require_database()
        self._require_apify()

        mode = self._resolve_mode(req.execution_mode)
        errors = semantic_filter_errors(req.filters, require_who=True)
        if req.requested_count > self.settings.max_requested_count:
            errors.append(
                f"Puedes buscar como máximo {self.settings.max_requested_count} clientes por búsqueda."
            )
        if req.requested_count > self.settings.profile_tier_cap:
            errors.append(
                f"El tier 'profile' admite como máximo {self.settings.profile_tier_cap} perfiles por ejecución."
            )
        if mode == "instant" and req.requested_count > self.settings.instant_cap:
            errors.append(
                f"Instant API admite un máximo de {self.settings.instant_cap} perfiles por solicitud "
                f"(pediste {req.requested_count}). Usa la ejecución estándar."
            )
        if errors:
            raise FilterError(" ".join(errors))
        if not req.confirm_estimate:
            raise FilterError(
                "Debes confirmar la estimación de costo antes de ejecutar la búsqueda. "
                "La estimación se muestra en el panel de control de costo."
            )

        estimated_cost = self._estimate_cost(req.requested_count)
        base_input = build_actor_input(req.filters, req.requested_count)
        actor_input = dict(base_input)

        with self._repo_factory() as repo:
            dataset_ids = repo.get_all_dataset_ids()
            person_ids = repo.get_all_person_ids(limit=self.settings.max_exclude_person_ids)

        summary: dict[str, Any] = {
            "estimated_cost_usd": estimated_cost,
            "price_per_1000_usd": self.settings.profile_price_per_1000_usd,
            "exclusions_planned": {
                "datasets": len(dataset_ids) if mode == "run" else 0,
                "person_ids": len(person_ids),
            },
            "mode": mode,
        }
        warnings: list[str] = []

        if mode == "instant":
            if person_ids:
                actor_input["excludePersonIds"] = person_ids[: self.settings.max_exclude_person_ids]
            warnings.append(
                "Instant API no permite excludeDatasets; se enviaron excludePersonIds de perfiles ya guardados."
            )
        else:
            if dataset_ids:
                if len(dataset_ids) > MAX_EXCLUDE_DATASETS:
                    warnings.append(
                        f"Se enviaron los {MAX_EXCLUDE_DATASETS} dataset_id más recientes de {len(dataset_ids)} "
                        "como excludeDatasets."
                    )
                actor_input["excludeDatasets"] = dataset_ids[:MAX_EXCLUDE_DATASETS]
            if person_ids:
                actor_input["excludePersonIds"] = person_ids[: self.settings.max_exclude_person_ids]

        if warnings:
            summary["warnings"] = warnings
        summary["exclusions_planned"]["datasets_truncated"] = mode == "run" and len(dataset_ids) > MAX_EXCLUDE_DATASETS

        search_id = str(uuid.uuid4())
        row = {
            "id": search_id,
            "filters": req.filters.model_dump(),
            "actor_input": base_input,
            "requested_count": req.requested_count,
            "returned_count": 0,
            "delivered_count": 0,
            "skipped_count": 0,
            "estimated_cost_usd": estimated_cost,
            "cost_usd": None,
            "status": "pending",
            "execution_mode": mode,
            "error": None,
            "summary": summary,
            "created_at": _now_iso(),
        }
        with self._repo_factory() as repo:
            stored = repo.insert_search(row)

        logger.info(
            "search.created id=%s mode=%s requested=%s estimated_usd=%s exclude_datasets=%s exclude_person_ids=%s",
            search_id,
            mode,
            req.requested_count,
            estimated_cost,
            len(actor_input.get("excludeDatasets") or []),
            len(actor_input.get("excludePersonIds") or []),
        )
        self._executor.submit(self.execute_search, search_id, actor_input, mode, req.requested_count)
        return stored

    # -------------------------------------------------------------- run search
    def execute_search(
        self,
        search_id: str,
        actor_input: dict[str, Any],
        execution_mode: str,
        requested_count: int,
    ) -> None:
        cost_usd: float | None = None
        run_id: str | None = None
        dataset_id: str | None = None
        apify_summary: dict[str, Any] | None = None
        last_run: dict[str, Any] = {}
        final_run: dict[str, Any] = {}
        warnings: list[str] = []
        stage = "inicio"
        try:
            with self._repo_factory() as repo:
                repo.update_search(search_id, {"status": "running"})

            with self._apify_factory() as apify:
                if execution_mode == "instant":
                    stage = "instant_api"
                    response = apify.instant_search(actor_input)
                    items = response["items"]
                    apify_summary = response["summary"]
                    cost_usd = extract_instant_cost(apify_summary)
                    warnings.extend(self._instant_summary_warnings(apify_summary))
                    logger.info("search.instant_completed id=%s items=%s cost_usd=%s", search_id, len(items), cost_usd)
                else:
                    stage = "start_run"
                    run = apify.start_run(actor_input)
                    run_id = str(run.get("id"))
                    dataset_id = run.get("defaultDatasetId")
                    last_run = dict(run)
                    with self._repo_factory() as repo:
                        repo.update_search(
                            search_id,
                            {"apify_run_id": run_id, "apify_dataset_id": dataset_id},
                        )
                        if dataset_id:
                            repo.register_dataset(search_id, dataset_id)
                    logger.info("search.run_started id=%s run_id=%s dataset_id=%s", search_id, run_id, dataset_id)

                    stage = "wait_run"

                    def _on_update(update: dict[str, Any]) -> None:
                        last_run.clear()
                        last_run.update(update)

                    final_run = apify.wait_for_run(
                        run_id,
                        timeout_seconds=self.settings.run_timeout_seconds,
                        poll_interval_seconds=self.settings.poll_interval_seconds,
                        on_update=_on_update,
                    )
                    last_run = dict(final_run)
                    cost_usd = extract_run_cost(final_run)
                    apify_summary = compact_run_summary(final_run)
                    status = str(final_run.get("status") or "").upper()
                    if status != "SUCCEEDED":
                        exit_code = final_run.get("exitCode")
                        suffix = f" (exitCode {exit_code})" if exit_code is not None else ""
                        message = final_run.get("statusMessage") or "sin mensaje de estado"
                        raise SearchExecutionError(
                            f"La ejecución de Apify terminó con estado {status}: {message}{suffix}"
                        )
                    if not dataset_id:
                        dataset_id = final_run.get("defaultDatasetId")
                    if not dataset_id:
                        raise SearchExecutionError("La ejecución de Apify finalizó sin dataset de resultados.")
                    stage = "fetch_dataset"
                    items = apify.get_dataset_items(dataset_id)

            stage = "normalize"
            person_rows: list[dict[str, Any]] = []
            meta_rows: list[Any] = []
            invalid_rows = 0
            for item in items:
                if is_person_row(item):
                    normalized = normalize_profile(item, search_id=search_id)
                    if normalized:
                        person_rows.append(normalized)
                    else:
                        invalid_rows += 1
                else:
                    if isinstance(item, dict):
                        meta_rows.append(item)
                    else:
                        meta_rows.append({"value": item})

            returned_count = len(person_rows)
            duplicate_count = 0
            inserted_count = 0

            stage = "persist"
            with self._repo_factory() as repo:
                if person_rows:
                    person_ids = [r["person_id"] for r in person_rows]
                    profile_urls = [r["profile_url"] for r in person_rows if r.get("profile_url")]
                    existing_ids, existing_urls = repo.find_existing_keys(person_ids, profile_urls)
                    new_rows: list[dict[str, Any]] = []
                    for row in person_rows:
                        if row["person_id"] in existing_ids or (
                            row.get("profile_url") and row["profile_url"] in existing_urls
                        ):
                            duplicate_count += 1
                            continue
                        new_rows.append(row)
                    if new_rows:
                        inserted_count, local_skipped = repo.insert_profiles(new_rows)
                        duplicate_count += local_skipped

            notes_count = len(meta_rows)
            skipped_count = duplicate_count + notes_count + invalid_rows

            # Apify actualiza chargedEventCounts/usageTotalUsd de forma asíncrona
            # unos segundos después de SUCCEEDED; esperar brevemente para guardar el costo real.
            if execution_mode == "run" and run_id:
                stage = "settle_cost"
                final_run = self._settle_run_cost(run_id, final_run, max(returned_count, inserted_count))
                if final_run:
                    last_run = dict(final_run)
                    cost_usd = extract_run_cost(final_run) or cost_usd
                    apify_summary = compact_run_summary(final_run)

            summary_payload: dict[str, Any] = {
                "apify": apify_summary,
                "returned_count": returned_count,
                "skipped_existing": duplicate_count,
                "skipped_invalid": invalid_rows,
                "skipped_notes": notes_count,
                "notes": meta_rows[:50],
                "cost_usd": cost_usd,
                "warnings": warnings,
                "exclusions_applied": {
                    "datasets": len(actor_input.get("excludeDatasets") or []),
                    "person_ids": len(actor_input.get("excludePersonIds") or []),
                },
            }
            patch: dict[str, Any] = {
                "status": "completed",
                "returned_count": returned_count,
                "delivered_count": inserted_count,
                "skipped_count": skipped_count,
                "cost_usd": cost_usd,
                "completed_at": _now_iso(),
                "summary": summary_payload,
            }
            if dataset_id:
                patch["apify_dataset_id"] = dataset_id
            if run_id:
                patch["apify_run_id"] = run_id
            with self._repo_factory() as repo:
                repo.update_search(search_id, patch)

            logger.info(
                "search.completed id=%s mode=%s requested=%s returned=%s delivered=%s skipped=%s cost_usd=%s",
                search_id,
                execution_mode,
                requested_count,
                returned_count,
                inserted_count,
                skipped_count,
                cost_usd,
            )
        except Exception as exc:  # noqa: BLE001
            if cost_usd is None and last_run:
                cost_usd = extract_run_cost(last_run)
            if apify_summary is None and last_run:
                apify_summary = compact_run_summary(last_run)
            error_message = str(exc) if isinstance(exc, AppError) else f"Error inesperado en '{stage}': {exc}"
            logger.exception(
                "search.failed id=%s mode=%s stage=%s error=%s", search_id, execution_mode, stage, error_message
            )
            failure_summary: dict[str, Any] = {
                "stage": stage,
                "apify": apify_summary,
                "cost_usd": cost_usd,
                "warnings": warnings,
                "exclusions_applied": {
                    "datasets": len(actor_input.get("excludeDatasets") or []),
                    "person_ids": len(actor_input.get("excludePersonIds") or []),
                },
            }
            try:
                with self._repo_factory() as repo:
                    patch = {
                        "status": "failed",
                        "error": error_message[:2000],
                        "completed_at": _now_iso(),
                        "summary": failure_summary,
                    }
                    if cost_usd is not None:
                        patch["cost_usd"] = cost_usd
                    if run_id:
                        patch["apify_run_id"] = run_id
                    if dataset_id:
                        patch["apify_dataset_id"] = dataset_id
                    repo.update_search(search_id, patch)
            except Exception:  # noqa: BLE001
                logger.exception("search.failed_persist_error id=%s", search_id)

    def _settle_run_cost(
        self,
        run_id: str,
        run: dict[str, Any],
        expected_events: int,
    ) -> dict[str, Any]:
        if not run or expected_events <= 0:
            return run
        attempts = self.settings.cost_settle_attempts
        interval = self.settings.cost_settle_seconds
        if attempts <= 0:
            return run

        def person_events(value: dict[str, Any]) -> int:
            counts = value.get("chargedEventCounts") or {}
            if not isinstance(counts, dict):
                return 0
            total = 0
            for key, count in counts.items():
                if str(key).startswith("person-row"):
                    try:
                        total += int(count or 0)
                    except (TypeError, ValueError):
                        continue
            return total

        def settled(value: dict[str, Any]) -> bool:
            if person_events(value) < expected_events:
                return False
            usage = extract_run_cost(value)
            counts = value.get("chargedEventCounts") or {}
            pricing = value.get("pricingInfo") or {}
            events = {}
            if isinstance(pricing, dict):
                per_event = pricing.get("pricingPerEvent") or {}
                if isinstance(per_event, dict):
                    events = per_event.get("actorChargeEvents") or {}
            if isinstance(counts, dict) and isinstance(events, dict) and events and usage is not None:
                expected_cost = 0.0
                found_price = False
                for name, count in counts.items():
                    spec = events.get(name)
                    if not isinstance(spec, dict):
                        continue
                    try:
                        price = float(spec.get("eventPriceUsd"))
                        expected_cost += int(count or 0) * price
                        found_price = True
                    except (TypeError, ValueError):
                        continue
                # Apify actualiza chargedEventCounts antes que usageTotalUsd; esperar a que el costo lo cubra.
                if found_price and expected_cost > 0 and usage + 1e-9 < expected_cost:
                    return False
            return True

        current = run
        if settled(current):
            return current
        try:
            with self._apify_factory() as apify:
                for _ in range(attempts):
                    time.sleep(max(0.0, interval))
                    fresh = apify.get_run(run_id)
                    if fresh:
                        current = fresh
                    if settled(current):
                        break
        except Exception:  # noqa: BLE001
            logger.warning("No se pudo esperar la liquidación de costos del run %s", run_id, exc_info=True)
        return current

    def sync_search_costs(self, limit: int = 100) -> dict[str, Any]:
        """Relee el costo real de Apify para búsquedas anteriores (los eventos PPE se liquidan con retraso)."""
        self._require_database()
        self._require_apify()
        checked = 0
        changes: list[dict[str, Any]] = []
        with self._repo_factory() as repo:
            searches = repo.list_searches(limit=limit)
        with self._apify_factory() as apify:
            for search in searches:
                run_id = search.get("apify_run_id")
                if not run_id:
                    continue
                checked += 1
                try:
                    run = apify.get_run(str(run_id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("sync_cost.failed id=%s run=%s error=%s", search.get("id"), run_id, exc)
                    continue
                new_cost = extract_run_cost(run)
                if new_cost is None:
                    continue
                old_raw = search.get("cost_usd")
                old_cost = float(old_raw) if old_raw is not None else None
                if old_cost is not None and abs(old_cost - new_cost) < 1e-9:
                    continue
                new_summary = dict(search.get("summary") or {})
                new_summary["apify"] = compact_run_summary(run)
                new_summary["cost_usd"] = new_cost
                with self._repo_factory() as repo:
                    repo.update_search(search["id"], {"cost_usd": new_cost, "summary": new_summary})
                changes.append({"id": str(search["id"]), "from": old_cost, "to": new_cost})
        if changes:
            logger.info("sync_cost.updated count=%s changes=%s", len(changes), changes)
        return {"checked": checked, "updated": len(changes), "changes": changes}

    # -------------------------------------------------------------- read helpers
    def get_search_detail(self, search_id: str) -> dict[str, Any] | None:
        self._require_database()
        with self._repo_factory() as repo:
            search = repo.get_search(search_id)
            if not search:
                return None
            datasets = repo.list_search_datasets(search_id=search_id)
            search["dataset_ids"] = [d["dataset_id"] for d in datasets if d.get("dataset_id")]
            search["datasets"] = datasets
            return search

    def get_history(self, limit: int = 100) -> dict[str, Any]:
        self._require_database()
        with self._repo_factory() as repo:
            searches = repo.list_searches(limit=limit)
            datasets = repo.list_search_datasets(limit=5000)
            stats = repo.get_stats()
        datasets_by_search: dict[str, list[str]] = {}
        for ds in datasets:
            sid = ds.get("search_id")
            did = ds.get("dataset_id")
            if sid and did:
                datasets_by_search.setdefault(sid, []).append(did)
        for search in searches:
            search["dataset_ids"] = datasets_by_search.get(search.get("id"), [])
        return {"searches": searches, "stats": stats}

    def get_status(self) -> dict[str, Any]:
        apify_status: dict[str, Any] = {
            "configured": self.settings.apify_configured,
            "ok": False,
            "username": None,
            "plan": None,
            "credit_usd": None,
            "credit_label": None,
            "error": None,
        }
        if self.settings.apify_configured:
            try:
                with self._apify_factory() as apify:
                    account = apify.get_account()
                apify_status.update(account)
                apify_status["ok"] = True
            except Exception as exc:  # noqa: BLE001
                apify_status["error"] = str(exc)
        else:
            apify_status["error"] = "Falta APIFY_API_TOKEN en .env"

        database_status: dict[str, Any] = {
            "configured": self.settings.database_configured,
            "ok": False,
            "error": None,
        }
        if self.settings.database_configured:
            try:
                with self._repo_factory() as repo:
                    repo.ping()
                database_status["ok"] = True
            except Exception as exc:  # noqa: BLE001
                database_status["error"] = str(exc)
        else:
            database_status["error"] = "Falta DATABASE_URL en .env"

        return {
            "apify": apify_status,
            "database": database_status,
            "config": {
                "price_per_1000_usd": self.settings.profile_price_per_1000_usd,
                "price_per_profile_usd": round(self.settings.profile_price_per_1000_usd / 1000.0, 6),
                "instant_cap": self.settings.instant_cap,
                "profile_tier_cap": self.settings.profile_tier_cap,
                "default_execution_mode": self.settings.default_execution_mode,
                "default_requested_count": self.settings.default_requested_count,
                "max_requested_count": self.settings.max_requested_count,
                "max_exclude_person_ids": self.settings.max_exclude_person_ids,
            },
        }
