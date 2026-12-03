#!/usr/bin/env bash
# BRT 360 - runs ON THE GPU SERVER. Keeps an SSH tunnel open from this machine to the CRM server so the CRM
# can use the model running here (Ollama on 127.0.0.1:11434), although this machine is on a private network
# (e.g. 192.168.1.233) the CRM server cannot reach. Only this machine dials out; nothing here is opened to
# the internet, and on the CRM server the model appears on the Docker bridge address only.
#
#   bash gpu_tunnel.sh key                                         # prints this machine's tunnel key (created once)
#   sudo bash gpu_tunnel.sh install root@187.127.132.149 172.17.0.1 11435   # always-on tunnel (systemd)
#   bash gpu_tunnel.sh status
#   sudo bash gpu_tunnel.sh uninstall
#
# The tunnel runs as your login (e.g. brt_ai), not root; only install/uninstall need sudo.
# serve_on_gpu.ps1 (on your PC) runs all of this for you.
set -euo pipefail

OWNER="${SUDO_USER:-$(id -un)}"
HOME_DIR="$(getent passwd "$OWNER" | cut -d: -f6)"
DIR="$HOME_DIR/.brt360-tunnel"
KEY=$DIR/id_ed25519
UNIT=/etc/systemd/system/brt360-gpu-tunnel.service
need_root() { [[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }; }
as_owner() { if [[ $EUID -eq 0 && "$OWNER" != root ]]; then sudo -u "$OWNER" "$@"; else "$@"; fi; }

cmd_key() {
  as_owner mkdir -p "$DIR"; as_owner chmod 700 "$DIR"
  [[ -f $KEY ]] || as_owner ssh-keygen -q -t ed25519 -N "" -C "brt360-gpu-tunnel@$(hostname)" -f "$KEY"
  cat "$KEY.pub"
}

cmd_install() {
  local target="${1:?usage: install <user@crm-server> <bind address there> <port there>}" bind="${2:?bind address}" port="${3:?port}"
  local ssh_port="${SSH_PORT:-22}"
  need_root
  cmd_key >/dev/null
  # learn the CRM server's host key once (then it must stay the same)
  ssh-keyscan -p "$ssh_port" -T 10 "${target#*@}" 2>/dev/null | as_owner tee "$DIR/known_hosts" >/dev/null
  [[ -s "$DIR/known_hosts" ]] || { echo "Cannot reach ${target#*@}:$ssh_port from this machine" >&2; exit 1; }
  cat > "$UNIT" <<EOF
[Unit]
Description=BRT 360 - model tunnel to the CRM server ($target, $bind:$port -> 127.0.0.1:11434)
After=network-online.target ollama.service
Wants=network-online.target

[Service]
User=$OWNER
ExecStart=/usr/bin/ssh -N -T -p $ssh_port -i $KEY -o IdentitiesOnly=yes -o UserKnownHostsFile=$DIR/known_hosts \
  -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
  -o BatchMode=yes -R $bind:$port:127.0.0.1:11434 $target
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable brt360-gpu-tunnel >/dev/null 2>&1
  systemctl restart brt360-gpu-tunnel
  sleep 4
  cmd_status
}

cmd_status() {
  systemctl --no-pager --lines=5 status brt360-gpu-tunnel 2>/dev/null | head -12 || echo "tunnel not installed"
  systemctl is-active --quiet brt360-gpu-tunnel && echo "Tunnel: UP" || echo "Tunnel: DOWN (journalctl -u brt360-gpu-tunnel -n 30)"
  curl -fsS http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && echo "Model server here: OK" || echo "Model server here: NOT answering on 127.0.0.1:11434"
  command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu --format=csv,noheader | sed 's/^/GPU: /' || true
}

cmd_uninstall() {
  need_root
  systemctl disable --now brt360-gpu-tunnel 2>/dev/null || true
  rm -f "$UNIT"; systemctl daemon-reload
  echo "Tunnel removed (key kept in $DIR)."
}

case "${1:-}" in
  key)       cmd_key ;;
  install)   shift; cmd_install "$@" ;;
  status)    cmd_status ;;
  uninstall) cmd_uninstall ;;
  *) sed -n '2,12p' "$0"; exit 1 ;;
esac
