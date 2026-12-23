#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v docker >/dev/null 2>&1; then
  echo "Error: Docker no está instalado. Ejecuta primero deploy/ec2-bootstrap.sh o instala Docker." >&2
  exit 1
fi

DOCKER="docker"
if ! docker info >/dev/null 2>&1; then
  if command -v sudo >/dev/null 2>&1 && sudo docker info >/dev/null 2>&1; then
    DOCKER="sudo docker"
  else
    echo "Error: no se puede acceder al daemon de Docker. Ejecuta con sudo o vuelve a iniciar sesión (grupo docker)." >&2
    exit 1
  fi
fi

if [ ! -f .env.docker ]; then
  cp .env.docker.example .env.docker
  if command -v python3 >/dev/null 2>&1; then
    python3 - <<'PY'
from pathlib import Path
import secrets
p = Path(".env.docker")
t = p.read_text(encoding="utf-8")
if "CAMBIAR_PASSWORD_SEGURA" in t:
    t = t.replace("CAMBIAR_PASSWORD_SEGURA", secrets.token_urlsafe(24))
    p.write_text(t, encoding="utf-8")
    print("Se creó .env.docker con una contraseña segura para PostgreSQL.")
PY
  else
    echo "Se creó .env.docker desde .env.docker.example. Edita la contraseña y las API keys y vuelve a ejecutar." >&2
    exit 1
  fi
fi

if grep -q '^POSTGRES_PASSWORD=CAMBIAR_PASSWORD_SEGURA$' .env.docker || grep -q '^POSTGRES_PASSWORD=$' .env.docker; then
  echo "Error: define una contraseña válida en POSTGRES_PASSWORD dentro de .env.docker." >&2
  exit 1
fi
chmod 600 .env.docker || true

if grep -q '^APIFY_API_TOKEN=$' .env.docker; then
  echo "Aviso: APIFY_API_TOKEN está vacío; las búsquedas no funcionarán hasta configurarlo."
fi
if grep -q '^OPENROUTER_API_KEY=$' .env.docker; then
  echo "Aviso: OPENROUTER_API_KEY está vacío; el análisis con IA no funcionará hasta configurarlo."
fi

echo "Construyendo y levantando contenedores..."
$DOCKER compose --env-file .env.docker up -d --build --remove-orphans

echo ""
echo "Estado de los servicios:"
$DOCKER compose --env-file .env.docker ps

APP_PORT="$(grep -E '^APP_PORT=' .env.docker | tail -n1 | cut -d= -f2- | tr -d '\r' || true)"
APP_PORT="${APP_PORT:-80}"
echo ""
if [ "$APP_PORT" = "80" ]; then
  echo "Listo. Abre http://<IP-o-dominio-de-la-EC2>"
else
  echo "Listo. Abre http://<IP-o-dominio-de-la-EC2>:${APP_PORT}"
fi
echo "Los datos de PostgreSQL quedan en el volumen 'prospecta_pgdata' y los criterios IA en 'prospecta_prompts'."
