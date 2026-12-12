"""盲测集完整性：任务数量、唯一 ID、文件指纹。"""

from __future__ import annotations

from pathlib import Path

from secops.agent.eval.agent import file_sha256, load_tasks

TASK_FILE = Path(__file__).resolve().parents[1] / "eval" / "tasks" / "heldout_tasks.jsonl"
TASK_FILE_V2 = (
    Path(__file__).resolve().parents[1] / "eval" / "tasks" / "heldout_v2_tasks.jsonl"
)
TASK_FILE_V3 = (
    Path(__file__).resolve().parents[1] / "eval" / "tasks" / "heldout_v3_tasks.jsonl"
)


def test_heldout_tasks_are_unique_and_frozen():
    tasks = load_tasks(TASK_FILE)
    assert len(tasks) == 15
    assert len({task["task_id"] for task in tasks}) == 15
    # 盲测集一旦改动，指纹会变；改了就应视为新集合，重新记录基线
    assert file_sha256(TASK_FILE) == (
        "a5aefe434f84c82acc7856ba0296135d766b0005fd01232f1854a2ca8d981983"
    )


def test_heldout_v2_is_unique_and_frozen():
    tasks = load_tasks(TASK_FILE_V2)
    assert len(tasks) == 15
    assert len({task["task_id"] for task in tasks}) == 15
    assert file_sha256(TASK_FILE_V2) == (
        "410bc23f875d6c35d8fc4128a72615dc9c15adf56acd2c1dc42634c031103ab5"
    )


def test_heldout_v3_is_unique_and_frozen():
    tasks = load_tasks(TASK_FILE_V3)
    assert len(tasks) == 15
    assert len({task["task_id"] for task in tasks}) == 15
    assert file_sha256(TASK_FILE_V3) == (
        "067e4c3274ba8e5ea16a53cfeca159c2a75358c0f10981b9767758ea43043b90"
    )
