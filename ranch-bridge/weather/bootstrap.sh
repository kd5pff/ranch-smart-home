#!/usr/bin/env bash
set -euo pipefail
HOSTNAME_DEFAULT="ranch-bridge"
echo "==> Hostname (${HOSTNAME_DEFAULT})"
sudo hostnamectl set-hostname "${HOSTNAME_DEFAULT}"
echo "==> Packages"
sudo apt-get update
sudo apt-get install -y git curl ca-certificates gnupg usbutils python3-pip python3-venv
echo "==> Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "$USER"
fi
sudo apt-get install -y docker-compose-plugin || true
echo "==> Tailscale"
if ! command -v tailscale >/dev/null; then
  curl -fsSL https://tailscale.com/install.sh | sh
fi
echo "==> Meshtastic CLI (user venv)"
python3 -m venv "$HOME/.venvs/meshtastic"
source "$HOME/.venvs/meshtastic/bin/activate"
pip install -U pip meshtastic pyserial
deactivate
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
echo "==> Mosquitto via Compose (${ROOT}/docker)"
mkdir -p "${ROOT}/docker/mosquitto/data" "${ROOT}/docker/mosquitto/log"
cd "${ROOT}/docker"
sudo docker compose up -d
echo "==> USB check"
lsusb || true
ls -l /dev/ttyACM* /dev/ttyUSB* 2>/dev/null || echo "No serial device yet"
echo BOOTSTRAP_DONE
