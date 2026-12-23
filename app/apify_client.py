from __future__ import annotations

import time
from typing import Any, Callable

import httpx

from .errors import ProviderError, SearchExecutionError

TERMINAL_RUN_STATUSES = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 6)
    if isinstance(value, str):
        try:
            return round(float(value.strip()), 6)
        except ValueError:
            return None
    return None


def extract_run_cost(run: dict[str, Any] | None) -> float | None:
    if not isinstance(run, dict):
        return None
    for key in ("usageTotalUsd", "totalCostUsd", "costUsd", "usage_total_usd"):
        value = _to_float(run.get(key))
        if value is not None:
            return value
    usage = run.get("usage")
    if isinstance(usage, dict):
        for key in ("totalUsd", "usageTotalUsd", "costUsd"):
            value = _to_float(usage.get(key))
            if value is not None:
                return value
    return None


def extract_instant_cost(summary: dict[str, Any] | None) -> float | None:
    if not isinstance(summary, dict):
        return None
    for key in ("costUsd", "usageTotalUsd", "cost", "totalCostUsd"):
        value = _to_float(summary.get(key))
        if value is not None:
            return value
    return None


def compact_run_summary(run: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "id",
        "actId",
        "status",
        "statusMessage",
        "exitCode",
        "startedAt",
        "finishedAt",
        "defaultDatasetId",
        "usageTotalUsd",
        "chargedEventCounts",
        "pricingInfo",
        "stats",
        "usage",
        "options",
    ]
    return {k: run.get(k) for k in keys if run.get(k) is not None}


class ApifyClient:
    """Cliente de Apify: Instant API + ejecuciones estándar + cuenta."""

    def __init__(
        self,
        token: str,
        api_base: str,
        instant_url: str,
        actor_slug: str,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_instant_retries: int = 3,
    ):
        if not token:
            raise ProviderError("Apify no está configurado: falta APIFY_API_TOKEN.")
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._instant_url = instant_url
        self._actor_slug = actor_slug
        self._sleep = sleep
        self._max_instant_retries = max_instant_retries
        self._client = httpx.Client(
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(300.0, connect=15.0),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ApifyClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _error_message(self, response: httpx.Response) -> tuple[str, str | None]:
        message = ""
        request_id: str | None = None
        try:
            body = response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                message = str(err.get("message") or err.get("type") or "")
            elif err:
                message = str(err)
            if not message:
                message = str(body.get("message") or body.get("detail") or "")
            request_id = body.get("requestId") or body.get("request_id")
        if not message:
            message = (response.text or "").strip()[:500] or f"HTTP {response.status_code}"
        if not request_id:
            request_id = response.headers.get("x-apify-request-id") or response.headers.get("x-request-id")
        return message, request_id

    def _retry_after(self, response: httpx.Response, attempt: int) -> float:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                return max(0.0, min(float(raw), 30.0))
            except ValueError:
                pass
        return min(5.0 * (2**attempt), 30.0)

    def _raise_response_error(self, response: httpx.Response, context: str) -> None:
        message, request_id = self._error_message(response)
        suffix = f" (requestId: {request_id})" if request_id else ""
        raise ProviderError(f"Apify {context} [{response.status_code}]: {message}{suffix}")

    def _post_instant(self, payload: dict[str, Any], context: str) -> dict[str, Any]:
        last_error: ProviderError | None = None
        for attempt in range(self._max_instant_retries):
            try:
                response = self._client.post(self._instant_url, json=payload)
            except httpx.TimeoutException as exc:
                raise ProviderError(
                    f"Apify {context}: tiempo de espera agotado (hasta 5 minutos). "
                    "Un reintento con la misma entrada es seguro y no duplica cobros."
                ) from exc
            except httpx.HTTPError as exc:
                raise ProviderError(f"Apify {context}: error de conexión: {exc}") from exc

            if response.status_code in {429, 503} and attempt < self._max_instant_retries - 1:
                delay = self._retry_after(response, attempt)
                last_error = ProviderError(
                    f"Apify {context} [{response.status_code}]: reintentando en {delay:.0f}s."
                )
                self._sleep(delay)
                continue

            if response.status_code >= 400:
                self._raise_response_error(response, context)

            try:
                data = response.json()
            except ValueError as exc:
                raise ProviderError(f"Apify {context}: la respuesta no es JSON válido.") from exc
            if not isinstance(data, dict):
                raise ProviderError(f"Apify {context}: estructura de respuesta inesperada.")
            return data
        raise last_error or ProviderError(f"Apify {context}: no se pudo completar la solicitud.")

    def instant_search(self, actor_input: dict[str, Any]) -> dict[str, Any]:
        data = self._post_instant(actor_input, "Instant API")
        if "items" not in data:
            raise ProviderError("Apify Instant API: la respuesta no incluye 'items'.")
        items = data.get("items")
        if not isinstance(items, list):
            raise ProviderError("Apify Instant API: 'items' no es una lista.")
        summary = data.get("summary")
        if summary is not None and not isinstance(summary, dict):
            summary = {"value": summary}
        return {"items": items, "summary": summary or {}, "raw_summary": data.get("summary")}

    def instant_count(self, actor_input: dict[str, Any]) -> dict[str, Any]:
        payload = dict(actor_input)
        payload["mode"] = "count"
        payload.pop("maxResults", None)
        payload.pop("profileDetail", None)
        payload.pop("excludeDatasets", None)
        return self._post_instant(payload, "conteo (Instant API)")

    def start_run(self, actor_input: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._api_base}/v2/acts/{self._actor_slug}/runs"
        try:
            response = self._client.post(url, json=actor_input)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Apify run: error de conexión: {exc}") from exc
        if response.status_code >= 400:
            self._raise_response_error(response, "inicio de ejecución")
        try:
            data = response.json().get("data")
        except (ValueError, AttributeError) as exc:
            raise ProviderError("Apify run: respuesta inválida al iniciar la ejecución.") from exc
        if not isinstance(data, dict) or not data.get("id"):
            raise ProviderError("Apify run: la respuesta no contiene el ID de la ejecución.")
        return data

    def get_run(self, run_id: str) -> dict[str, Any]:
        url = f"{self._api_base}/v2/actor-runs/{run_id}"
        try:
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Apify run: error de conexión al consultar estado: {exc}") from exc
        if response.status_code >= 400:
            self._raise_response_error(response, "consulta de ejecución")
        try:
            data = response.json().get("data")
        except (ValueError, AttributeError) as exc:
            raise ProviderError("Apify run: respuesta inválida al consultar la ejecución.") from exc
        if not isinstance(data, dict):
            raise ProviderError("Apify run: la respuesta no contiene datos de ejecución.")
        return data

    def wait_for_run(
        self,
        run_id: str,
        *,
        timeout_seconds: int,
        poll_interval_seconds: float,
        on_update: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + max(1, timeout_seconds)
        last_run: dict[str, Any] | None = None
        while True:
            run = self.get_run(run_id)
            last_run = run
            status = str(run.get("status") or "").upper()
            if on_update:
                on_update(run)
            if status in TERMINAL_RUN_STATUSES:
                return run
            if time.monotonic() >= deadline:
                message = run.get("statusMessage") or ""
                raise SearchExecutionError(
                    f"Tiempo de espera agotado ({timeout_seconds}s) para la ejecución {run_id}. "
                    f"Estado: {status}. {message}".strip()
                )
            self._sleep(max(0.5, poll_interval_seconds))

    def get_dataset_items(self, dataset_id: str, *, page_size: int = 1000) -> list[dict[str, Any]]:
        url = f"{self._api_base}/v2/datasets/{dataset_id}/items"
        items: list[dict[str, Any]] = []
        offset = 0
        while True:
            params = {
                "clean": "false",
                "format": "json",
                "limit": page_size,
                "offset": offset,
            }
            try:
                response = self._client.get(url, params=params)
            except httpx.HTTPError as exc:
                raise ProviderError(f"Apify dataset: error de conexión: {exc}") from exc
            if response.status_code >= 400:
                self._raise_response_error(response, "lectura de dataset")
            try:
                batch = response.json()
            except ValueError as exc:
                raise ProviderError("Apify dataset: la respuesta no es JSON válido.") from exc
            if not isinstance(batch, list):
                raise ProviderError("Apify dataset: se esperaba una lista de elementos.")
            items.extend(batch)
            if len(batch) < page_size:
                break
            offset += page_size
        return items

    def get_account(self) -> dict[str, Any]:
        url = f"{self._api_base}/v2/users/me"
        try:
            response = self._client.get(url)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Apify cuenta: error de conexión: {exc}") from exc
        if response.status_code >= 400:
            self._raise_response_error(response, "consulta de cuenta")
        try:
            data = response.json().get("data")
        except (ValueError, AttributeError) as exc:
            raise ProviderError("Apify cuenta: respuesta inválida.") from exc
        if not isinstance(data, dict):
            raise ProviderError("Apify cuenta: respuesta sin datos.")

        plan_raw = data.get("plan")
        plan_name: str | None = None
        plan_dict: dict[str, Any] = {}
        if isinstance(plan_raw, dict):
            plan_dict = plan_raw
            plan_name = plan_raw.get("name") or plan_raw.get("id") or plan_raw.get("title")
        elif isinstance(plan_raw, str):
            plan_name = plan_raw
        if not plan_name:
            plan_name = data.get("planName") or data.get("planId")

        available_keys = [
            "availableCreditUsd",
            "creditBalanceUsd",
            "remainingCreditUsd",
            "unusedCreditsUsd",
            "creditUsd",
            "creditsUsd",
        ]
        monthly_keys = ["monthlyUsageCreditsUsd", "monthlyCreditsUsd", "creditsPerMonthUsd"]

        credit_usd: float | None = None
        credit_label: str | None = None
        for source in (data, plan_dict):
            for key in available_keys:
                value = _to_float(source.get(key))
                if value is not None:
                    credit_usd = value
                    credit_label = "Crédito disponible"
                    break
            if credit_usd is not None:
                break
        if credit_usd is None:
            for source in (data, plan_dict):
                for key in monthly_keys:
                    value = _to_float(source.get(key))
                    if value is not None:
                        credit_usd = value
                        credit_label = "Crédito mensual del plan"
                        break
                if credit_usd is not None:
                    break

        return {
            "username": data.get("username"),
            "email": data.get("email"),
            "plan": plan_name,
            "credit_usd": credit_usd,
            "credit_label": credit_label,
        }
