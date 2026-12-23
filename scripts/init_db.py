#!/usr/bin/env python3
"""Espera a que PostgreSQL esté disponible y aplica db/schema.sql (idempotente)."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import psycopg

BASE_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = BASE_DIR / "db" / "schema.sql"


def main() -> int:
    dsn = os.getenv("DATABASE_URL", "").strip()
    if not dsn:
        print("DATABASE_URL no está definida.", file=sys.stderr)
        return 1
    if not SCHEMA_PATH.exists():
        print(f"No se encontró el esquema: {SCHEMA_PATH}", file=sys.stderr)
        return 1

    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    attempts = int(os.getenv("DB_INIT_ATTEMPTS", "30"))
    delay = float(os.getenv("DB_INIT_DELAY_SECONDS", "2"))
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
                conn.execute(schema)
            print("Base de datos lista: esquema aplicado correctamente.")
            return 0
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            print(f"Esperando a la base de datos ({attempt}/{attempts})...", flush=True)
            time.sleep(delay)

    print(f"No se pudo inicializar la base de datos: {last_error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
