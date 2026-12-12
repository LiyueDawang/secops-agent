#!/usr/bin/env bash
# 在 web-01 / db-01 上执行（不是 Kali）：改 /etc 下的文件，触发 syscheck 文件完整性告警。
set -euo pipefail

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="/etc/lab-tamper-$STAMP"

echo "# lab tamper $STAMP" | sudo tee -a /etc/hosts >/dev/null
sudo touch "$FILE"
sudo sh -c "echo 'lab' >> '$FILE'"

echo "==> 已修改 /etc/hosts，并创建 $FILE"
echo "==> 等 30–90 秒看 Wazuh 告警（规则组 syscheck，550/553/554）"
