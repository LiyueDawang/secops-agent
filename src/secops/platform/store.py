"""SQLAlchemy 存储：开发用 SQLite，生产用 Postgres。

三类核心表的职责（P1 起）：
    cases          业务状态（案件 + 告警原文）
    action_ledger  副作用幂等台账（at-most-once 的落点）
    audit_events   哈希链审计（全局一条链）

后加的支撑表：findings/controls/remediation_tasks（合规）、runs/run_steps（轨迹与用量）、
case_queue（持久化队列）、run_events（SSE 事件回放）、users（认证）。

设计取舍：
- 用 SQLAlchemy Core（表达式语言）而不是 ORM：事务边界/幂等点看得见；
- 同一套实现跑两种库：upsert 走 `on_conflict_do_update`，方言差异用
  `_insert_for(conn)` 分流；DDL 由 Alembic 管，`create_schema=True` 只给
  测试/本地开发省事；
- 进程内 `_lock` 只串行化本进程写操作；跨进程互斥靠 Postgres advisory lock
  （`case_lock`），SQLite 退回进程内锁。
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    func,
    inspect,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from secops.platform.models import utcnow

# 进程内案件锁：SQLite 没有 advisory lock，只能保证单进程内串行
_LOCAL_LOCKS: dict[str, threading.Lock] = {}
_LOCAL_LOCKS_GUARD = threading.Lock()


class CaseBusy(RuntimeError):
    """同一个案件已有 worker/请求在执行（拿不到锁时抛）。"""

metadata = MetaData()

cases = Table(
    "cases",
    metadata,
    Column("case_id", String(128), primary_key=True),
    Column("tenant_id", String(64), nullable=False),
    Column("status", String(32), nullable=False, index=True),
    Column("severity", String(16)),
    Column("alert", Text, nullable=False),
    Column("updated_at", String(40), nullable=False, index=True),
)

action_ledger = Table(
    "action_ledger",
    metadata,
    Column("idem_key", String(256), primary_key=True),
    Column("case_id", String(128), nullable=False, index=True),
    Column("action_id", String(64), nullable=False),
    Column("kind", String(32), nullable=False),
    Column("target", String(128)),
    Column("result", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("seq", Integer, nullable=False, unique=True),
    Column("case_id", String(128), nullable=False, index=True),
    Column("event_type", String(64), nullable=False),
    Column("payload", Text, nullable=False),
    Column("prev_hash", String(64), nullable=False),
    Column("hash", String(64), nullable=False),
    Column("idem_key", String(256), unique=True),
    Column("created_at", String(40), nullable=False),
)

findings = Table(
    "findings",
    metadata,
    Column("finding_key", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("host", String(128), nullable=False, index=True),
    Column("policy", String(256)),
    Column("check_id", String(64)),
    Column("title", Text),
    Column("result", String(32)),
    Column("severity", String(16)),
    Column("compliance", Text),
    Column("remediation", Text),
    Column("status", String(32), nullable=False, index=True),
    Column("control_id", String(32), index=True),
    Column("first_seen", String(40), nullable=False),
    Column("last_seen", String(40), nullable=False, index=True),
)

controls = Table(
    "controls",
    metadata,
    Column("control_id", String(32), primary_key=True),
    Column("category", String(64), nullable=False),
    Column("name", String(128), nullable=False),
    Column("requirement", Text),
    Column("level", String(16)),
    Column("source", String(128)),
)

remediation_tasks = Table(
    "remediation_tasks",
    metadata,
    Column("task_id", String(32), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("finding_key", String(64), nullable=False, index=True),
    Column("owner", String(64), nullable=False),
    Column("due_date", String(10), nullable=False),
    Column("status", String(32), nullable=False, index=True),
    Column("note", Text),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
)

runs = Table(
    "runs",
    metadata,
    Column("run_id", String(128), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("case_id", String(128), nullable=False, index=True),
    Column("status", String(32), nullable=False, index=True),
    Column("started_at", String(40), nullable=False),
    Column("finished_at", String(40)),
    Column("duration_ms", Integer),
    Column("steps", Integer, nullable=False),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("total_tokens", Integer, nullable=False, default=0),
    Column("cost_usd", Float, nullable=False, default=0.0),
    Column("error", Text),
)

run_steps = Table(
    "run_steps",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(128), nullable=False, index=True),
    Column("seq", Integer, nullable=False),
    Column("node", String(64), nullable=False),
    Column("status", String(32), nullable=False),
    Column("started_at", String(40), nullable=False),
    Column("duration_ms", Integer, nullable=False),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("total_tokens", Integer, nullable=False, default=0),
    Column("cost_usd", Float, nullable=False, default=0.0),
    Column("summary", Text),
    Column("error", Text),
)

case_queue = Table(
    "case_queue",
    metadata,
    Column("job_id", String(32), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("case_id", String(128), nullable=False, unique=True),
    Column("alert", Text, nullable=False),
    Column("status", String(32), nullable=False, index=True),
    Column("created_at", String(40), nullable=False),
    Column("started_at", String(40)),
    Column("finished_at", String(40)),
    Column("worker", String(64)),
    Column("error", Text),
)

run_events = Table(
    "run_events",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String(128), nullable=False, index=True),
    Column("seq", Integer, nullable=False),
    Column("event", Text, nullable=False),
    Column("created_at", String(40), nullable=False),
)

users = Table(
    "users",
    metadata,
    Column("username", String(64), primary_key=True),
    Column("tenant_id", String(64), nullable=False, index=True),
    Column("password_hash", String(256), nullable=False),
    Column("role", String(32), nullable=False),
    Column("active", Boolean, nullable=False),
    Column("created_at", String(40), nullable=False),
)


def normalize_url(target: str) -> str:
    """本地路径 → sqlite URL；已经是 URL 的原样返回。

    这样同一入口既能收 `data/x.db`（开发）也能收 `postgresql+psycopg2://...`。
    """
    if "://" in target:
        return target
    path = Path(target).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + path.as_posix()


def _insert_for(conn):
    """按方言选 insert 构造器：两边都支持 on_conflict_do_update/nothing。"""
    if conn.dialect.name == "postgresql":
        return pg_insert
    if conn.dialect.name == "sqlite":
        return sqlite_insert
    raise RuntimeError(f"不支持的数据库方言: {conn.dialect.name}")


class Store:
    """唯一的数据访问层：业务表、台账、审计链、队列、轨迹、用户。

    调用方（service/API/worker）只依赖这里的方法，不直接拼 SQL；
    这样加表/换方言只改这一层。所有写操作持进程内 RLock，跨进程
    互斥由调用方用 `case_lock()` 兜底。
    """

    def __init__(
        self,
        target: str,
        create_schema: bool = True,
        control_catalog=None,
        control_mapper=None,
    ) -> None:
        """打开存储；合规映射由装配根注入，避免 platform 反向依赖 domain。

        control_catalog(): 返回控制项目录列表（seed_controls 用）；
        control_mapper(title, policy) -> control_id | "": 标题→控制项映射。
        两者都缺省时合规相关能力退化为"不映射"，不影响案件/台账/审计主链。
        """
        self.url = normalize_url(target)
        connect_args = (
            {"check_same_thread": False} if self.url.startswith("sqlite") else {}
        )
        self._engine = create_engine(
            self.url,
            future=True,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        if self.url.startswith("sqlite"):
            with self._engine.begin() as conn:
                conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        if create_schema:
            metadata.create_all(self._engine)
            self._ensure_columns()
        self._lock = threading.RLock()
        self._control_catalog = control_catalog
        self._control_mapper = control_mapper

    def _ensure_columns(self) -> None:
        """老库补列：create_all 不会 ALTER 已存在的表。

        只做加法（不删列/不改类型），保证测试/开发库能从旧版本平滑升级；
        正式迁移仍以 Alembic 为准。
        """
        inspector = inspect(self._engine)
        if "findings" in inspector.get_table_names():
            columns = {column["name"] for column in inspector.get_columns("findings")}
            if "control_id" not in columns:
                with self._engine.begin() as conn:
                    conn.exec_driver_sql(
                        "ALTER TABLE findings ADD COLUMN control_id VARCHAR(32)"
                    )

        usage_columns = {
            "prompt_tokens": "INTEGER NOT NULL DEFAULT 0",
            "completion_tokens": "INTEGER NOT NULL DEFAULT 0",
            "total_tokens": "INTEGER NOT NULL DEFAULT 0",
            "cost_usd": "FLOAT NOT NULL DEFAULT 0",
        }
        for table_name in ("runs", "run_steps"):
            if table_name not in inspect(self._engine).get_table_names():
                continue
            existing = {
                column["name"]
                for column in inspect(self._engine).get_columns(table_name)
            }
            for name, ddl in usage_columns.items():
                if name in existing:
                    continue
                with self._engine.begin() as conn:
                    conn.exec_driver_sql(
                        f"ALTER TABLE {table_name} ADD COLUMN {name} {ddl}"
                    )

    @property
    def engine(self):
        return self._engine

    @property
    def dialect(self) -> str:
        return self._engine.dialect.name

    @contextmanager
    def case_lock(self, case_id: str):
        """跨进程案件锁：Postgres advisory lock；SQLite 退回进程内锁。

        为什么用 advisory lock 而不是 SELECT FOR UPDATE：锁跟着连接走，
        不需要额外的锁表；`hashtext(case_id)` 把字符串压成 int key。
        non-blocking 获取（try_lock）：拿不到直接抛 CaseBusy，
        调用方（API/worker）返回 409 或跳过，不排队等待。
        SQLite 场景没有跨进程锁，退化为进程内 dict[case_id] -> Lock。
        """
        if self.dialect == "postgresql":
            raw = self._engine.raw_connection()
            acquired = False
            try:
                with raw.cursor() as cursor:
                    cursor.execute(
                        "SELECT pg_try_advisory_lock(hashtext(%s))", (case_id,)
                    )
                    acquired = bool(cursor.fetchone()[0])
                if not acquired:
                    raise CaseBusy(f"案件 {case_id} 正在被另一个 worker 处理")
                yield
            finally:
                # 无论正常结束还是异常，都要释放锁（连接可能已断，忽略错误）
                if acquired:
                    with raw.cursor() as cursor:
                        cursor.execute(
                            "SELECT pg_advisory_unlock(hashtext(%s))", (case_id,)
                        )
                raw.close()
            return

        with _LOCAL_LOCKS_GUARD:
            lock = _LOCAL_LOCKS.setdefault(case_id, threading.Lock())
        if not lock.acquire(blocking=False):
            raise CaseBusy(f"案件 {case_id} 正在被另一个线程处理")
        try:
            yield
        finally:
            lock.release()

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def close(self) -> None:
        with self._lock:
            self._engine.dispose()

    # -- cases ------------------------------------------------------------
    def upsert_case(
        self,
        case_id: str,
        tenant_id: str,
        alert: dict[str, Any],
        status: str = "new",
        severity: str | None = None,
    ) -> None:
        """建案或更新状态/严重度；alert 原文只在新插入时写，不覆盖。

        冲突时只更新 status/severity/updated_at：告警原文是证据，
        重投/重放不应改写它。
        """
        values = {
            "case_id": case_id,
            "tenant_id": tenant_id,
            "status": status,
            "severity": severity,
            "alert": json.dumps(alert, ensure_ascii=False),
            "updated_at": utcnow(),
        }
        with self._lock, self._engine.begin() as conn:
            stmt = _insert_for(conn)(cases).values(**values)
            stmt = stmt.on_conflict_do_update(
                index_elements=[cases.c.case_id],
                set_={
                    "status": stmt.excluded.status,
                    "severity": stmt.excluded.severity,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
            conn.execute(stmt)

    def set_status(self, case_id: str, status: str, severity: str | None = None) -> None:
        """只改状态（可选 severity），专用于节点/审批流转。"""
        values: dict[str, Any] = {"status": status, "updated_at": utcnow()}
        if severity is not None:
            values["severity"] = severity
        with self._lock, self._engine.begin() as conn:
            conn.execute(update(cases).where(cases.c.case_id == case_id).values(**values))

    @staticmethod
    def _case_row(row) -> dict[str, Any]:
        data = dict(row._mapping)
        data["alert"] = json.loads(data["alert"])
        return data

    def get_case(self, case_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        stmt = select(cases).where(cases.c.case_id == case_id)
        if tenant_id:
            stmt = stmt.where(cases.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return self._case_row(row) if row else None

    def list_cases(
        self,
        status: str | None = None,
        limit: int = 100,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = select(cases)
        if status:
            stmt = stmt.where(cases.c.status == status)
        if tenant_id:
            stmt = stmt.where(cases.c.tenant_id == tenant_id)
        stmt = stmt.order_by(cases.c.updated_at.desc()).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        return [self._case_row(row) for row in rows]

    def count_cases(
        self, status: str | None = None, tenant_id: str | None = None
    ) -> int:
        stmt = select(func.count()).select_from(cases)
        if status:
            stmt = stmt.where(cases.c.status == status)
        if tenant_id:
            stmt = stmt.where(cases.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def similar_cases(
        self,
        tenant_id: str,
        rule: str | None = None,
        host: str | None = None,
        src_ip: str | None = None,
        exclude_case_id: str | None = None,
        statuses: tuple[str, ...] = (
            "closed",
            "contained",
            "rejected",
            "timeout",
            "cancelled",
        ),
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """历史相似案件：同租户、终态、rule/host/src_ip 任一匹配。

        相似字段在 alert JSON 里，这里按 status/租户下推 SQL 缩小范围，
        JSON 内字段在 Python 侧过滤（两种方言都稳）。生产量级应把
        rule/host/src_ip 提成独立列 + 复合索引，再下推。
        """
        stmt = select(cases).where(
            cases.c.tenant_id == tenant_id,
            cases.c.status.in_(statuses),
        )
        if exclude_case_id:
            stmt = stmt.where(cases.c.case_id != exclude_case_id)
        stmt = stmt.order_by(cases.c.updated_at.desc()).limit(max(1, limit))
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()

        matches = []
        for row in rows:
            item = self._case_row(row)
            alert = item.get("alert") or {}
            rule_hit = bool(rule) and str(alert.get("rule") or "") == rule
            host_hit = bool(host) and str(alert.get("host") or "") == host
            src_hit = bool(src_ip) and str(alert.get("src_ip") or "") == src_ip
            if not any((rule_hit, host_hit, src_hit)):
                continue
            item.update(
                {
                    "rule": str(alert.get("rule") or ""),
                    "host": str(alert.get("host") or ""),
                    "src_ip": str(alert.get("src_ip") or "") or None,
                }
            )
            matches.append(item)
        return matches

    # -- action ledger ----------------------------------------------------
    def reserve_action(
        self, idem_key: str, case_id: str, action: dict[str, Any]
    ) -> bool:
        """抢占动作；先占位再执行，保证 at-most-once。

        用主键冲突当互斥：同一 idem_key 第二次调用插入失败 → 返回 False，
        调用方（工具层）直接返回 duplicate，不执行副作用。
        代价是崩溃时可能"占了位没执行"（at-most-once 的已知边界）。
        """
        try:
            with self._lock, self._engine.begin() as conn:
                conn.execute(
                    action_ledger.insert().values(
                        idem_key=idem_key,
                        case_id=case_id,
                        action_id=action["action_id"],
                        kind=action["kind"],
                        target=action.get("target"),
                        result=json.dumps({"reserved": True}, ensure_ascii=False),
                        created_at=utcnow(),
                    )
                )
            return True
        except IntegrityError:
            return False

    def finish_action(self, idem_key: str, result: dict[str, Any]) -> None:
        """执行完成后回填结果（成功或失败都写，台账才是完整证据）。"""
        with self._lock, self._engine.begin() as conn:
            conn.execute(
                update(action_ledger)
                .where(action_ledger.c.idem_key == idem_key)
                .values(result=json.dumps(result, ensure_ascii=False))
            )

    def action_count(self, case_id: str | None = None) -> int:
        """动作数：可按案件过滤（幂等测试/审批台统计用）。"""
        stmt = select(func.count()).select_from(action_ledger)
        if case_id is not None:
            stmt = stmt.where(action_ledger.c.case_id == case_id)
        with self._engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def count_actions(self, tenant_id: str | None = None) -> int:
        """按租户统计动作数：台账 join cases 取 tenant 过滤。"""
        stmt = select(func.count()).select_from(
            action_ledger.join(cases, action_ledger.c.case_id == cases.c.case_id)
        )
        if tenant_id:
            stmt = stmt.where(cases.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            return int(conn.execute(stmt).scalar_one())

    def action_entries(self, case_id: str | None = None) -> list[dict[str, Any]]:
        """台账明细（result JSON 已解析），按创建时间正序。"""
        stmt = select(action_ledger)
        if case_id is not None:
            stmt = stmt.where(action_ledger.c.case_id == case_id)
        stmt = stmt.order_by(action_ledger.c.created_at)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        out = []
        for row in rows:
            item = dict(row._mapping)
            item["result"] = json.loads(item["result"])
            out.append(item)
        return out

    # -- audit ------------------------------------------------------------
    def last_audit(self) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(audit_events).order_by(audit_events.c.seq.desc()).limit(1)
            ).first()
        return dict(row._mapping) if row else None

    def find_audit_by_idem(self, idem_key: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(audit_events).where(audit_events.c.idem_key == idem_key)
            ).first()
        return dict(row._mapping) if row else None

    def insert_audit(
        self,
        seq: int,
        case_id: str,
        event_type: str,
        payload: str,
        prev_hash: str,
        digest: str,
        idem_key: str | None,
        created_at: str,
    ) -> None:
        """插入一条审计事件；哈希计算在 AuditChain 里，这里只落库。

        seq 唯一 + idem_key 唯一：重放时由 AuditChain 先查 idem_key，
        这里再加一道数据库约束兜底。
        """
        with self._lock, self._engine.begin() as conn:
            conn.execute(
                audit_events.insert().values(
                    seq=seq,
                    case_id=case_id,
                    event_type=event_type,
                    payload=payload,
                    prev_hash=prev_hash,
                    hash=digest,
                    idem_key=idem_key,
                    created_at=created_at,
                )
            )

    def audit_rows(self) -> list[dict[str, Any]]:
        """整条链按 seq 正序（verify() 逐条重算哈希用）。"""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(audit_events).order_by(audit_events.c.seq)
            ).fetchall()
        return [dict(row._mapping) for row in rows]

    def tamper_payload(self, seq: int, new_payload: str) -> None:
        """测试专用：直接改库，用来验证 verify() 能不能发现。"""
        with self._lock, self._engine.begin() as conn:
            conn.execute(
                update(audit_events)
                .where(audit_events.c.seq == seq)
                .values(payload=new_payload)
            )

    def delete_audit(self, seq: int) -> None:
        """测试专用：删中间一条，验证链能不能断开。"""
        with self._lock, self._engine.begin() as conn:
            conn.execute(delete(audit_events).where(audit_events.c.seq == seq))

    # -- compliance findings ---------------------------------------------
    @staticmethod
    def finding_key(tenant_id: str, host: str, policy: str, check_id: str) -> str:
        """发现去重键：tenant+host+policy+check_id 的 SHA-1 前 24 位。

        用哈希而不是拼接字符串：键长固定、可做主键；tenant 进键保证隔离。
        """
        raw = f"{tenant_id}|{host}|{policy}|{check_id}".encode("utf-8")
        return hashlib.sha1(raw).hexdigest()[:24]

    @staticmethod
    def _finding_row(row) -> dict[str, Any]:
        data = dict(row._mapping)
        data["compliance"] = json.loads(data["compliance"] or "{}")
        return data

    def upsert_finding_from_alert(
        self, alert: dict[str, Any], tenant_id: str = "tenant-lab"
    ) -> str:
        """SCA 告警 → findings。同一 host/policy/check 只保留一条。"""
        sca = alert.get("sca") or {}
        host = str(alert.get("host") or "unknown")
        policy = str(sca.get("policy") or "")
        check_id = str(sca.get("check_id") or "")
        title = str(sca.get("title") or alert.get("description") or "")[:500]
        control_id = (
            self._control_mapper(title, policy)
            if self._control_mapper is not None
            else ""
        )
        key = self.finding_key(tenant_id, host, policy, check_id)
        now = utcnow()
        values = {
            "finding_key": key,
            "tenant_id": tenant_id,
            "host": host,
            "policy": policy,
            "check_id": check_id,
            "title": title,
            "result": str(sca.get("result") or "unknown"),
            "severity": str(alert.get("severity_hint") or "low"),
            "compliance": json.dumps(
                sca.get("compliance") or {}, ensure_ascii=False
            ),
            "remediation": str(sca.get("remediation") or "")[:2000],
            "status": "open",
            "control_id": control_id,
            "first_seen": now,
            "last_seen": now,
        }

        with self._lock, self._engine.begin() as conn:
            existing = conn.execute(
                select(findings).where(findings.c.finding_key == key)
            ).first()
            if existing is None:
                conn.execute(findings.insert().values(**values))
            else:
                status = existing._mapping["status"]
                result = values["result"]
                if result == "failed" and status == "fixed":
                    status = "open"
                elif result == "passed" and status == "open":
                    status = "fixed"
                conn.execute(
                    update(findings)
                    .where(findings.c.finding_key == key)
                    .values(
                        title=values["title"],
                        result=result,
                        severity=values["severity"],
                        compliance=values["compliance"],
                        remediation=values["remediation"],
                        control_id=values["control_id"],
                        last_seen=now,
                        status=status,
                    )
                )
        return key

    def list_findings(
        self,
        status: str | None = None,
        limit: int = 200,
        tenant_id: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = select(findings)
        if status:
            stmt = stmt.where(findings.c.status == status)
        if tenant_id:
            stmt = stmt.where(findings.c.tenant_id == tenant_id)
        stmt = stmt.order_by(findings.c.last_seen.desc()).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        return [self._finding_row(row) for row in rows]

    def get_finding(
        self, finding_key: str, tenant_id: str | None = None
    ) -> dict[str, Any] | None:
        stmt = select(findings).where(findings.c.finding_key == finding_key)
        if tenant_id:
            stmt = stmt.where(findings.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return self._finding_row(row) if row else None

    def set_finding_status(self, finding_key: str, status: str) -> dict[str, Any] | None:
        with self._lock, self._engine.begin() as conn:
            conn.execute(
                update(findings)
                .where(findings.c.finding_key == finding_key)
                .values(status=status)
            )
        return self.get_finding(finding_key)

    def compliance_summary(self, tenant_id: str | None = None) -> dict[str, Any]:
        """合规汇总：按状态/结果/严重度计数、框架覆盖、证据指纹。

        证据指纹 = 所有 finding 的 (key,result,status,last_seen) 排序后 SHA-256：
        外部审计时拿它可以确认"这份报告对应的数据快照没变"。
        """
        stmt = select(findings)
        if tenant_id:
            stmt = stmt.where(findings.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            rows = [dict(row._mapping) for row in conn.execute(stmt)]
        resolved = []
        frameworks: dict[str, dict[str, int]] = defaultdict(
            lambda: {"total": 0, "failed": 0, "open": 0}
        )
        for row in rows:
            comp = json.loads(row["compliance"] or "{}")
            resolved.append((row["finding_key"], row["result"], row["status"], row["last_seen"]))
            for name, value in comp.items():
                if value in (None, "", [], {}):
                    continue
                frameworks[name]["total"] += 1
                if row["result"] == "failed":
                    frameworks[name]["failed"] += 1
                if row["status"] in ("open", "acknowledged"):
                    frameworks[name]["open"] += 1

        material = "|".join(sorted(":".join(item) for item in resolved))
        return {
            "generated_at": utcnow(),
            "evidence_digest": hashlib.sha256(material.encode("utf-8")).hexdigest(),
            "total": len(rows),
            "by_status": dict(Counter(row["status"] for row in rows)),
            "by_result": dict(Counter(row["result"] for row in rows)),
            "by_severity": dict(Counter(row["severity"] for row in rows)),
            "frameworks": dict(sorted(frameworks.items())),
        }

    # -- controls / remediation tasks ------------------------------------
    def seed_controls(self, items: list[dict[str, Any]] | None = None) -> None:
        """写入/更新控制项目录（幂等 upsert）；API 启动时调用。"""
        items = items or (self._control_catalog() if self._control_catalog else [])
        with self._lock, self._engine.begin() as conn:
            for item in items:
                values = {
                    "control_id": item["control_id"],
                    "category": item["category"],
                    "name": item["name"],
                    "requirement": item.get("requirement", ""),
                    "level": item.get("level", "三级"),
                    "source": item.get("source", ""),
                }
                stmt = _insert_for(conn)(controls).values(**values)
                stmt = stmt.on_conflict_do_update(
                    index_elements=[controls.c.control_id],
                    set_={
                        "category": stmt.excluded.category,
                        "name": stmt.excluded.name,
                        "requirement": stmt.excluded.requirement,
                        "level": stmt.excluded.level,
                        "source": stmt.excluded.source,
                    },
                )
                conn.execute(stmt)

    def list_controls(self) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(controls).order_by(controls.c.control_id)
            ).fetchall()
        return [dict(row._mapping) for row in rows]

    def backfill_finding_controls(self) -> int:
        """给老数据的 findings 补 control_id（映射规则可重跑）。"""
        updates: list[tuple[str, str]] = []
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(
                    findings.c.finding_key,
                    findings.c.title,
                    findings.c.policy,
                    findings.c.control_id,
                )
            ).fetchall()
        for row in rows:
            if row._mapping["control_id"]:
                continue
            control_id = (
                self._control_mapper(
                    row._mapping["title"] or "", row._mapping["policy"] or ""
                )
                if self._control_mapper is not None
                else ""
            )
            if control_id:
                updates.append((row._mapping["finding_key"], control_id))
        if not updates:
            return 0
        with self._lock, self._engine.begin() as conn:
            for finding_key, control_id in updates:
                conn.execute(
                    update(findings)
                    .where(findings.c.finding_key == finding_key)
                    .values(control_id=control_id)
                )
        return len(updates)

    def control_summary(self, tenant_id: str | None = None) -> dict[str, Any]:
        """控制项覆盖：每个控制项的发现/失败/未关闭计数 + 未映射发现数。

        映射是启发式（标题关键词），未映射的单独计数并明确"待人工确认"。
        """
        stats: dict[str, dict[str, int]] = defaultdict(
            lambda: {"total": 0, "failed": 0, "open": 0}
        )
        findings_rows = self.list_findings(limit=10000, tenant_id=tenant_id)
        unmapped = 0
        for finding in findings_rows:
            control_id = finding.get("control_id")
            if not control_id:
                unmapped += 1
                continue
            stats[control_id]["total"] += 1
            if finding["result"] == "failed":
                stats[control_id]["failed"] += 1
            if finding["status"] in ("open", "acknowledged"):
                stats[control_id]["open"] += 1

        rows = []
        for control in self.list_controls():
            item = dict(control)
            item.update(stats.get(control["control_id"], {"total": 0, "failed": 0, "open": 0}))
            rows.append(item)
        return {"controls": rows, "unmapped": unmapped}

    def create_task(
        self,
        finding_key: str,
        tenant_id: str,
        owner: str,
        due_date: str,
        note: str = "",
    ) -> dict[str, Any]:
        """派整改任务；同一 finding 只保留一个活跃任务（重复派发更新原任务）。

        活跃定义为 open/in_progress；已 done/verified 的旧任务不复活，
        新派发会新建一条，保留历史。
        """
        if self.get_finding(finding_key, tenant_id=tenant_id) is None:
            raise ValueError("finding not found")
        now = utcnow()
        with self._lock, self._engine.begin() as conn:
            existing = conn.execute(
                select(remediation_tasks).where(
                    remediation_tasks.c.finding_key == finding_key,
                    remediation_tasks.c.status.in_(["open", "in_progress"]),
                )
            ).first()
            if existing is not None:
                task_id = existing._mapping["task_id"]
                conn.execute(
                    update(remediation_tasks)
                    .where(remediation_tasks.c.task_id == task_id)
                    .values(owner=owner, due_date=due_date, note=note, updated_at=now)
                )
            else:
                task_id = uuid.uuid4().hex[:12]
                conn.execute(
                    remediation_tasks.insert().values(
                        task_id=task_id,
                        tenant_id=tenant_id,
                        finding_key=finding_key,
                        owner=owner,
                        due_date=due_date,
                        status="open",
                        note=note,
                        created_at=now,
                        updated_at=now,
                    )
                )
        return self.get_task(task_id, tenant_id)

    def get_task(self, task_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        stmt = select(remediation_tasks).where(
            remediation_tasks.c.task_id == task_id
        )
        if tenant_id:
            stmt = stmt.where(remediation_tasks.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return dict(row._mapping) if row else None

    def list_tasks(
        self,
        tenant_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        stmt = select(remediation_tasks)
        if tenant_id:
            stmt = stmt.where(remediation_tasks.c.tenant_id == tenant_id)
        if status:
            stmt = stmt.where(remediation_tasks.c.status == status)
        stmt = stmt.order_by(remediation_tasks.c.due_date)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        return [dict(row._mapping) for row in rows]

    def update_task(
        self,
        task_id: str,
        tenant_id: str,
        status: str | None = None,
        owner: str | None = None,
        due_date: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any] | None:
        values: dict[str, Any] = {"updated_at": utcnow()}
        if status is not None:
            values["status"] = status
        if owner is not None:
            values["owner"] = owner
        if due_date is not None:
            values["due_date"] = due_date
        if note is not None:
            values["note"] = note
        with self._lock, self._engine.begin() as conn:
            conn.execute(
                update(remediation_tasks)
                .where(
                    remediation_tasks.c.task_id == task_id,
                    remediation_tasks.c.tenant_id == tenant_id,
                )
                .values(**values)
            )
        return self.get_task(task_id, tenant_id)

    def task_summary(self, tenant_id: str | None = None) -> dict[str, Any]:
        """任务汇总：按状态计数 + 逾期数（due_date < 今天且未完成）。"""
        tasks = self.list_tasks(tenant_id=tenant_id)
        today = date.today().isoformat()
        overdue = sum(
            1
            for task in tasks
            if task["status"] in ("open", "in_progress") and task["due_date"] < today
        )
        return {
            "total": len(tasks),
            "by_status": dict(Counter(task["status"] for task in tasks)),
            "overdue": overdue,
        }

    # -- run traces -------------------------------------------------------
    def start_run(self, run_id: str, tenant_id: str, case_id: str) -> None:
        """开一次运行（幂等：同一 run_id 重复调用不重置已有统计）。"""
        with self._lock, self._engine.begin() as conn:
            stmt = _insert_for(conn)(runs).values(
                run_id=run_id,
                tenant_id=tenant_id,
                case_id=case_id,
                status="running",
                started_at=utcnow(),
                steps=0,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                cost_usd=0.0,
            )
            conn.execute(
                stmt.on_conflict_do_nothing(index_elements=[runs.c.run_id])
            )

    def mark_run(self, run_id: str, status: str, error: str | None = None) -> None:
        """只改运行状态（waiting_approval/budget_exceeded 等中间态）。"""
        values: dict[str, Any] = {"status": status}
        if error:
            values["error"] = error[:2000]
        with self._lock, self._engine.begin() as conn:
            conn.execute(update(runs).where(runs.c.run_id == run_id).values(**values))

    def add_run_step(
        self,
        run_id: str,
        node: str,
        status: str,
        started_at: str,
        duration_ms: int,
        summary: str | None = None,
        error: str | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        """追加一个节点 step，并把 token/成本累加到 runs 汇总。

        为什么先查 max(seq) 再 +1：SQLite/PG 都没有跨方言的"行内自增序号"，
        进程内锁 + 串行写入已经足够（同一 run 不会并发写）。
        summary/error 截断到 4000/2000 字符，避免异常栈把行撑爆。
        """
        with self._lock, self._engine.begin() as conn:
            current = conn.execute(
                select(func.coalesce(func.max(run_steps.c.seq), 0)).where(
                    run_steps.c.run_id == run_id
                )
            ).scalar_one()
            seq = int(current) + 1
            conn.execute(
                run_steps.insert().values(
                    run_id=run_id,
                    seq=seq,
                    node=node,
                    status=status,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    cost_usd=cost_usd,
                    summary=(summary or "")[:4000],
                    error=(error or "")[:2000] or None,
                )
            )
            conn.execute(
                update(runs)
                .where(runs.c.run_id == run_id)
                .values(
                    steps=seq,
                    prompt_tokens=runs.c.prompt_tokens + prompt_tokens,
                    completion_tokens=runs.c.completion_tokens + completion_tokens,
                    total_tokens=runs.c.total_tokens + total_tokens,
                    cost_usd=runs.c.cost_usd + cost_usd,
                )
            )

    def finish_run(
        self, run_id: str, status: str, error: str | None = None
    ) -> None:
        row = self.get_run(run_id)
        if row is None:
            return
        duration_ms = None
        try:
            started = datetime.fromisoformat(row["started_at"])
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            duration_ms = int(
                (datetime.now(timezone.utc) - started).total_seconds() * 1000
            )
        except ValueError:
            pass
        values: dict[str, Any] = {
            "status": status,
            "finished_at": utcnow(),
            "duration_ms": duration_ms,
        }
        if error:
            values["error"] = error[:2000]
        with self._lock, self._engine.begin() as conn:
            conn.execute(update(runs).where(runs.c.run_id == run_id).values(**values))

    def list_runs(
        self, tenant_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        stmt = select(runs)
        if tenant_id:
            stmt = stmt.where(runs.c.tenant_id == tenant_id)
        stmt = stmt.order_by(runs.c.started_at.desc()).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        return [dict(row._mapping) for row in rows]

    def get_run(self, run_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        stmt = select(runs).where(runs.c.run_id == run_id)
        if tenant_id:
            stmt = stmt.where(runs.c.tenant_id == tenant_id)
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return dict(row._mapping) if row else None

    def get_run_steps(self, run_id: str) -> list[dict[str, Any]]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(run_steps)
                .where(run_steps.c.run_id == run_id)
                .order_by(run_steps.c.seq)
            ).fetchall()
        return [dict(row._mapping) for row in rows]

    # -- case queue -------------------------------------------------------
    def enqueue_case(
        self, case_id: str, tenant_id: str, alert: dict[str, Any]
    ) -> dict[str, Any]:
        """入队一个案件（幂等：同一 case_id 重复入队返回原 job）。

        案件已存在（已跑过）则拒绝；队列行保存 alert 原文，
        worker 消费时不再依赖调用方进程。
        """
        if self.get_case(case_id) is not None:
            raise ValueError(f"case {case_id} 已存在")
        job_id = uuid.uuid4().hex[:12]
        now = utcnow()
        with self._lock, self._engine.begin() as conn:
            existing = conn.execute(
                select(case_queue).where(case_queue.c.case_id == case_id)
            ).first()
            if existing is not None:
                return dict(existing._mapping)
            conn.execute(
                case_queue.insert().values(
                    job_id=job_id,
                    tenant_id=tenant_id,
                    case_id=case_id,
                    alert=json.dumps(alert, ensure_ascii=False),
                    status="queued",
                    created_at=now,
                )
            )
        job = self.get_job(job_id)
        if job is None:
            raise RuntimeError("队列写入失败")
        return job

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(case_queue).where(case_queue.c.job_id == job_id)
            ).first()
        return dict(row._mapping) if row else None

    def claim_case_job(self, worker_id: str) -> dict[str, Any] | None:
        """认领一个 queued job，条件更新 + 重试 5 次解决并发抢占。

        条件 `status=queued` 让并发的两个 worker 只有一个能 update 成功
        （rowcount=1）；失败的那个重试拿下一个 job。claim 后若崩溃，
        job 会停在 running——已知边界，生产要加 lease/超时回收。
        """
        now = utcnow()
        with self._lock, self._engine.begin() as conn:
            for _ in range(5):
                row = conn.execute(
                    select(case_queue.c.job_id)
                    .where(case_queue.c.status == "queued")
                    .order_by(case_queue.c.created_at)
                    .limit(1)
                ).first()
                if row is None:
                    return None
                result = conn.execute(
                    update(case_queue)
                    .where(
                        case_queue.c.job_id == row[0],
                        case_queue.c.status == "queued",
                    )
                    .values(status="running", started_at=now, worker=worker_id)
                )
                if result.rowcount == 1:
                    job = conn.execute(
                        select(case_queue).where(case_queue.c.job_id == row[0])
                    ).first()
                    return dict(job._mapping)
        return None

    def finish_case_job(
        self, job_id: str, status: str, error: str | None = None
    ) -> None:
        values: dict[str, Any] = {
            "status": status,
            "finished_at": utcnow(),
        }
        if error:
            values["error"] = error[:2000]
        with self._lock, self._engine.begin() as conn:
            conn.execute(
                update(case_queue)
                .where(case_queue.c.job_id == job_id)
                .values(**values)
            )

    def list_queue(
        self, tenant_id: str | None = None, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        stmt = select(case_queue)
        if tenant_id:
            stmt = stmt.where(case_queue.c.tenant_id == tenant_id)
        if status:
            stmt = stmt.where(case_queue.c.status == status)
        stmt = stmt.order_by(case_queue.c.created_at.desc()).limit(limit)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        return [dict(row._mapping) for row in rows]

    # -- run events -------------------------------------------------------
    def publish_run_event(self, run_id: str, event: dict[str, Any]) -> dict[str, Any]:
        """把 SSE 事件落表，返回带自增 id 的事件（客户端用 id 做 Last-Event-ID）。

        先落库再推流：进程内不维护广播缓存，断线/多客户端都靠表回放。
        """
        now = utcnow()
        with self._lock, self._engine.begin() as conn:
            current = conn.execute(
                select(func.coalesce(func.max(run_events.c.seq), 0)).where(
                    run_events.c.run_id == run_id
                )
            ).scalar_one()
            seq = int(current) + 1
            result = conn.execute(
                run_events.insert().values(
                    run_id=run_id,
                    seq=seq,
                    event=json.dumps(event, ensure_ascii=False),
                    created_at=now,
                )
            )
            event_id = int(result.inserted_primary_key[0])
        return {
            "id": event_id,
            "seq": seq,
            "run_id": run_id,
            "event": event,
            "created_at": now,
        }

    def list_run_events(
        self, run_id: str, after_id: int = 0, limit: int = 1000
    ) -> list[dict[str, Any]]:
        """按自增 id 增量拉事件：after_id 即客户端断点，天然支持重连。"""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(run_events)
                .where(run_events.c.run_id == run_id, run_events.c.id > after_id)
                .order_by(run_events.c.id)
                .limit(limit)
            ).fetchall()
        return [
            {
                "id": row._mapping["id"],
                "seq": row._mapping["seq"],
                "run_id": row._mapping["run_id"],
                "event": json.loads(row._mapping["event"]),
                "created_at": row._mapping["created_at"],
            }
            for row in rows
        ]

    # -- users ------------------------------------------------------------
    def create_user(
        self,
        username: str,
        tenant_id: str,
        password_hash: str,
        role: str = "viewer",
        active: bool = True,
    ) -> dict[str, Any]:
        with self._lock, self._engine.begin() as conn:
            try:
                conn.execute(
                    users.insert().values(
                        username=username,
                        tenant_id=tenant_id,
                        password_hash=password_hash,
                        role=role,
                        active=active,
                        created_at=utcnow(),
                    )
                )
            except IntegrityError as exc:
                raise ValueError(f"用户已存在: {username}") from exc
        return self.get_user(username)

    def get_user(self, username: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(users).where(users.c.username == username)
            ).first()
        return dict(row._mapping) if row else None

    def list_users(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        stmt = select(users)
        if tenant_id:
            stmt = stmt.where(users.c.tenant_id == tenant_id)
        stmt = stmt.order_by(users.c.username)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        return [dict(row._mapping) for row in rows]

    def update_user(
        self,
        username: str,
        role: str | None = None,
        active: bool | None = None,
        password_hash: str | None = None,
    ) -> dict[str, Any] | None:
        values: dict[str, Any] = {}
        if role is not None:
            values["role"] = role
        if active is not None:
            values["active"] = active
        if password_hash is not None:
            values["password_hash"] = password_hash
        if values:
            with self._lock, self._engine.begin() as conn:
                conn.execute(
                    update(users).where(users.c.username == username).values(**values)
                )
        return self.get_user(username)
