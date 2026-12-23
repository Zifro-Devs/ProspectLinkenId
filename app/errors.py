from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str, *, details: Any = None):
        super().__init__(message)
        self.message = message
        self.details = details


class ConfigError(AppError):
    status_code = 503


class FilterError(AppError):
    status_code = 422


class ProviderError(AppError):
    status_code = 502


class SearchExecutionError(AppError):
    status_code = 502


class NotFoundError(AppError):
    status_code = 404
