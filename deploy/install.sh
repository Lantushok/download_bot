#!/usr/bin/env bash
# Run on the Pi from ~/download-bot: installs dependencies and the systemd service.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
test -f .env || { echo "Missing .env (see .env.example)"; exit 1; }
chmod 600 .env
sudo cp deploy/download-bot.service /etc/systemd/system/download-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now download-bot
sudo systemctl restart download-bot
sleep 3
systemctl --no-pager status download-bot | head -15
