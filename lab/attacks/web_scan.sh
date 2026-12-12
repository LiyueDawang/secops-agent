#!/usr/bin/env bash
# 在 Kali 执行：对 web-01 上的 HTTP 服务做目录/参数扫描。
# 前置：web-01 上起一个站点（apache2 默认页也行，DVWA 更好）。
# 用法：bash web_scan.sh 192.168.56.11
set -euo pipefail

TARGET="${1:?用法: web_scan.sh <靶机IP> [端口]}"
PORT="${2:-80}"

case "$TARGET" in
  10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
  *) echo "只允许内网靶机，拒绝 $TARGET" >&2; exit 1 ;;
esac

if command -v nikto >/dev/null 2>&1; then
  echo "==> nikto 扫描 http://$TARGET:$PORT"
  nikto -h "$TARGET" -p "$PORT" -nointeractive -maxtime 60s || true
else
  echo "==> 没有 nikto，用 curl 打几条典型路径"
  for path in /admin /login "/?id=1%27%20OR%201=1--" /../../etc/passwd /.env; do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://$TARGET:$PORT$path" || true)"
    echo "$code  $path"
  done
fi

echo "==> 完成。看 Wazuh 的 web/accesslog 规则组。"
