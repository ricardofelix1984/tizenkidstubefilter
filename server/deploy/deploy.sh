#!/usr/bin/env bash
# Implanta o servidor de regras (HEAD) no CT 121, a partir do PC.
# Uso: server/deploy/deploy.sh   (PVE_HOST=proxmox, CTID=121)
set -euo pipefail
PVE_HOST="${PVE_HOST:-proxmox}"
CTID="${CTID:-121}"
cd "$(git rev-parse --show-toplevel)"
REV="$(git rev-parse --short HEAD)"

echo "→ enviando $REV (server/ e regras/) para o CT $CTID"
git archive --format=tar HEAD server regras | ssh "$PVE_HOST" "pct exec $CTID -- bash -c '
  id kidstube >/dev/null 2>&1 || useradd -r -m -d /var/lib/kidstube -s /usr/sbin/nologin kidstube
  install -d -o kidstube -g kidstube /opt/kidstube /var/lib/kidstube
  rm -rf /opt/kidstube/server/src /opt/kidstube/regras
  tar -x -C /opt/kidstube && echo $REV > /opt/kidstube/REVISION && chown -R kidstube:kidstube /opt/kidstube'"

# Segredos: só as chaves que o servidor usa, copiadas do .secrets.env local.
grep -E '^(KIDSTUBE_PANEL_PASSWORD|TELEGRAM_BOT_TOKEN|TELEGRAM_CHAT_ID)=' .secrets.env | \
  ssh "$PVE_HOST" "pct exec $CTID -- bash -c 'install -d -m 0755 /etc/kidstube && umask 027 && cat > /etc/kidstube/secrets.env && chown root:kidstube /etc/kidstube/secrets.env && chmod 0640 /etc/kidstube/secrets.env'"

ssh "$PVE_HOST" "pct exec $CTID -- env PATH=/usr/local/bin:/usr/bin:/bin bash -s" <<'REMOTE'
set -euo pipefail
su -s /bin/bash kidstube -c 'cd /opt/kidstube/server && uv sync --frozen --no-dev --python 3.12 -q'
install -m 0644 /opt/kidstube/server/deploy/kidstube-server.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q kidstube-server.service
systemctl restart kidstube-server.service
sleep 2
systemctl is-active kidstube-server.service
REMOTE
echo "✓ implantado $REV: http://192.168.0.61:8080 (API: /api/config)"
