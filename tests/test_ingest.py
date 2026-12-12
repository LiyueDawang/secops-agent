"""接入层测试：归一化、增量采集、indexer 分页。

样例尽量贴近 Wazuh 真实告警结构（4.x 的 alerts.json / indexer _source）。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from secops.domain.security.workflow.classifier import RuleBasedClassifier
from secops.domain.security.ingest.collector import collect_file, collect_stream, fetch_indexer
from secops.domain.security.ingest.replay import replay
from secops.domain.security.ingest.wazuh import normalize, severity_from_level

SSH = {
    "timestamp": "2026-12-07T00:01:02.123+0000",
    "rule": {
        "level": 10,
        "description": "sshd: brute force trying to get access to the system.",
        "id": "5712",
        "firedtimes": 187,
        "groups": ["syslog", "sshd", "authentication_failures"],
    },
    "agent": {"id": "001", "name": "web-01", "ip": "192.168.56.11"},
    "manager": {"name": "wazuh-manager"},
    "id": "1701907262.123456",
    "full_log": "Dec  7 00:01:02 web-01 sshd[1234]: Failed password for root from 203.0.113.5 port 44444 ssh2",
    "decoder": {"name": "sshd"},
    "location": "/var/log/auth.log",
    "data": {"srcip": "203.0.113.5", "srcport": "44444", "dstuser": "root"},
}

FIM = {
    "timestamp": "2026-12-07T00:03:00.000+0000",
    "rule": {
        "level": 7,
        "description": "File '/etc/passwd' modified",
        "id": "550",
        "firedtimes": 1,
        "groups": ["ossec", "syscheck"],
    },
    "agent": {"id": "002", "name": "db-01", "ip": "192.168.56.12"},
    "id": "1701907380.000002",
    "full_log": "File '/etc/passwd' modified",
    "location": "syscheck",
}

WIN = {
    "timestamp": "2026-12-07T00:05:00.000+0000",
    "rule": {
        "level": 5,
        "description": "Windows logon failure",
        "id": "60122",
        "firedtimes": 15,
        "groups": ["windows", "windows_security"],
    },
    "agent": {"id": "003", "name": "pc-07", "ip": "192.168.56.13"},
    "id": "1701907500.000003",
    "data": {
        "win": {
            "system": {"eventID": "4625"},
            "eventdata": {"ipAddress": "192.168.56.50", "targetUserName": "administrator"},
        }
    },
}

WEB = {
    "timestamp": "2026-12-07T00:07:00.000+0000",
    "rule": {
        "level": 11,
        "description": "Web attack: SQL injection attempt",
        "id": "31151",
        "firedtimes": 3,
        "groups": ["web", "accesslog", "attack"],
    },
    "agent": {"id": "001", "name": "web-01", "ip": "192.168.56.11"},
    "id": "1701907620.000004",
}

SCA = {
    "timestamp": "2026-12-07T00:08:00.000+0000",
    "rule": {
        "level": 7,
        "description": "CIS Benchmark: Ensure gpgcheck is globally activated.",
        "id": "19007",
        "firedtimes": 1,
        "groups": ["sca"],
    },
    "agent": {"name": "web-01"},
    "id": "1701907680.000005",
    "data": {
        "sca": {
            "scan_id": "257349960",
            "policy": "CIS Benchmark for Amazon Linux 2023 v1.0.0",
            "check": {
                "id": "31029",
                "title": "Ensure gpgcheck is globally activated",
                "compliance": {"cis": "1.2.2", "nist_800_53": "SI-2"},
                "remediation": "set gpgcheck=1",
            },
            "result": "failed",
        }
    },
}

SSH_FAIL = {
    "timestamp": "2026-12-07T00:09:00.000+0000",
    "rule": {
        "level": 5,
        "description": "sshd: authentication failed.",
        "id": "5760",
        "firedtimes": 1,
        "groups": ["syslog", "sshd", "authentication_failed"],
    },
    "agent": {"name": "web-01"},
    "id": "1701907740.000006",
    "data": {"srcip": "172.19.0.4", "dstuser": "root"},
}

ATTACK_SUCCESS = {
    "timestamp": "2026-12-07T00:10:00.000+0000",
    "rule": {
        "level": 12,
        "description": "Multiple authentication failures followed by a success.",
        "id": "40112",
        "frequency": 2,
        "firedtimes": 1,
        "groups": ["syslog", "attacks"],
    },
    "agent": {"name": "web-01"},
    "id": "1701907800.000007",
    "data": {"srcip": "172.19.0.4", "dstuser": "lab"},
}


def test_severity_bands():
    assert severity_from_level(0) == "low"
    assert severity_from_level(5) == "low"
    assert severity_from_level(6) == "medium"
    assert severity_from_level(10) == "high"
    assert severity_from_level(13) == "critical"


def test_normalize_ssh_alert():
    alert = normalize(SSH)
    assert alert is not None
    assert alert["rule"] == "ssh_bruteforce"
    assert alert["host"] == "web-01"
    assert alert["src_ip"] == "203.0.113.5"
    assert alert["severity_hint"] == "high"
    assert alert["count"] == 187
    assert alert["wazuh"]["rule_id"] == "5712"


def test_normalize_fim_alert():
    alert = normalize(FIM)
    assert alert is not None
    assert alert["rule"] == "fim_tamper"
    assert alert["host"] == "db-01"
    assert alert["severity_hint"] == "medium"


def test_normalize_windows_logon_failure():
    alert = normalize(WIN)
    assert alert is not None
    assert alert["rule"] == "failed_logon"
    assert alert["host"] == "pc-07"
    assert alert["src_ip"] == "192.168.56.50"
    assert alert["severity_hint"] == "low"  # level 5，靠 count 再升级
    assert alert["count"] == 15


def test_normalize_web_alert():
    alert = normalize(WEB)
    assert alert is not None
    assert alert["rule"] == "web_scan"
    assert alert["severity_hint"] == "high"


def test_normalize_unknown_does_not_guess():
    alert = normalize(
        {
            "timestamp": "2026-12-07T00:09:00.000+0000",
            "rule": {"level": 3, "id": "999999", "groups": [], "description": "misc"},
            "agent": {"name": "web-01"},
            "id": "1701907740.000005",
        }
    )
    assert alert is not None
    assert alert["rule"] == "unknown"
    assert alert["src_ip"] is None


def test_normalize_accepts_indexer_source_wrapper():
    alert = normalize({"_source": SSH})
    assert alert is not None
    assert alert["rule"] == "ssh_bruteforce"


def test_normalize_sca_is_compliance_not_incident():
    alert = normalize(SCA)
    assert alert is not None
    assert alert["rule"] == "compliance_finding"
    assert alert["sca"]["check_id"] == "31029"
    assert alert["sca"]["result"] == "failed"
    assert alert["sca"]["compliance"]["cis"] == "1.2.2"


def test_normalize_single_ssh_failure_is_noise():
    alert = normalize(SSH_FAIL)
    assert alert is not None
    assert alert["rule"] == "ssh_auth_failure"
    assert alert["severity_hint"] == "low"


def test_normalize_failures_then_success():
    alert = normalize(ATTACK_SUCCESS)
    assert alert is not None
    assert alert["rule"] == "suspicious_login"
    assert alert["severity_hint"] == "high"
    assert alert["frequency"] == 2


def test_normalize_sca_result_can_live_in_check():
    raw = {
        "timestamp": "2026-12-07T00:08:00.000+0000",
        "rule": {"level": 7, "id": "19009", "groups": ["sca"], "description": "cis"},
        "agent": {"name": "web-01"},
        "data": {
            "sca": {
                "policy": "CIS",
                "check": {"id": "31000", "title": "squashfs", "result": "not applicable"},
            }
        },
    }
    alert = normalize(raw)
    assert alert is not None
    assert alert["sca"]["result"] == "not applicable"


def test_classifier_calibrates_with_wazuh_hint():
    classifier = RuleBasedClassifier()

    single = classifier.classify(
        {"rule": "ssh_auth_failure", "severity_hint": "low", "count": 1}, {}, {}
    )
    assert single["severity"] == "low"
    assert single["is_true_positive"] is False

    brute = classifier.classify(
        {"rule": "ssh_bruteforce", "severity_hint": "high", "frequency": 8}, {}, {}
    )
    assert brute["severity"] == "high"
    assert brute["is_true_positive"] is True

    success = classifier.classify(
        {"rule": "suspicious_login", "severity_hint": "high"}, {}, {}
    )
    assert success["is_true_positive"] is True

    compliance = classifier.classify(
        {"rule": "compliance_finding", "severity_hint": "high"}, {}, {}
    )
    assert compliance["is_true_positive"] is False


def test_failed_logon_classifier_scales_with_count():
    classifier = RuleBasedClassifier()

    low = classifier.classify({"rule": "failed_logon", "count": 2}, {}, {})
    assert low["severity"] == "low"
    assert low["is_true_positive"] is False

    high = classifier.classify(
        {"rule": "failed_logon", "severity_hint": "high", "frequency": 15}, {}, {}
    )
    assert high["severity"] == "high"
    assert high["is_true_positive"] is True


def _append_jsonl(path, alerts):
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        for alert in alerts:
            handle.write(json.dumps(alert, ensure_ascii=False) + "\n")


def test_collect_file_is_incremental(tmp_path):
    source = tmp_path / "alerts.json"
    out = tmp_path / "alerts.jsonl"
    raw_out = tmp_path / "raw.jsonl"
    state = tmp_path / "state.json"
    source.write_text("", encoding="utf-8")

    _append_jsonl(source, [SSH, FIM])
    first = collect_file(source, out, raw_out, state)
    assert first["written"] == 2
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2

    second = collect_file(source, out, raw_out, state)
    assert second["read"] == 0
    assert second["written"] == 0

    _append_jsonl(source, [WIN])
    third = collect_file(source, out, raw_out, state)
    assert third["written"] == 1
    assert len(out.read_text(encoding="utf-8").splitlines()) == 3


def test_collect_file_handles_rotation(tmp_path):
    source = tmp_path / "alerts.json"
    out = tmp_path / "alerts.jsonl"
    raw_out = tmp_path / "raw.jsonl"
    state = tmp_path / "state.json"
    source.write_text("", encoding="utf-8")

    _append_jsonl(source, [SSH, FIM])
    collect_file(source, out, raw_out, state)

    source.write_text("", encoding="utf-8")  # 轮转/截断
    _append_jsonl(source, [WEB])
    stats = collect_file(source, out, raw_out, state)

    assert stats["rotated"] is True
    assert stats["written"] == 1
    assert len(out.read_text(encoding="utf-8").splitlines()) == 3


def test_collect_stream_dedupes(tmp_path):
    out = tmp_path / "alerts.jsonl"
    raw_out = tmp_path / "raw.jsonl"
    state = tmp_path / "state.json"

    first = collect_stream([SSH, FIM, SSH], out, raw_out, state)
    assert first["written"] == 2
    assert first["duplicates"] == 1

    second = collect_stream([SSH, WEB], out, raw_out, state)
    assert second["written"] == 1
    assert second["duplicates"] == 1
    assert len(out.read_text(encoding="utf-8").splitlines()) == 3


class _IndexerHandler(BaseHTTPRequestHandler):
    pages: list[dict] = []
    calls = 0

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        page = self.pages[min(self.calls, len(self.pages) - 1)]
        type(self).calls += 1
        body = json.dumps(page).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # 静音
        return


def test_replay_auto_approve(tmp_path):
    path = tmp_path / "alerts.jsonl"
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for raw in (SSH, FIM):
            alert = normalize(raw)
            assert alert is not None
            handle.write(json.dumps(alert, ensure_ascii=False) + "\n")

    alerts = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    stats = replay(
        alerts,
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        auto_approve=True,
    )

    assert stats["total"] == 2
    assert stats["contained"] == 1   # SSH 爆破 → 封 IP
    assert stats["closed"] == 1      # FIM 篡改 → 先取证，不自动处置
    assert stats["actions"] == 1
    assert stats["audit_ok"] is True

    second = replay(
        alerts,
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        auto_approve=True,
    )
    assert second["total"] == 0
    assert second["skipped_existing"] == 2


def test_fetch_indexer_paginates():
    _IndexerHandler.pages = [
        {"hits": {"hits": [{"_source": SSH}, {"_source": FIM}]}},
        {"hits": {"hits": []}},
    ]
    _IndexerHandler.calls = 0

    server = ThreadingHTTPServer(("127.0.0.1", 0), _IndexerHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        alerts = list(fetch_indexer(f"http://127.0.0.1:{port}", "u", "p", limit=2))
    finally:
        server.shutdown()
        server.server_close()

    assert len(alerts) == 2
    assert _IndexerHandler.calls == 2
