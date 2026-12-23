from __future__ import annotations

import time
from typing import Any, Callable

import httpx

from .errors import ProviderError


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _to_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


class OpenRouterClient:
    """Cliente mínimo de OpenRouter (Chat Completions) para DeepSeek y otros modelos."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://openrouter.ai/api/v1",
        *,
        timeout_seconds: float = 120.0,
        reasoning_enabled: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ):
        if not api_key:
            raise ProviderError("OpenRouter no está configurado: falta OPENROUTER_API_KEY.")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._reasoning_enabled = reasoning_enabled
        self._sleep = sleep
        self._max_retries = max(1, max_retries)
        self._client = httpx.Client(
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "HTTP-Referer": "http://localhost:8000",
                "X-Title": "Prospecta",
            },
            timeout=httpx.Timeout(timeout_seconds, connect=15.0),
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "OpenRouterClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _error_message(self, response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return (response.text or "").strip()[:400] or f"HTTP {response.status_code}"
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err.get("code") or err)
            if err:
                return str(err)
            return str(body.get("message") or body)[:400]
        return str(body)[:400]

    def _retry_delay(self, response: httpx.Response, attempt: int) -> float:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                return max(0.0, min(float(raw), 20.0))
            except ValueError:
                pass
        return min(2.0 * (2**attempt), 15.0)

    def chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        url = f"{self._base_url}/chat/completions"
        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": int(max_tokens),
            "usage": {"include": True},
            "reasoning": {"enabled": bool(self._reasoning_enabled)},
        }
        last_error = ""
        for attempt in range(self._max_retries):
            try:
                response = self._client.post(url, json=payload)
            except httpx.TimeoutException as exc:
                last_error = "tiempo de espera agotado"
                if attempt < self._max_retries - 1:
                    self._sleep(min(2.0 * (2**attempt), 10.0))
                    continue
                raise ProviderError(f"OpenRouter: {last_error} tras {self._max_retries} intentos.") from exc
            except httpx.HTTPError as exc:
                raise ProviderError(f"OpenRouter: error de conexión: {exc}") from exc

            if response.status_code in {429, 500, 502, 503, 504} and attempt < self._max_retries - 1:
                last_error = self._error_message(response)
                self._sleep(self._retry_delay(response, attempt))
                continue

            if response.status_code >= 400:
                message = self._error_message(response)
                if response.status_code == 401:
                    message = "API key inválida o ausente. Revisa OPENROUTER_API_KEY. " + message
                elif response.status_code == 402:
                    message = "Sin crédito suficiente en OpenRouter. " + message
                raise ProviderError(f"OpenRouter [{response.status_code}]: {message}")

            try:
                data = response.json()
            except ValueError as exc:
                raise ProviderError("OpenRouter: la respuesta no es JSON válido.") from exc
            if not isinstance(data, dict):
                raise ProviderError("OpenRouter: estructura de respuesta inesperada.")

            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                error = data.get("error")
                if isinstance(error, dict):
                    raise ProviderError(f"OpenRouter: {error.get('message') or error}")
                raise ProviderError("OpenRouter: la respuesta no contiene 'choices'.")
            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, list):
                content = "".join(
                    str(part.get("text") or "") for part in content if isinstance(part, dict)
                )
            if not isinstance(content, str) or not content.strip():
                raise ProviderError("OpenRouter: el modelo devolvió una respuesta vacía.")

            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            cost = _to_float(usage.get("cost"))
            return {
                "content": content,
                "finish_reason": choices[0].get("finish_reason") if isinstance(choices[0], dict) else None,
                "model": data.get("model") or self._model,
                "usage": {
                    "prompt_tokens": _to_int(usage.get("prompt_tokens")),
                    "completion_tokens": _to_int(usage.get("completion_tokens")),
                    "total_tokens": _to_int(usage.get("total_tokens")),
                    "cost_usd": cost,
                },
                "raw": data,
            }
        raise ProviderError(f"OpenRouter: no se pudo completar la solicitud: {last_error}")
