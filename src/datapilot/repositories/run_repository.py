"""DP-008：运行、事件、会话、轮次、结果产物的元数据仓储。

沿用项目仓储约定：方法接受 sqlite3.Connection，不自行提交，由服务层的
transaction 上下文管理器统一提交/回滚。所有 SQL 参数化，列名白名单校验。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from datapilot.domain.models import utc_now_iso
from datapilot.domain.runs.run_state import TERMINAL_STATES
from datapilot.repositories.visibility import visibility_condition
from datapilot.services.session_service import SessionContext

# runs 表允许更新的列白名单（防注入）
_UPDATABLE_COLUMNS: frozenset[str] = frozenset(
    {
        "state",
        "attempt_count",
        "intent_json",
        "semantic_snapshot_json",
        "prompt_id",
        "prompt_version",
        "prompt_hash",
        "executed_sql",
        "row_count",
        "total_row_count",
        "truncated",
        "started_at",
        "completed_at",
        "duration_ms",
        "error_code",
        "error_detail",
        "clarification_round",
        "clarification_json",
        "explanation_json",
    }
)

_TERMINAL_SQL = ", ".join(repr(state.value) for state in TERMINAL_STATES)


class RunRepository:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    # ---- sessions ---------------------------------------------------------

    def create_session(self, dataset_id: str, created_by: str | None = None) -> str:
        session_id = uuid.uuid4().hex
        now = utc_now_iso()
        self._conn.execute(
            "INSERT INTO analysis_sessions"
            " (id, dataset_id, status, created_at, updated_at, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, dataset_id, "ACTIVE", now, now, created_by),
        )
        return session_id

    def list_sessions_for_user(
        self,
        *,
        user_id: str,
        limit: int = 20,
        offset: int = 0,
        dataset_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """个人历史：只返回创建者自己的会话，并再次过滤当前数据集可见性。"""
        where = [
            "s.created_by = ?",
            "("
            "d.owner_user_id = ? OR d.visibility = 'team'"
            ")",
        ]
        params: list[Any] = [user_id, user_id]
        if dataset_id:
            where.append("s.dataset_id = ?")
            params.append(dataset_id)
        condition = " AND ".join(where)
        total = int(
            self._conn.execute(
                "SELECT COUNT(*) AS c FROM analysis_sessions s"
                " JOIN datasets d ON d.id = s.dataset_id"
                f" WHERE {condition}",
                params,
            ).fetchone()["c"]
        )
        rows = self._conn.execute(
            "SELECT s.id, s.dataset_id, s.status, s.created_at, s.updated_at,"
            " d.name AS dataset_name,"
            " (SELECT t.user_question FROM conversation_turns t"
            "  WHERE t.session_id = s.id ORDER BY t.sequence ASC LIMIT 1) AS first_question,"
            " (SELECT COUNT(*) FROM conversation_turns t WHERE t.session_id = s.id)"
            "  AS turn_count"
            " FROM analysis_sessions s JOIN datasets d ON d.id = s.dataset_id"
            f" WHERE {condition}"
            " ORDER BY s.updated_at DESC, s.id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return [dict(row) for row in rows], total

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM analysis_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM conversation_turns WHERE id = ?", (turn_id,)
        ).fetchone()
        return dict(row) if row else None

    # ---- turns ------------------------------------------------------------

    def next_turn_sequence(self, session_id: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) AS m FROM conversation_turns"
            " WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return int(row["m"]) + 1

    def create_turn(
        self,
        session_id: str,
        sequence: int,
        question: str,
        context_snapshot_json: str | None,
    ) -> str:
        turn_id = uuid.uuid4().hex
        self._conn.execute(
            "INSERT INTO conversation_turns"
            " (id, session_id, sequence, user_question, context_snapshot_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (turn_id, session_id, sequence, question, context_snapshot_json, utc_now_iso()),
        )
        return turn_id

    def update_turn_context(self, turn_id: str, context_snapshot_json: str) -> None:
        """DP-085/BR-077：把组装出的上下文快照落到 turn。"""
        self._conn.execute(
            "UPDATE conversation_turns SET context_snapshot_json = ? WHERE id = ?",
            (context_snapshot_json, turn_id),
        )

    def get_last_intent_run(
        self, session_id: str, *, exclude_run_id: str | None = None
    ) -> dict[str, Any] | None:
        """DP-085/BR-074：取同会话最近一个带 intent 的 SUCCEEDED/EMPTY run（继承源）。

        - 只认 SUCCEEDED/EMPTY（REFUSED/FAILED/TIMED_OUT/PENDING_CLARIFICATION
          的 intent 未固化或无效，不作继承源）
        - exclude_run_id：当前 run 自身不作继承源（澄清恢复重解析时不自引用）
        - 返回 run 行 + turn 的 user_question（问题原文，供上下文组装）
        """
        sql = (
            "SELECT r.*, t.user_question AS question FROM runs r"
            " JOIN conversation_turns t ON t.id = r.turn_id"
            " WHERE t.session_id = ? AND r.intent_json IS NOT NULL"
            " AND r.state IN ('SUCCEEDED', 'EMPTY')"
        )
        params: list[Any] = [session_id]
        if exclude_run_id is not None:
            sql += " AND r.id != ?"
            params.append(exclude_run_id)
        sql += " ORDER BY t.sequence DESC LIMIT 1"
        row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def list_turns_with_runs(
        self, session_id: str, *, limit: int = 50, offset: int = 0
    ) -> list[dict[str, Any]]:
        """DP-087/BR-078：会话历史（脱敏）——turn + run 摘要，最新在前。

        只返回列表展示所需字段：问题截断 100 字，不返回 executed_sql /
        intent_json / error_detail；has_result 标记结果产物是否存在（EX-066）。
        """
        if limit <= 0:
            return []
        limit = min(limit, 200)
        rows = self._conn.execute(
            """
            SELECT
                t.id            AS turn_id,
                t.sequence      AS sequence,
                SUBSTR(t.user_question, 1, 100) AS question,
                t.created_at    AS created_at,
                r.id            AS run_id,
                r.state         AS state,
                r.row_count     AS row_count,
                r.total_row_count AS total_row_count,
                r.truncated     AS truncated,
                r.error_code    AS error_code,
                CASE WHEN MAX(a.id) IS NOT NULL THEN 1 ELSE 0 END AS has_result
            FROM conversation_turns t
            LEFT JOIN runs r ON r.turn_id = t.id
            LEFT JOIN result_artifacts a ON a.run_id = r.id AND a.kind = 'table'
            WHERE t.session_id = ?
            GROUP BY t.id
            ORDER BY t.sequence DESC
            LIMIT ? OFFSET ?
            """,
            (session_id, limit, offset),
        ).fetchall()
        return [dict(r) for r in rows]

    def count_turns(self, session_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) AS c FROM conversation_turns WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return int(row["c"])

    # ---- runs -------------------------------------------------------------

    def create_run(
        self,
        *,
        run_id: str,
        turn_id: str,
        dataset_id: str,
        data_version: int,
        client_turn_id: str,
    ) -> None:
        self._conn.execute(
            "INSERT INTO runs (id, turn_id, dataset_id, data_version, state, client_turn_id)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (run_id, turn_id, dataset_id, data_version, "CREATED", client_turn_id),
        )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_run_by_client_turn_id(self, client_turn_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM runs WHERE client_turn_id = ?", (client_turn_id,)
        ).fetchone()
        return dict(row) if row else None

    def update_run_fields(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        unknown = set(fields) - _UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"不可更新的列: {sorted(unknown)}")
        if "truncated" in fields and fields["truncated"] is not None:
            fields["truncated"] = 1 if fields["truncated"] else 0
        assignments = ", ".join(f"{col} = ?" for col in fields)
        values: list[Any] = list(fields.values())
        values.append(run_id)
        self._conn.execute(f"UPDATE runs SET {assignments} WHERE id = ?", values)

    def count_active_runs_for_dataset(self, dataset_id: str) -> int:
        """统计指定数据集上未进入终态的分析数量（DP-030 修正前的运行中检查）。"""
        terminal = sorted(state.value for state in TERMINAL_STATES)
        placeholders = ", ".join("?" for _ in terminal)
        row = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM runs"
            f" WHERE dataset_id = ? AND state NOT IN ({placeholders})",
            (dataset_id, *terminal),
        ).fetchone()
        return int(row["n"])

    def count_executing_runs_for_dataset(self, dataset_id: str) -> int:
        """统计指定数据集上**真正在执行**的分析数量（DEC-20261208-49 删除阻断口径）。

        仅含 CREATED/PARSING/GENERATING/VALIDATING/EXECUTING/VERIFYING；
        PENDING_CLARIFICATION（等待澄清，不占用执行资源）不计入。
        """
        placeholders = ", ".join("?" for _ in self.RUNNING_STATES)
        row = self._conn.execute(
            f"SELECT COUNT(*) AS n FROM runs"
            f" WHERE dataset_id = ? AND state IN ({placeholders})",
            (dataset_id, *self.RUNNING_STATES),
        ).fetchone()
        return int(row["n"])

    def transition_state(self, run_id: str, from_state: str, to_state: str) -> bool:
        """乐观锁状态迁移：仅当当前 state == from_state 时更新。返回是否成功。"""
        cursor = self._conn.execute(
            "UPDATE runs SET state = ? WHERE id = ? AND state = ?",
            (to_state, run_id, from_state),
        )
        return cursor.rowcount == 1

    # ---- DP-017 执行记录列表 ----------------------------------------------

    def list_runs(
        self,
        actor: SessionContext,
        *,
        state: str | None = None,
        dataset_id: str | None = None,
        keyword: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """返回脱敏的 run 列表（DP-116：actor 必传，仅可见数据集的运行记录）。

        JOIN runs + conversation_turns 拿 user_question；
        JOIN datasets 做归属可见性过滤（05 §20.4）。
        只返回列表展示所需字段，不返回 executed_sql / intent_json 等敏感内容。
        """
        MAX_LIMIT = 200
        if limit <= 0:
            return []
        limit = min(limit, MAX_LIMIT)

        where_parts: list[str] = []
        params: list[Any] = []

        visibility_sql, visibility_params = visibility_condition(actor)
        where_parts.append(visibility_sql)
        params.extend(visibility_params)

        if state:
            where_parts.append("r.state = ?")
            params.append(state)
        if dataset_id:
            where_parts.append("r.dataset_id = ?")
            params.append(dataset_id)
        if keyword:
            # 共享数据集不等于共享问题：普通用户只能搜索自己会话的问题；
            # 管理员可核查全部。SQL 关键词搜索仍按原结果可见范围开放。
            if actor.role == "admin":
                where_parts.append(
                    "(t.user_question LIKE ? OR r.executed_sql LIKE ?)"
                )
                params.extend([f"%{keyword}%", f"%{keyword}%"])
            else:
                where_parts.append(
                    "((s.created_by = ? AND t.user_question LIKE ?)"
                    " OR r.executed_sql LIKE ?)"
                )
                kw = f"%{keyword}%"
                params.extend([actor.user_id, kw, kw])

        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        sql = f"""
            SELECT
                r.id             AS run_id,
                r.state          AS state,
                r.dataset_id     AS dataset_id,
                r.started_at     AS started_at,
                r.completed_at   AS completed_at,
                r.duration_ms    AS duration_ms,
                r.row_count      AS row_count,
                r.total_row_count AS total_row_count,
                r.truncated      AS truncated,
                r.error_code     AS error_code,
                SUBSTR(r.error_detail, 1, 200) AS error_detail,
                CASE
                    WHEN ? = 'admin' OR s.created_by = ?
                    THEN SUBSTR(t.user_question, 1, 100)
                    ELSE NULL
                END AS question,
                f.rating         AS feedback_rating,
                f.reason         AS feedback_reason
            FROM runs r
            JOIN datasets d ON d.id = r.dataset_id
            LEFT JOIN conversation_turns t ON t.id = r.turn_id
            LEFT JOIN analysis_sessions s ON s.id = t.session_id
            LEFT JOIN feedback f ON f.run_id = r.id
            {where_sql}
            ORDER BY r.started_at DESC, r.rowid DESC
            LIMIT ? OFFSET ?
        """
        projection_params = [actor.role, actor.user_id]
        rows = self._conn.execute(
            sql, projection_params + params + [limit, offset]
        ).fetchall()
        return [dict(r) for r in rows]

    def list_runs_for_audit(self, *, start: str, end: str) -> list[dict[str, Any]]:
        """DP-074：审计导出专用——按 started_at 闭区间返回完整审计字段。

        与 list_runs 脱敏口径不同（审计口径 Q3=A）：问题与 executed_sql 完整返回，
        error_detail 由调用方截断/脱敏；不返回 intent_json 与结果数据行。
        无 started_at 的 run 不落入任何时间范围，不导出。
        """
        sql = """
            SELECT
                r.id              AS run_id,
                r.state           AS state,
                r.dataset_id      AS dataset_id,
                d.name            AS dataset_name,
                r.data_version    AS data_version,
                r.started_at      AS started_at,
                r.completed_at    AS completed_at,
                r.duration_ms     AS duration_ms,
                r.row_count       AS row_count,
                r.total_row_count AS total_row_count,
                r.truncated       AS truncated,
                r.error_code      AS error_code,
                r.error_detail    AS error_detail,
                r.executed_sql    AS executed_sql,
                r.prompt_id       AS prompt_id,
                r.prompt_version  AS prompt_version,
                r.prompt_hash     AS prompt_hash,
                t.user_question   AS question,
                f.rating          AS feedback_rating,
                f.reason          AS feedback_reason
            FROM runs r
            LEFT JOIN conversation_turns t ON t.id = r.turn_id
            LEFT JOIN feedback f ON f.run_id = r.id
            LEFT JOIN datasets d ON d.id = r.dataset_id
            WHERE r.started_at IS NOT NULL
              AND r.started_at >= ? AND r.started_at <= ?
            ORDER BY r.started_at, r.rowid
        """
        rows = self._conn.execute(sql, (start, end)).fetchall()
        return [dict(r) for r in rows]

    def count_runs(
        self,
        actor: SessionContext,
        *,
        state: str | None = None,
        dataset_id: str | None = None,
        keyword: str | None = None,
    ) -> int:
        """返回过滤后的 run 总数（DP-116：actor 必传，与 list_runs 同过滤口径）。"""
        where_parts: list[str] = []
        params: list[Any] = []

        visibility_sql, visibility_params = visibility_condition(actor)
        where_parts.append(visibility_sql)
        params.extend(visibility_params)

        if state:
            where_parts.append("r.state = ?")
            params.append(state)
        if dataset_id:
            where_parts.append("r.dataset_id = ?")
            params.append(dataset_id)
        if keyword:
            if actor.role == "admin":
                where_parts.append(
                    "(t.user_question LIKE ? OR r.executed_sql LIKE ?)"
                )
                params.extend([f"%{keyword}%", f"%{keyword}%"])
            else:
                where_parts.append(
                    "((s.created_by = ? AND t.user_question LIKE ?)"
                    " OR r.executed_sql LIKE ?)"
                )
                kw = f"%{keyword}%"
                params.extend([actor.user_id, kw, kw])

        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

        sql = f"""
            SELECT COUNT(*) AS c
            FROM runs r
            JOIN datasets d ON d.id = r.dataset_id
            LEFT JOIN conversation_turns t ON t.id = r.turn_id
            LEFT JOIN analysis_sessions s ON s.id = t.session_id
            {where_sql}
        """
        row = self._conn.execute(sql, params).fetchone()
        return int(row["c"]) if row else 0

    # ---- events -----------------------------------------------------------

    def next_event_sequence(self, run_id: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) AS m FROM run_events WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return int(row["m"]) + 1

    def append_event(
        self,
        *,
        run_id: str,
        sequence: int,
        event_type: str,
        from_state: str | None,
        to_state: str | None,
        message_code: str | None,
        payload: dict[str, Any],
    ) -> None:
        self._conn.execute(
            "INSERT INTO run_events"
            " (id, run_id, sequence, event_type, from_state, to_state, message_code, payload_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                uuid.uuid4().hex,
                run_id,
                sequence,
                event_type,
                from_state,
                to_state,
                message_code,
                json.dumps(payload, ensure_ascii=False),
                utc_now_iso(),
            ),
        )

    def list_events(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT sequence, event_type, from_state, to_state, message_code, payload_json, created_at"
            " FROM run_events WHERE run_id = ? ORDER BY sequence",
            (run_id,),
        ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            raw = item.pop("payload_json", None)
            try:
                item["payload"] = json.loads(raw) if raw else {}
            except (TypeError, ValueError):
                item["payload"] = {}
            result.append(item)
        return result

    # ---- artifacts --------------------------------------------------------

    def create_result_artifact(
        self,
        *,
        run_id: str,
        kind: str,
        relative_path: str,
        result_hash: str,
        row_count: int,
        total_row_count: int,
        truncated: bool,
        schema_json: str | None,
    ) -> None:
        self._conn.execute(
            "INSERT INTO result_artifacts"
            " (id, run_id, kind, relative_path, schema_json, result_hash, row_count, total_row_count, truncated, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                uuid.uuid4().hex,
                run_id,
                kind,
                relative_path,
                schema_json,
                result_hash,
                row_count,
                total_row_count,
                1 if truncated else 0,
                utc_now_iso(),
            ),
        )

    def get_artifact_by_run_and_kind(
        self, run_id: str, kind: str
    ) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM result_artifacts WHERE run_id = ? AND kind = ?"
            " ORDER BY created_at DESC LIMIT 1",
            (run_id, kind),
        ).fetchone()
        return dict(row) if row else None

    def list_artifacts_by_run(self, run_id: str) -> list[dict[str, Any]]:
        """列出某个 run 的全部 artifact。"""
        rows = self._conn.execute(
            "SELECT * FROM result_artifacts WHERE run_id = ?"
            " ORDER BY kind, created_at DESC",
            (run_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_artifacts_by_run_and_kind(self, run_id: str, kind: str) -> None:
        """删除 run 的指定 kind 旧 artifact（用于重复导出覆盖）。"""
        self._conn.execute(
            "DELETE FROM result_artifacts WHERE run_id = ? AND kind = ?",
            (run_id, kind),
        )

    # ---- DP-043 反馈（FR-053） ---------------------------------------------

    def upsert_feedback(
        self, *, run_id: str, rating: str, reason: str | None
    ) -> dict[str, Any]:
        """覆盖式提交反馈（Q2=A）：一 run 一条，重复提交覆盖值并刷新 updated_at，
        created_at 保留首次提交时间。枚举合法性由 DB CHECK + 服务层双重保证。"""
        now = utc_now_iso()
        self._conn.execute(
            "INSERT INTO feedback (id, run_id, rating, reason, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(run_id) DO UPDATE SET"
            "   rating = excluded.rating,"
            "   reason = excluded.reason,"
            "   updated_at = excluded.updated_at",
            (uuid.uuid4().hex, run_id, rating, reason, now, now),
        )
        return self.get_feedback(run_id)

    def get_feedback(self, run_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM feedback WHERE run_id = ?", (run_id,)
        ).fetchone()
        return dict(row) if row else None

    # ---- recovery ---------------------------------------------------------

    def list_non_terminal_runs(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            f"SELECT id, state FROM runs WHERE state NOT IN ({_TERMINAL_SQL})"
        ).fetchall()
        return [dict(row) for row in rows]

    # ---- DP-011 会话切换 ---------------------------------------------------

    RUNNING_STATES = ("CREATED", "PARSING", "GENERATING", "VALIDATING", "EXECUTING", "VERIFYING")

    def has_running_run(self, session_id: str) -> bool:
        row = self._conn.execute(
            f"SELECT COUNT(*) AS c FROM runs r"
            f" JOIN conversation_turns t ON t.id = r.turn_id"
            f" WHERE t.session_id = ? AND r.state IN ({','.join('?' * 6)})",
            (session_id, *self.RUNNING_STATES),
        ).fetchone()
        return int(row["c"]) > 0

    def update_session_dataset(
        self, session_id: str, dataset_id: str
    ) -> None:
        self._conn.execute(
            "UPDATE analysis_sessions"
            " SET dataset_id = ?, updated_at = ?"
            " WHERE id = ?",
            (dataset_id, utc_now_iso(), session_id),
        )
