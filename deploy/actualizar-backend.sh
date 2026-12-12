#!/usr/bin/env bash
# ==========================================================
# IntelliFeet - actualizar backend en el servidor
#
# Uso:
#   cd INTELLIFEET_backend
#   ./deploy/actualizar-backend.sh
#
# Variables opcionales:
#   BRANCH=feature/asbuilt-intellifeet
#   SERVICE=intellifeet
# ==========================================================

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BRANCH="${BRANCH:-feature/asbuilt-intellifeet}"
SERVICE="${SERVICE:-intellifeet}"

echo "==> Repositorio: $REPO_DIR"
echo "==> Rama: $BRANCH"

cd "$REPO_DIR"

echo "==> Actualizando código..."
git fetch origin
git checkout "$BRANCH"
git pull origin "$BRANCH"

echo "==> Instalando dependencias..."
if [ -d "venv" ]; then
  # shellcheck disable=SC1091
  source venv/bin/activate
fi

pip install -r requirements.txt

echo "==> Reiniciando servicio $SERVICE ..."
sudo systemctl restart "$SERVICE"
sudo systemctl status "$SERVICE" --no-pager || true

echo ""
echo "==> Backend actualizado."
echo "    La tabla solicitudes_demo se crea sola al arrancar."
