"""SFT 数据管道测试：结构、泄漏拦截、稳定划分、统计。"""

from __future__ import annotations

import json

from secops.agent.eval.sft_data import (
    DataLeakError,
    build_dataset,
    build_samples,
    load_sealed_ids,
    split_samples,
    stats,
)

TASKS = [
    {
        "task_id": "T-1",
        "alert": {"rule": "ssh_bruteforce", "host": "web-01"},
        "expected": {"action": "block_ip", "severity": "high", "tools": ["asset_lookup"], "approval": True},
    },
    {
        "task_id": "T-2",
        "alert": {"rule": "port_scan_internal", "host": "pc-07"},
        "expected": {"action": "close", "severity": "low", "tools": [], "approval": False},
    },
]


def test_task_to_sample_structure():
    samples = build_samples(TASKS)
    assert len(samples) == 2
    first = samples[0]
    assert set(first) == {"instruction", "input", "output", "task_id"}
    output = json.loads(first["output"])
    assert output == {
        "action": "block_ip",
        "severity": "high",
        "tool_sequence": ["asset_lookup"],
        "need_approval": True,
    }


def test_sealed_task_is_rejected():
    try:
        build_samples(TASKS, sealed_ids={"T-1"})
    except DataLeakError as exc:
        assert "T-1" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("应拦截评测集任务")


def test_split_is_deterministic_and_complete():
    samples = build_samples(TASKS * 10)  # 重复构造足够样本
    # 去重 task_id，避免同 id 重复样本干扰划分直觉
    unique = {sample["task_id"]: sample for sample in samples}
    samples = list(unique.values())
    first = split_samples(samples)
    second = split_samples(samples)
    assert {k: len(v) for k, v in first.items()} == {k: len(v) for k, v in second.items()}
    assert sum(len(rows) for rows in first.values()) == len(samples)


def test_stats_counts_actions():
    report = stats(build_samples(TASKS))
    assert report["total"] == 2
    assert report["actions"] == {"block_ip": 1, "close": 1}


def test_build_dataset_writes_splits_and_stats(tmp_path):
    tasks_path = tmp_path / "tasks.jsonl"
    tasks_path.write_text("\n".join(json.dumps(t) for t in TASKS), encoding="utf-8")
    sealed_path = tmp_path / "heldout.jsonl"
    sealed_path.write_text(json.dumps({"task_id": "SEALED-1"}), encoding="utf-8")

    report = build_dataset(tasks_path, tmp_path / "sft", [sealed_path])
    assert (tmp_path / "sft" / "train.jsonl").exists()
    assert (tmp_path / "sft" / "stats.json").exists()
    assert report["sealed_ids"] == 1

    sealed = load_sealed_ids([sealed_path])
    assert "SEALED-1" in sealed
