#!/usr/bin/env bash
# 良性噪音：正常登录几次，和爆破混在一起，制造更真实的分布。
set -euo pipefail

TARGET="${1:-web-01}"
COUNT="${2:-3}"

for i in $(seq 1 "$COUNT"); do
  sshpass -p 'LabPass123!' ssh \
    -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null \
    -o ConnectTimeout=3 \
    "lab@$TARGET" true >/dev/null 2>&1 || true
done

echo "normal logins: $COUNT -> $TARGET"
