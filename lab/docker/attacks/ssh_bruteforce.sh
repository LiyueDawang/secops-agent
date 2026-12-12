#!/usr/bin/env bash
# 在 attacker 容器里执行：对 web-01 连续失败登录，触发 Wazuh 5710/5712。
set -euo pipefail

TARGET="${1:-web-01}"
COUNT="${2:-20}"

for i in $(seq 1 "$COUNT"); do
  sshpass -p "wrong-$i" ssh \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    -o ConnectTimeout=3 \
    "root@$TARGET" true >/dev/null 2>&1 || true
done

echo "failed logins: $COUNT -> $TARGET"
