#!/usr/bin/env bash
# 在 Kali 执行：端口扫描，给分诊器制造“看起来像攻击、实际可能是误报”的样本。
# 用法：bash port_scan.sh 192.168.56.11
set -euo pipefail

TARGET="${1:?用法: port_scan.sh <靶机IP>}"

case "$TARGET" in
  10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
  *) echo "只允许内网靶机，拒绝 $TARGET" >&2; exit 1 ;;
esac

if command -v nmap >/dev/null 2>&1; then
  echo "==> nmap 扫描 1–1000"
  nmap -sT -Pn -p 1-1000 --max-retries 1 -T4 "$TARGET" || true
else
  echo "==> 没有 nmap，用 bash /dev/tcp 扫 1–200"
  for port in $(seq 1 200); do
    timeout 0.3 bash -c "</dev/tcp/$TARGET/$port" 2>/dev/null && echo "open $port" || true
  done
fi

echo "==> 完成。端口扫描在 Wazuh 默认规则里不一定告警，这本身就是一条有用的“负样本”。"
