#!/usr/bin/env bash
# ==============================================================================
# ToB 销售 Agent · Ubuntu 22.04 / 24.04 一键生产部署脚本
# 支持两种公网接入模式：
#   1) Cloudflare Tunnel 零端口冲突模式（推荐，不占 80/443）：--no-caddy [--tunnel-token <CF_TOKEN>]
#   2) 独立服务器 Caddy 自动 HTTPS 模式（占用 80/443）：默认模式 --domain tob.example.com
# ==============================================================================
set -euo pipefail

DOMAIN="tob.example.com"
ACCESS_PASSWORD=""
APP_PORT="8000"
APP_DIR="/opt/tob-agent"
NO_CADDY=0
TUNNEL_TOKEN=""
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)       DOMAIN="$2"; shift 2 ;;
    --password)     ACCESS_PASSWORD="$2"; shift 2 ;;
    --port)         APP_PORT="$2"; shift 2 ;;
    --no-caddy)     NO_CADDY=1; shift 1 ;;
    --tunnel-token) TUNNEL_TOKEN="$2"; NO_CADDY=1; shift 2 ;;
    *) echo "未知参数: $1"; exit 1 ;;
  esac
done

if [[ $EUID -ne 0 ]]; then
  echo "请使用 root 权限运行 sudo bash deploy/install_vps.sh ..."
  exit 1
fi

# 自动检测 80/443 是否已被现有 Web 服务占用，避免端口冲突
if [[ "${NO_CADDY}" -eq 0 ]]; then
  if ss -tlnp | grep -qE ':(80|443)\b'; then
    echo ">>> 检测到 80/443 端口已被其他服务占用，自动切换为【零端口冲突模式 (--no-caddy)】，不改动现有端口！"
    NO_CADDY=1
  fi
fi

if [[ -z "${ACCESS_PASSWORD}" ]]; then
  if [[ -f /etc/tob-agent.env ]] && grep -q '^TOB_ACCESS_PASSWORD=' /etc/tob-agent.env; then
    ACCESS_PASSWORD="$(grep '^TOB_ACCESS_PASSWORD=' /etc/tob-agent.env | cut -d= -f2-)"
    echo ">>> 沿用已有访问密码 (/etc/tob-agent.env)"
  else
    ACCESS_PASSWORD="$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 14 || true)"
    [[ -z "${ACCESS_PASSWORD}" ]] && ACCESS_PASSWORD="Tob$(date +%s)"
    echo ">>> 未指定 --password，已自动生成强访问密码（部署完成后在末尾显示）"
  fi
fi

echo "=== [1/6] 检查 Swap 虚拟内存 ==="
SWAP_KB=$(awk '/SwapTotal/ {print $2}' /proc/meminfo)
if [[ "${SWAP_KB:-0}" -lt 900000 ]] && [[ ! -f /swapfile ]]; then
  fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  sysctl -w vm.swappiness=10 >/dev/null || true
  echo 'vm.swappiness=10' > /etc/sysctl.d/99-tob-swap.conf
  echo "    已挂载 2GB Swap"
else
  echo "    Swap 已存在 ($(( ${SWAP_KB:-0} / 1024 )) MB)，保持原样"
fi

echo "=== [2/6] 开启 Linux 内核 TCP BBR 拥塞控制 ==="
cat >/etc/sysctl.d/99-tob-bbr.conf <<'EOF'
net.core.default_qdisc=fq
net.ipv4.tcp_congestion_control=bbr
EOF
sysctl --system >/dev/null 2>&1 || true
echo "    当前拥塞控制算法: $(sysctl -n net.ipv4.tcp_congestion_control 2>/dev/null || echo unknown)"

echo "=== [3/6] 安装 Python3 / SQLite3 基础依赖 ==="
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip sqlite3 curl ca-certificates

echo "=== [4/6] 部署应用代码与 Python 虚拟环境 (${APP_DIR}) ==="
mkdir -p "${APP_DIR}" "${APP_DIR}/data" "${APP_DIR}/exports" "${APP_DIR}/backups"
if [[ "${SRC_DIR}" != "${APP_DIR}" ]]; then
  cp -rf "${SRC_DIR}/tob_agent" "${SRC_DIR}/rules" "${SRC_DIR}/skills" "${SRC_DIR}/samples" "${APP_DIR}/"
  [[ -f "${SRC_DIR}/requirements.txt" ]] && cp -f "${SRC_DIR}/requirements.txt" "${APP_DIR}/"
  if [[ ! -f "${APP_DIR}/config.json" ]]; then
    cp -f "${SRC_DIR}/config.json" "${APP_DIR}/config.json"
  fi
fi

if [[ ! -d "${APP_DIR}/.venv" ]]; then
  python3 -m venv "${APP_DIR}/.venv"
fi
"${APP_DIR}/.venv/bin/pip" install -q --upgrade pip
"${APP_DIR}/.venv/bin/pip" install -q openpyxl pypdf python-docx

if [[ ! -f "${APP_DIR}/data/tob.db" ]]; then
  echo "    首次部署：导入示例电容产品库、术语表与话术风格..."
  (cd "${APP_DIR}" && "${APP_DIR}/.venv/bin/python" -m tob_agent init)
fi

echo "=== [5/6] 配置访问密码与 systemd 开机自启服务 (127.0.0.1:${APP_PORT}) ==="
cat >/etc/tob-agent.env <<EOF
TOB_ACCESS_PASSWORD=${ACCESS_PASSWORD}
PYTHONIOENCODING=utf-8
EOF
chmod 600 /etc/tob-agent.env

cat >/etc/systemd/system/tob-agent.service <<EOF
[Unit]
Description=ToB Sales Agent Web Service
After=network.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}
EnvironmentFile=/etc/tob-agent.env
ExecStart=${APP_DIR}/.venv/bin/python -m tob_agent web --host 127.0.0.1 --port ${APP_PORT} --no-browser
Restart=always
RestartSec=3
MemoryMax=650M

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable tob-agent.service
systemctl restart tob-agent.service

echo "=== [6/6] 配置公网接入与每日数据库备份 ==="
if [[ "${NO_CADDY}" -eq 1 ]]; then
  echo "    [零端口冲突模式] 跳过 Caddy，不占用服务器 80 / 443 端口"
  if ! command -v cloudflared >/dev/null 2>&1; then
    echo "    正在安装 Cloudflare Tunnel 客户端 (cloudflared)..."
    ARCH="$(dpkg --print-architecture)"
    curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARCH}.deb" -o /tmp/cloudflared.deb
    dpkg -i /tmp/cloudflared.deb >/dev/null
    rm -f /tmp/cloudflared.deb
  fi
  if [[ -n "${TUNNEL_TOKEN}" ]]; then
    cloudflared service uninstall >/dev/null 2>&1 || true
    cloudflared service install "${TUNNEL_TOKEN}"
    systemctl enable cloudflared
    systemctl restart cloudflared
    echo "    ✅ Cloudflare Tunnel 已绑定并启动！"
  fi
else
  apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https gnupg
  if ! command -v caddy >/dev/null 2>&1; then
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg --yes
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
    apt-get update -qq
    apt-get install -y -qq caddy
  fi
  cat >/etc/caddy/Caddyfile <<EOF
${DOMAIN} {
    encode zstd gzip
    request_body {
        max_size 55MB
    }
    reverse_proxy 127.0.0.1:${APP_PORT}
}
EOF
  systemctl enable caddy
  systemctl reload caddy || systemctl restart caddy
fi

cat >/etc/cron.daily/tob-agent-backup <<EOF
#!/usr/bin/env bash
set -e
DB="${APP_DIR}/data/tob.db"
BK_DIR="${APP_DIR}/backups"
if [[ -f "\$DB" ]]; then
  mkdir -p "\$BK_DIR"
  sqlite3 "\$DB" ".backup '\$BK_DIR/tob_\$(date +%Y%m%d).db'"
  find "\$BK_DIR" -name 'tob_*.db' -mtime +14 -delete
fi
EOF
chmod +x /etc/cron.daily/tob-agent-backup

echo ""
echo "============================================================"
echo "  ✅ ToB 销售 Agent 后端服务已启动 (127.0.0.1:${APP_PORT})"
echo "  🌐 绑定域名: https://${DOMAIN}"
echo "  🔑 访问密码: ${ACCESS_PASSWORD}"
echo "  📂 部署目录: ${APP_DIR}"
echo "============================================================"
if [[ "${NO_CADDY}" -eq 1 && -z "${TUNNEL_TOKEN}" ]]; then
  echo "下一步：在 Cloudflare Zero Trust -> Networks -> Tunnels 创建隧道，"
  echo "复制其中的 eyJ... Token 执行："
  echo "  cloudflared service install <你的TOKEN>"
  echo "并在隧道 Public Hostname 将 ${DOMAIN} 指向 http://127.0.0.1:${APP_PORT}"
fi
