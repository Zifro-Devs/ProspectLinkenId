#!/bin/sh
set -eu

# Espera a PostgreSQL y aplica el esquema (idempotente) antes de arrancar la app.
python scripts/init_db.py

# Un solo worker: los jobs de búsqueda y análisis IA viven en memoria del proceso.
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers 1 \
    --proxy-headers \
    --forwarded-allow-ips='*'
