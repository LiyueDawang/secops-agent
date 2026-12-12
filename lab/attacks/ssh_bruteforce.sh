#!/usr/bin/env bash
# 在 Kali / 攻击机执行：对 lab 靶机做 SSH 暴力破解，触发 Wazuh 5710/5712。
# 用法：bash ssh_bruteforce.sh 192.168.56.11 root 30
set -euo pipefail

TARGET="${1:?用法: ssh_bruteforce.sh <靶机IP> [用户名] [次数]}"
USER_NAME="${2:-root}"
COUNT="${3:-30}"

case "$TARGET" in
  10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
  *) echo "只允许内网靶机（10/8、172.16/12、192.168/16），拒绝 $TARGET" >&2; exit 1 ;;
esac

if command -v hydra >/dev/null 2>&1; then
  PASS_FILE="$(mktemp)"
  printf 'wrongpass\n' > "$PASS_FILE"
  echo "==> hydra $COUNT 次（单密码字典，靠 -t 并发触发阈值）"
  hydra -l "$USER_NAME" -P "$PASS_FILE" -t 4 -I -V "ssh://$TARGET" || true
  rm -f "$PASS_FILE"
elif command -v sshpass >/dev/null 2>&1; then
  echo "==> 没有 hydra，用 sshpass 串行 $COUNT 次"
  for i in $(seq 1 "$COUNT"); do
    sshpass -p "wrong-$i" ssh -o StrictHostKeyChecking=no -o ConnectTimeout=3 \
      "$USER_NAME@$TARGET" true 2>/dev/null || true
  done
else
  echo "需要 hydra 或 sshpass：sudo apt install -y hydra sshpass" >&2
  exit 1
fi

echo "==> 完成。等 30–60 秒看 Wazuh 告警（规则组 sshd/authentication_failures）"
