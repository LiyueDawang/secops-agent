"""SCA 检查项 → 等保控制项的初筛映射。

Wazuh SCA 自带的是 CIS/NIST/PCI 引用，没有等保编号；这里按检查项标题关键词
做一层可解释的初筛，映射不上的留空，不硬凑。
"""

from __future__ import annotations

_RULES: list[tuple[tuple[str, ...], str]] = [
    # 先匹配更具体的
    (("sca summary",), ""),  # 汇总行不是控制项，留空
    (("journal-remote",), "8.1.5.4"),
    (("crypto policy", "crypto"), "8.1.2.2"),
    (("session initiation", "sudo log", "usermod", "useradd", "userdel", "logging", "log file", "journal"), "8.1.4.3"),
    (("sticky bit", "world-writable", "world writable", "su command", "sudo is installed", "cron is restricted", "at is restricted", "cron daemon"), "8.1.4.2"),
    (("authselect", "faillock"), "8.1.4.1"),
    (("audit", "rsyslog", "journald", "auditd", "logrotate"), "8.1.4.3"),
    (("backup", "restore", "dump"), "8.1.4.9"),
    (("malware", "antivirus", "clamav", "virus"), "8.1.4.5"),
    (("personal information", "privacy", "pii"), "8.1.4.11"),
    (("password", "pam", "login", "ssh", "account", "identity", "authentication"), "8.1.4.1"),
    (("firewall", "iptables", "nftables", "network", "route", "ip_forward"), "8.1.3.2"),
    (("intrusion", "ids", "ips", "snort", "suricata"), "8.1.3.3"),
    (("mount", "filesystem", "squashfs", "module", "kernel", "package", "gpgcheck", "repo", "service", "port"), "8.1.4.4"),
    (("default account", "default user", "uid", "sudoers", "permission"), "8.1.4.2"),
    (("integrity", "checksum", "signature"), "8.1.4.6"),
    (("central", "agent", "manager"), "8.1.5.4"),
]


def map_control(title: str, policy: str = "") -> str | None:
    text = f"{title} {policy}".lower()
    for keywords, control_id in _RULES:
        if any(keyword in text for keyword in keywords):
            return control_id or None
    return None
