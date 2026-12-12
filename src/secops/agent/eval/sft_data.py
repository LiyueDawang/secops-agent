"""SFT 数据管道：从 Agent 评测任务生成指令微调样本。

只做数据与配置，不训练（D 决策：真实 GPU 训练不做）。面试要讲清的是：
- 样本结构（instruction / input / output）；
- 防泄漏：盲测集（heldout v1/v2/v3）与 RAG 评估集**禁止**进入训练样本；
- train/dev/test 划分（按 task_id 哈希稳定分流，可复现）；
- 统计报告（条数/动作分布）。

用法：
    python -m secops.agent.eval.sft_data \
        --tasks eval/tasks/agent_tasks.jsonl \
        --out data/sft
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

# 这些文件里的任务/查询属于评测集，绝不能进训练数据
SEALED_FILES = (
    "heldout_tasks.jsonl",
    "heldout_v2_tasks.jsonl",
    "heldout_v3_tasks.jsonl",
    "rag_eval_tasks.jsonl",
)


class DataLeakError(ValueError):
    """评测集泄漏进训练/验证集。"""


def _load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def load_sealed_ids(paths: Iterable[str | Path]) -> set[str]:
    """从评测集文件里收集 task_id / query，作为禁止入训练的密封集合。"""
    sealed: set[str] = set()
    for path in paths:
        for row in _load_jsonl(path):
            for key in ("task_id", "query"):
                if row.get(key):
                    sealed.add(str(row[key]))
    return sealed


def task_to_sample(task: dict[str, Any]) -> dict[str, str]:
    """评测任务 → 一条 SFT 样本（instruction/input/output 三段式）。"""
    expected = task.get("expected") or {}
    instruction = (
        "你是安全运营分诊 Agent。阅读告警，输出 JSON："
        "action（block_ip/investigate/close）、severity、"
        "tool_sequence、need_approval。只输出 JSON。"
    )
    return {
        "instruction": instruction,
        "input": json.dumps(task.get("alert") or {}, ensure_ascii=False, sort_keys=True),
        "output": json.dumps(
            {
                "action": expected.get("action"),
                "severity": expected.get("severity"),
                "tool_sequence": expected.get("tools") or [],
                "need_approval": bool(expected.get("approval")),
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
    }


def build_samples(
    tasks: list[dict[str, Any]],
    sealed_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """构建样本；任何 task_id 落在密封集合里直接报错（宁可不产数据也不泄漏）。"""
    sealed = sealed_ids or set()
    samples: list[dict[str, Any]] = []
    for task in tasks:
        task_id = str(task.get("task_id") or "")
        if not task_id:
            raise DataLeakError("任务缺少 task_id，无法做泄漏检查")
        if task_id in sealed:
            raise DataLeakError(f"评测集任务进入训练数据: {task_id}")
        sample = task_to_sample(task)
        sample["task_id"] = task_id
        samples.append(sample)
    return samples


def _bucket(task_id: str) -> int:
    """按 task_id 哈希分桶（0-99），稳定且不依赖文件顺序。"""
    return int(hashlib.sha256(task_id.encode("utf-8")).hexdigest(), 16) % 100


def split_samples(
    samples: list[dict[str, Any]],
    train_ratio: float = 0.7,
    dev_ratio: float = 0.15,
) -> dict[str, list[dict[str, Any]]]:
    """train/dev/test 划分；比例用哈希桶实现，同一任务每次划分结果一致。"""
    train_cut = int(train_ratio * 100)
    dev_cut = int((train_ratio + dev_ratio) * 100)
    splits: dict[str, list[dict[str, Any]]] = {"train": [], "dev": [], "test": []}
    for sample in samples:
        bucket = _bucket(sample["task_id"])
        if bucket < train_cut:
            splits["train"].append(sample)
        elif bucket < dev_cut:
            splits["dev"].append(sample)
        else:
            splits["test"].append(sample)
    return splits


def stats(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """统计报告：总数 + 动作分布（面试时可直接讲样本配比）。"""
    actions: dict[str, int] = {}
    for sample in samples:
        action = json.loads(sample["output"]).get("action") or "unknown"
        actions[action] = actions.get(action, 0) + 1
    return {"total": len(samples), "actions": dict(sorted(actions.items()))}


def write_jsonl(path: str | Path, rows: Iterable[dict[str, Any]]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    return count


def build_dataset(
    tasks_path: str | Path,
    out_dir: str | Path,
    sealed_paths: Sequence[str | Path] | None = None,
) -> dict[str, Any]:
    """完整管道：读任务 → 密封检查 → 划分 → 写文件 + 报告。"""
    sealed = load_sealed_ids(sealed_paths or [])
    tasks = _load_jsonl(tasks_path)
    samples = build_samples(tasks, sealed)
    splits = split_samples(samples)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in splits.items():
        write_jsonl(out / f"{name}.jsonl", rows)
    report = {
        "source": str(tasks_path),
        "sealed_ids": len(sealed),
        "splits": {name: stats(rows) for name, rows in splits.items()},
        "ratios": {"train": 0.7, "dev": 0.15, "test": 0.15},
    }
    (out / "stats.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SFT 数据管道（不训练）")
    parser.add_argument("--tasks", default="eval/tasks/agent_tasks.jsonl")
    parser.add_argument("--out", default="data/sft")
    parser.add_argument(
        "--sealed",
        action="append",
        default=None,
        help="评测集文件（可多次），默认用内置四个 heldout/rag 文件",
    )
    args = parser.parse_args(argv)

    sealed = args.sealed or [
        "eval/tasks/heldout_tasks.jsonl",
        "eval/tasks/heldout_v2_tasks.jsonl",
        "eval/tasks/heldout_v3_tasks.jsonl",
        "eval/rag_eval_tasks.jsonl",
    ]
    try:
        report = build_dataset(args.tasks, args.out, sealed)
    except DataLeakError as exc:
        print(f"数据泄漏检查失败: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
