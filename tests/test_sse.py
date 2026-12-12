"""SSE 断线重连 / 多客户端回放测试。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.platform.auth.passwords import hash_password

PASSWORD = "Passw0rd!"
SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "203.0.113.5",
    "severity_hint": "high",
    "frequency": 8,
}


def _parse(text: str):
    ids, events = [], []
    for block in text.strip().split("\n\n"):
        lines = [line for line in block.splitlines() if line]
        event_id = None
        data = None
        for line in lines:
            if line.startswith("id: "):
                event_id = int(line[4:])
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if data is not None:
            ids.append(event_id)
            events.append(data)
    return ids, events


def _app(tmp_path):
    return create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )


def test_sse_replay_and_reconnect(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        store = client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        token = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": PASSWORD},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        started = client.post(
            "/api/cases/run",
            json={"case_id": "SSE-1", "alert": SSH},
            headers=headers,
        )
        assert started.status_code == 202

        first = client.get("/api/cases/SSE-1/events", headers=headers)
        ids, events = _parse(first.text)
        assert ids == sorted(ids)
        assert any(event["type"] == "node" for event in events)
        assert events[-1]["type"] == "interrupted"

        # 断线重连：只拿第一条之后的事件
        second = client.get(
            "/api/cases/SSE-1/events",
            params={"last_event_id": ids[0]},
            headers=headers,
        )
        _, replay = _parse(second.text)
        assert replay and replay[-1]["type"] == "interrupted"

        # 多客户端：另一个客户端从头订阅，事件序列一致
        third = client.get("/api/cases/SSE-1/events", headers=headers)
        _, other = _parse(third.text)
        assert [event["type"] for event in other] == [
            event["type"] for event in events
        ]


def test_sse_completed_case(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        store = client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        token = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": PASSWORD},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        client.post(
            "/api/cases/run",
            json={
                "case_id": "SSE-LOW",
                "alert": {
                    "rule": "port_scan_internal",
                    "host": "pc-07",
                    "src_ip": "10.0.0.8",
                    "severity_hint": "low",
                },
            },
            headers=headers,
        )
        response = client.get("/api/cases/SSE-LOW/events", headers=headers)
        _, events = _parse(response.text)
        assert events[-1]["type"] == "completed"
