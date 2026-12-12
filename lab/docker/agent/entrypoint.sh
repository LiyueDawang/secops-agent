#!/usr/bin/env bash
# 容器里没有 systemd：手工起 rsyslog + sshd + wazuh-agent，然后挂住前台。
set -euo pipefail

mkdir -p /run/sshd

# sshd 的日志走 syslog → /var/log/auth.log
rsyslogd || true
/usr/sbin/sshd

# 没有 client.keys 就先向 manager 注册（authd 默认允许免密注册）
for _ in $(seq 1 10); do
  if [ -s /var/ossec/etc/client.keys ]; then
    break
  fi
  /var/ossec/bin/agent-auth -m manager -A "${WAZUH_AGENT_NAME:-$(hostname)}" >/dev/null 2>&1 || true
  sleep 5
done

# 等 manager 起来再注册；失败也继续，agent 会自己重试
/var/ossec/bin/wazuh-control start || true

exec tail -F /var/log/auth.log /var/ossec/logs/ossec.log
