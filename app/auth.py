"""Autenticación simple por sesión firmada (usuario/contraseña en variables de entorno).

Para quitarla más adelante: eliminar este módulo, las rutas /login y /api/auth/*,
el middleware de main.py, el botón Salir y las variables APP_* / AUTH_*.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import time

SESSION_COOKIE = "prospecta_session"


def _signing_key(password: str, secret: str) -> bytes:
    # Incluye siempre la contraseña: si cambia APP_PASSWORD, las sesiones anteriores dejan de valer.
    material = f"{secret}|{password}" if secret else f"prospecta-auth|{password}"
    return hashlib.sha256(b"prospecta-session-v1:" + material.encode("utf-8")).digest()


def create_session_token(username: str, password: str, secret: str, hours: float = 24.0) -> tuple[str, int]:
    max_age = max(300, int(float(hours) * 3600))
    expires = int(time.time()) + max_age
    payload = f"{username}|{expires}".encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    signature = hmac.new(_signing_key(password, secret), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}", max_age


def verify_session_token(token: str | None, username: str, password: str, secret: str) -> bool:
    if not token or "." not in token:
        return False
    try:
        encoded, signature = token.rsplit(".", 1)
        expected = hmac.new(_signing_key(password, secret), encoded.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        user, expiry = payload.rsplit("|", 1)
        if not hmac.compare_digest(user, username):
            return False
        return int(expiry) > int(time.time())
    except Exception:  # noqa: BLE001
        return False


def check_credentials(username: str, password: str, expected_user: str, expected_password: str) -> bool:
    user_ok = hmac.compare_digest((username or "").strip().encode("utf-8"), expected_user.encode("utf-8"))
    pass_ok = hmac.compare_digest((password or "").encode("utf-8"), expected_password.encode("utf-8"))
    return bool(user_ok and pass_ok)


class LoginRateLimiter:
    """Limita intentos fallidos por IP en memoria (suficiente para un solo proceso)."""

    def __init__(self, max_attempts: int = 5, window_seconds: int = 600):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, ip: str, now: float) -> list[float]:
        return [t for t in self._failures.get(ip, []) if now - t < self.window_seconds]

    def is_blocked(self, ip: str) -> bool:
        with self._lock:
            now = time.time()
            recent = self._recent(ip, now)
            if recent:
                self._failures[ip] = recent
            else:
                self._failures.pop(ip, None)
            return len(recent) >= self.max_attempts

    def record_failure(self, ip: str) -> None:
        with self._lock:
            now = time.time()
            recent = self._recent(ip, now)
            recent.append(now)
            self._failures[ip] = recent

    def reset(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
