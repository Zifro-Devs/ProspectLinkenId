#!/usr/bin/env bash
# Instala Docker + Compose en una EC2 Ubuntu / Amazon Linux (idempotente).
set -euo pipefail

if ! command -v docker >/dev/null 2>&1; then
  echo "Instalando Docker..."
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -y
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl python3 git
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y ca-certificates curl python3 git
  fi
  curl -fsSL https://get.docker.com | sudo sh
fi

sudo systemctl enable --now docker

if ! docker compose version >/dev/null 2>&1 && ! sudo docker compose version >/dev/null 2>&1; then
  echo "Instalando plugin docker compose..."
  ARCH="$(uname -m)"
  sudo mkdir -p /usr/local/lib/docker/cli-plugins
  sudo curl -fsSL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-${ARCH}" \
    -o /usr/local/lib/docker/cli-plugins/docker-compose
  sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
fi

TARGET_USER="${SUDO_USER:-${USER:-}}"
if [ -n "$TARGET_USER" ] && [ "$TARGET_USER" != "root" ]; then
  sudo usermod -aG docker "$TARGET_USER" || true
fi

echo "Docker listo: $(docker --version 2>/dev/null || echo 'instalado')"
